"""US Options Simulation & Recording Ledger Service (`us_option_positions`)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.domains.audit.logger import write_audit_log
from app.domains.us_options.market_service import (
    get_us_option_chain,
    get_us_quote_and_bars,
    validate_expiration_date,
)
from app.domains.us_options.schemas import (
    UsPositionCloseRequest,
    UsPositionCreateRequest,
    UsPositionLegInput,
    UsPositionPatchRequest,
)
from app.domains.us_options.universe_service import normalize_us_symbol
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.engines.us_options.pricing_bsm import bsm_price_and_greeks
from app.infra.redis_client import RedisRuntime
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

_MULTIPLIER = 100.0


def _resolve_position_leg(
    *,
    default_underlying: str,
    default_group_id: str,
    occ_raw: str,
    option_type_raw: str | None,
    strike_raw: float | None,
    exp_raw: str,
    side: str,
    qty_raw: int | None,
    contracts_raw: int | None,
    entry_price: float | None,
    review_note: str,
    group_override: str | None,
) -> dict[str, Any]:
    if not occ_raw.strip():
        raise HTTPException(status_code=422, detail="期权合约代码不能为空")
    try:
        occ = normalize_us_symbol(occ_raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    parsed = parse_occ_symbol(occ)
    ul = parsed[0] if parsed else normalize_us_symbol(default_underlying)
    clean_exp_raw = exp_raw.strip()
    if clean_exp_raw:
        if len(clean_exp_raw) > 10 and clean_exp_raw[10] not in ("T", " "):
            raise HTTPException(status_code=422, detail="到期日格式须为 YYYY-MM-DD")
        exp = validate_expiration_date(clean_exp_raw[:10])
    elif parsed:
        exp = validate_expiration_date(parsed[1])
    else:
        raise HTTPException(status_code=422, detail=f"无法从合约 {occ} 解析到期日")

    opt_raw = (option_type_raw or (parsed[2] if parsed else "call")).strip().lower()
    opt_type = "put" if opt_raw in ("p", "put") else "call"
    strike = safe_float(strike_raw, parsed[3] if parsed else 0.0)
    if strike <= 0.0:
        raise HTTPException(status_code=422, detail=f"合约 {occ} 缺少有效行权价")

    if entry_price is None:
        raise HTTPException(status_code=422, detail="开仓均价 entry_price 不能为空")
    contracts = qty_raw if qty_raw is not None else (contracts_raw or 1)
    grp = (group_override or default_group_id or "").strip()[:36]
    return {
        "strategy_group_id": grp,
        "underlying": ul[:16],
        "contract_symbol": occ[:32],
        "option_type": opt_type[:4],
        "strike": round(strike, 4),
        "expiration": exp,
        "side": "SELL" if str(side).upper() == "SELL" else "BUY",
        "contracts": max(1, int(contracts)),
        "entry_price": round(max(0.0, safe_float(entry_price, 0.0)), 4),
        "review_note": review_note.strip()[:512],
    }


def _extract_legs_for_create(req: UsPositionCreateRequest) -> list[dict[str, Any]]:
    default_grp = (req.strategy_id or req.strategy_group_id or "").strip()
    if req.legs:
        out: list[dict[str, Any]] = []
        for leg in req.legs:
            assert isinstance(leg, UsPositionLegInput)
            occ = leg.occ_symbol or leg.option_symbol
            out.append(
                _resolve_position_leg(
                    default_underlying=leg.underlying or req.underlying,
                    default_group_id=default_grp,
                    occ_raw=occ,
                    option_type_raw=leg.option_type,
                    strike_raw=leg.strike,
                    exp_raw=leg.expiration,
                    side=leg.side,
                    qty_raw=leg.quantity,
                    contracts_raw=leg.contracts,
                    entry_price=leg.entry_price,
                    review_note=leg.review_note or req.review_note,
                    group_override=leg.strategy_id or leg.strategy_group_id,
                )
            )
        return out

    occ = req.occ_symbol or req.option_symbol
    return [
        _resolve_position_leg(
            default_underlying=req.underlying,
            default_group_id=default_grp,
            occ_raw=occ,
            option_type_raw=req.option_type,
            strike_raw=req.strike,
            exp_raw=req.expiration,
            side=req.side,
            qty_raw=req.quantity,
            contracts_raw=req.contracts,
            entry_price=req.entry_price,
            review_note=req.review_note,
            group_override=None,
        )
    ]


def _enrich_position_row(
    row: dict[str, Any],
    *,
    spot_cache: dict[str, float],
    chain_cache: dict[tuple[str, str], dict[str, dict[str, Any]]],
    db: DuckDBClient,
    cfg: Settings,
    rt: RedisRuntime | None,
) -> dict[str, Any]:
    ul = str(row["underlying"]).upper()
    occ = str(row["contract_symbol"]).upper()
    opt_type = "put" if str(row["option_type"]).lower() == "put" else "call"
    strike = safe_float(row["strike"], 0.0)
    exp_str = str(row["expiration"])[:10]
    side = "SELL" if str(row["side"]).upper() == "SELL" else "BUY"
    sign = 1.0 if side == "BUY" else -1.0
    contracts = max(1, int(safe_float(row["contracts"], 1)))
    entry_px = safe_float(row["entry_price"], 0.0)
    close_px = safe_float(row["close_price"], 0.0) if row.get("close_price") is not None else None
    status = "CLOSED" if str(row.get("status") or "OPEN").upper() == "CLOSED" else "OPEN"
    grp = str(row.get("strategy_group_id") or "")

    mark_px = close_px if (status == "CLOSED" and close_px is not None) else entry_px
    unrealized = 0.0
    realized: float | None = None
    delta = gamma = theta = vega = 0.0

    if status == "CLOSED":
        exit_v = close_px if close_px is not None else entry_px
        realized = round(safe_float((exit_v - entry_px) * sign * contracts * _MULTIPLIER, 0.0), 2)
    else:
        cache_key = (ul, exp_str)
        if cache_key not in chain_cache:
            try:
                chain = get_us_option_chain(db, ul, expiration=exp_str, settings=cfg, rt=rt)
                spot_cache[ul] = safe_float(chain.get("spot_price"), spot_cache.get(ul, 100.0))
                by_occ = {
                    str(c["occ_symbol"]).upper(): c
                    for c in [*chain.get("calls", []), *chain.get("puts", [])]
                }
                chain_cache[cache_key] = by_occ
            except HTTPException:
                chain_cache[cache_key] = {}

        if ul not in spot_cache:
            try:
                q = get_us_quote_and_bars(db, ul, settings=cfg, rt=rt)
                spot_cache[ul] = safe_float(q.get("price"), strike)
            except HTTPException:
                spot_cache[ul] = max(1.0, strike)

        spot = max(0.5, spot_cache.get(ul, strike))
        contract = chain_cache[cache_key].get(occ)
        try:
            dte_days = max(1, (date.fromisoformat(exp_str) - date.today()).days)
        except ValueError:
            dte_days = 30
        t_years = float(dte_days) / 365.0

        if contract is not None:
            mid = safe_float(contract.get("mid"), 0.0)
            last = safe_float(contract.get("last"), 0.0)
            mark_px = mid if mid > 0 else (last if last > 0 else entry_px)
            iv = safe_float(contract.get("implied_volatility") or contract.get("iv"), 0.45)
            bsm = bsm_price_and_greeks(spot, strike, t_years, r=0.045, q=0.0, sigma=max(0.05, iv), option_type=opt_type)
            u_delta = safe_float(contract.get("delta"), bsm.delta) if contract.get("delta") is not None else bsm.delta
            u_gamma = safe_float(contract.get("gamma"), bsm.gamma) if contract.get("gamma") is not None else bsm.gamma
            u_theta = safe_float(contract.get("theta"), bsm.theta) if contract.get("theta") is not None else bsm.theta
            u_vega = safe_float(contract.get("vega"), bsm.vega) if contract.get("vega") is not None else bsm.vega
        else:
            bsm = bsm_price_and_greeks(spot, strike, t_years, r=0.045, q=0.0, sigma=0.45, option_type=opt_type)
            mark_px = round(max(0.01, safe_float(bsm.price, entry_px)), 4)
            u_delta, u_gamma, u_theta, u_vega = bsm.delta, bsm.gamma, bsm.theta, bsm.vega

        scale = sign * contracts * _MULTIPLIER
        delta = round(safe_float(u_delta * scale, 0.0), 4)
        gamma = round(safe_float(u_gamma * scale, 0.0), 4)
        theta = round(safe_float(u_theta * scale, 0.0), 4)
        vega = round(safe_float(u_vega * scale, 0.0), 4)
        unrealized = round(safe_float((mark_px - entry_px) * scale, 0.0), 2)

    return {
        "position_id": str(row["position_id"]),
        "user_id": str(row["user_id"]),
        "strategy_group_id": grp,
        "strategy_id": grp,
        "underlying": ul,
        "contract_symbol": occ,
        "occ_symbol": occ,
        "option_type": opt_type,
        "strike": round(strike, 4),
        "expiration": exp_str,
        "side": side,
        "contracts": contracts,
        "quantity": contracts,
        "entry_price": round(entry_px, 4),
        "close_price": round(close_px, 4) if close_px is not None else None,
        "exit_price": round(close_px, 4) if close_px is not None else None,
        "mark_price": round(safe_float(mark_px, entry_px), 4),
        "unrealized_pnl": unrealized,
        "realized_pnl": realized,
        "delta": delta,
        "gamma": gamma,
        "theta": theta,
        "vega": vega,
        "status": status,
        "opened_at": str(row.get("opened_at") or ""),
        "closed_at": str(row["closed_at"]) if row.get("closed_at") is not None else None,
        "review_note": str(row.get("review_note") or ""),
    }


def list_us_positions(
    db: DuckDBClient,
    user_id: str,
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """List user's simulated option positions with live MTM PnL and Portfolio Aggregate Greeks."""
    cfg = settings or get_settings()
    rows = db.fetchall_dicts(
        """
        SELECT position_id, user_id, strategy_group_id, underlying, contract_symbol,
               option_type, strike, expiration, side, contracts, entry_price,
               close_price, status, opened_at, closed_at, review_note
        FROM us_option_positions
        WHERE user_id = ?
        ORDER BY opened_at DESC, position_id DESC
        """,
        [user_id],
    )
    spot_cache: dict[str, float] = {}
    chain_cache: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    items = [
        _enrich_position_row(r, spot_cache=spot_cache, chain_cache=chain_cache, db=db, cfg=cfg, rt=rt)
        for r in rows
    ]

    net_delta = net_gamma = net_theta = net_vega = total_unrealized = 0.0
    for it in items:
        if it["status"] == "OPEN":
            net_delta += safe_float(it["delta"], 0.0)
            net_gamma += safe_float(it["gamma"], 0.0)
            net_theta += safe_float(it["theta"], 0.0)
            net_vega += safe_float(it["vega"], 0.0)
            total_unrealized += safe_float(it["unrealized_pnl"], 0.0)

    return {
        "positions": items,
        "portfolio_greeks": {
            "net_delta": round(safe_float(net_delta, 0.0), 4),
            "net_gamma": round(safe_float(net_gamma, 0.0), 4),
            "net_theta": round(safe_float(net_theta, 0.0), 4),
            "net_vega": round(safe_float(net_vega, 0.0), 4),
            "total_unrealized_pnl": round(safe_float(total_unrealized, 0.0), 2),
        },
    }


