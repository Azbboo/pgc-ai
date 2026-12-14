"""US Options Simulation & Recording Ledger Service (`us_option_positions`)."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.domains.audit.logger import write_audit_log
from app.domains.us_options.market_service import (
    validate_expiration_date,
)
from app.domains.us_options.marks import QuoteBook
from app.domains.us_options.observations import NY
from app.domains.us_options.position_receipts import begin_order
from app.domains.us_options.schemas import (
    UsPositionCloseRequest,
    UsPositionCreateRequest,
    UsPositionLegInput,
    UsPositionPatchRequest,
)
from app.domains.us_options.universe_service import normalize_us_symbol
from app.engines.us_options.flow_detector import parse_occ_symbol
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

    if parsed != (default_underlying.strip().upper(), exp, opt_type, strike) or opt_raw not in (
        "p",
        "put",
        "c",
        "call",
    ):
        raise HTTPException(422, "合约代码与标的、方向、行权价或日期不一致")
    if qty_raw and contracts_raw and qty_raw != contracts_raw:
        raise HTTPException(422, "请核对合约张数")
    if entry_price is None or safe_float(entry_price, 0) <= 0 or round(entry_price, 4) <= 0:
        raise HTTPException(422, "请填写大于零的开仓均价")
    if exp < datetime.now(NY).date().isoformat():
        raise HTTPException(422, "已到期合约不可模拟开仓")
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
    names = {
        name.strip()
        for item in [req, *(req.legs or [])]
        for name in [item.strategy_id, item.strategy_group_id]
        if name and name.strip()
    }
    if len(names) > 1:
        raise HTTPException(422, "各腿组合编号须一致")
    default_grp = next(iter(names), "sim-" + uuid.uuid4().hex[:20])
    try:
        symbol = normalize_us_symbol(req.underlying)
    except ValueError as exc:
        raise HTTPException(422, "请核对标的代码") from exc
    for candidate in req.legs or [req]:
        if candidate.underlying and candidate.underlying.strip().upper() != symbol:
            raise HTTPException(422, "只可在同一标的下模拟开仓")
        if (
            candidate.occ_symbol
            and candidate.option_symbol
            and parse_occ_symbol(candidate.option_symbol) != parse_occ_symbol(candidate.occ_symbol)
        ):
            raise HTTPException(422, "合约代码不一致")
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
                    group_override=None,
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
    book: QuoteBook,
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

    mark = book.mark(ul, occ, row.get("opened_at")) if status == "OPEN" else {}
    scale = sign * contracts * _MULTIPLIER
    mark_px = mark.get("price") if status == "OPEN" else close_px
    realized = (
        round((close_px - entry_px) * scale, 2) if status == "CLOSED" and close_px is not None else None
    )
    unrealized = round((mark_px - entry_px) * scale, 2) if status == "OPEN" and mark_px is not None else None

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
        "mark_price": mark_px,
        "unrealized_pnl": unrealized,
        "realized_pnl": realized,
        "mark_stamp": mark.get("stamp", ""),
        "mark_reason": mark.get("reason", ""),
        "reference_price": mark.get("reference"),
        "mark_method": mark.get("method", ""),
        "mark_delayed": mark.get("delayed", True),
        **{
            key: round(mark[key] * scale, 4) if mark.get(key) is not None else None
            for key in ("delta", "gamma", "theta", "vega")
        },
        "status": status,
        "opened_at": str(row.get("opened_at") or ""),
        "closed_at": str(row["closed_at"]) if row.get("closed_at") is not None else None,
        "entry_note": str(row.get("entry_note") or ""),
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
               close_price, status, opened_at, closed_at, entry_note, review_note
        FROM us_option_positions
        WHERE user_id = ?
        ORDER BY opened_at DESC, position_id DESC
        """,
        [user_id],
    )
    book = QuoteBook(db, cfg, rt)
    items = [_enrich_position_row(row, book=book) for row in rows]
    opened = [p for p in items if p["status"] == "OPEN"]
    marked = [p for p in opened if p["unrealized_pnl"] is not None]
    fields = ("delta", "gamma", "theta", "vega")
    greeks = [p for p in opened if all(p[k] is not None for k in fields)]
    same_clock = len({p["mark_stamp"] for p in marked}) == 1
    return {
        "positions": items,
        "portfolio_greeks": {
            "open_count": len(opened),
            "marked_count": len(marked),
            "greeks_count": len(greeks),
            "complete": bool(opened and len(marked) == len(opened) == len(greeks) and same_clock),
            **{"net_" + k: round(sum(p[k] for p in greeks), 4) if greeks else None for k in fields},
            "total_unrealized_pnl": round(sum(p["unrealized_pnl"] for p in marked), 2)
            if same_clock and len(marked) == len(opened)
            else None,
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
    now = datetime.now(UTC).replace(tzinfo=None)
    with db.oltp_transaction() as tx:
        created_ids, fresh = begin_order(tx, user_id, req, now)
        legs = _extract_legs_for_create(req) if fresh else []
        for index, leg in enumerate(legs):
            pid = created_ids[index]
            tx.execute(
                """
                INSERT INTO us_option_positions
                (position_id, user_id, strategy_group_id, underlying, contract_symbol,
                 option_type, strike, expiration, side, contracts, entry_price, status, opened_at, entry_note, review_note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?, ?)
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
                    leg["review_note"],
                ],
            )

    if fresh:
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
    by_id = {p["position_id"]: p for p in all_data["positions"]}
    if any(pid not in by_id for pid in created_ids):
        raise HTTPException(409, "本次模拟开仓已有记录被移除，请刷新核对")
    created_items = [by_id[pid] for pid in created_ids]
    first = created_items[0]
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
    if (
        exit_px is None
        or not math.isfinite(exit_px)
        or (req.exit_price is not None and req.close_price is not None and req.exit_price != req.close_price)
    ):
        raise HTTPException(422, "请核对平仓价格")
    now = datetime.now(UTC).replace(tzinfo=None)
    with db.oltp_transaction() as tx:
        changed = tx.fetchone_dict(
            """
            UPDATE us_option_positions SET status='CLOSED',close_price=?,closed_at=?,
                review_note=CASE WHEN ?='' THEN review_note ELSE ? END
            WHERE position_id=? AND user_id=? AND status='OPEN' RETURNING position_id
        """,
            [round(exit_px, 4), now, req.review_note.strip(), req.review_note.strip(), position_id, user_id],
        )
        if not changed:
            raise HTTPException(409, "该持仓已平仓，请勿重复操作")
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