def create_us_positions(
    db: DuckDBClient,
    user_id: str,
    req: UsPositionCreateRequest,
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Create one or more simulated option positions in `us_option_positions`."""
    legs = _extract_legs_for_create(req)
    now = datetime.now(UTC).replace(tzinfo=None)
    created_ids: list[str] = []
    for leg in legs:
        pid = f"pos-{uuid.uuid4().hex[:12]}"
        created_ids.append(pid)
        db.execute(
            """
            INSERT INTO us_option_positions
            (position_id, user_id, strategy_group_id, underlying, contract_symbol,
             option_type, strike, expiration, side, contracts, entry_price, status, opened_at, review_note)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?)
            """,
            [
                pid,
                user_id,
                leg["strategy_group_id"],
                leg["underlying"],
                leg["contract_symbol"],
                leg["option_type"],
                leg["strike"],
                leg["expiration"],
                leg["side"],
                leg["contracts"],
                leg["entry_price"],
                now,
                leg["review_note"],
            ],
        )

    write_audit_log(
        db,
        category="user_action",
        action="us_position_create",
        actor_user_id=user_id,
        resource_type="us_option_position",
        resource_id=created_ids[0],
        detail={"count": len(created_ids), "underlying": req.underlying.upper()},
    )
    all_data = list_us_positions(db, user_id, settings=settings, rt=rt)
    created_items = [p for p in all_data["positions"] if p["position_id"] in created_ids]
    first = created_items[0] if created_items else None
    return {
        "position_id": first["position_id"] if first else None,
        "position": first,
        "positions": created_items,
    }


def close_us_position(
    db: DuckDBClient,
    user_id: str,
    position_id: str,
    req: UsPositionCloseRequest,
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Close an OPEN simulated position with `exit_price` and `review_note` (409 if already CLOSED)."""
    row = db.fetchone_dict(
        "SELECT position_id, status FROM us_option_positions WHERE position_id = ? AND user_id = ?",
        [position_id, user_id],
    )
    if row is None:
        raise HTTPException(status_code=404, detail="未找到该期权持仓记录")
    if str(row.get("status") or "").upper() == "CLOSED":
        raise HTTPException(status_code=409, detail="该持仓已平仓，请勿重复操作")

    exit_px = req.exit_price if req.exit_price is not None else req.close_price
    if exit_px is None:
        raise HTTPException(status_code=422, detail="平仓价格 exit_price 不能为空")

    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        UPDATE us_option_positions
        SET status = 'CLOSED', close_price = ?, closed_at = ?, review_note = ?
        WHERE position_id = ? AND user_id = ?
        """,
        [round(max(0.0, safe_float(exit_px, 0.0)), 4), now, req.review_note.strip()[:512], position_id, user_id],
    )
    write_audit_log(
        db,
        category="user_action",
        action="us_position_close",
        actor_user_id=user_id,
        resource_type="us_option_position",
        resource_id=position_id,
        detail={"exit_price": exit_px},
    )
    all_data = list_us_positions(db, user_id, settings=settings, rt=rt)
    updated = next(p for p in all_data["positions"] if p["position_id"] == position_id)
    return updated


def patch_us_position(
    db: DuckDBClient,
    user_id: str,
    position_id: str,
    req: UsPositionPatchRequest,
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    row = db.fetchone_dict(
        "SELECT position_id FROM us_option_positions WHERE position_id = ? AND user_id = ?",
        [position_id, user_id],
    )
    if row is None:
        raise HTTPException(status_code=404, detail="未找到该期权持仓记录")
    db.execute(
        "UPDATE us_option_positions SET review_note = ? WHERE position_id = ? AND user_id = ?",
        [req.review_note.strip()[:512], position_id, user_id],
    )
    all_data = list_us_positions(db, user_id, settings=settings, rt=rt)
    return next(p for p in all_data["positions"] if p["position_id"] == position_id)


def delete_us_position(db: DuckDBClient, user_id: str, position_id: str) -> dict[str, Any]:
    row = db.fetchone_dict(
        "SELECT position_id FROM us_option_positions WHERE position_id = ? AND user_id = ?",
        [position_id, user_id],
    )
    if row is None:
        raise HTTPException(status_code=404, detail="未找到该期权持仓记录")
    db.execute(
        "DELETE FROM us_option_positions WHERE position_id = ? AND user_id = ?",
        [position_id, user_id],
    )
    write_audit_log(
        db,
        category="user_action",
        action="us_position_delete",
        actor_user_id=user_id,
        resource_type="us_option_position",
        resource_id=position_id,
    )
    return {"deleted": True, "position_id": position_id}
