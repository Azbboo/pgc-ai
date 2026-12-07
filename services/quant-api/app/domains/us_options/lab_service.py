"""US Options Payoff Sandbox & Saved Strategy Templates Service."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime
from typing import Any

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.domains.audit.logger import write_audit_log
from app.domains.us_options.market_service import get_us_quote_and_bars
from app.domains.us_options.schemas import (
    UsLabLegInput,
    UsLabSimulateRequest,
    UsStrategyCreateRequest,
)
from app.domains.us_options.universe_service import normalize_us_symbol
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.engines.us_options.pricing_bsm import (
    StrategyLegInput,
    bsm_price_and_greeks,
    simulate_strategy_payoff,
)
from app.infra.redis_client import RedisRuntime
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _build_spot_grid(spot: float, strikes: list[float]) -> list[float]:
    low_ref = min([spot * 0.72, *strikes]) * 0.96
    high_ref = max([spot * 1.28, *strikes]) * 1.04
    low = max(0.5, round(low_ref, 2))
    high = max(low + 5.0, round(high_ref, 2))
    steps = 40
    step_val = (high - low) / steps
    grid = {round(low + i * step_val, 4) for i in range(steps + 1)}
    grid.add(round(spot, 4))
    return sorted(grid)


def _resolve_leg_input(leg: UsLabLegInput, default_underlying: str, spot: float, r: float) -> StrategyLegInput:
    raw_occ = (leg.occ_symbol or leg.option_symbol or "").strip()
    parsed = parse_occ_symbol(raw_occ) if raw_occ else None
    if raw_occ and parsed is None and (leg.strike is None or not (leg.option_type or leg.contract_type)):
        raise HTTPException(status_code=422, detail=f"无效的期权合约代码: {raw_occ}")

    opt_type_raw = (leg.option_type or leg.contract_type or (parsed[2] if parsed else "call")).strip().lower()
    opt_type = "put" if opt_type_raw in ("p", "put") else "call"
    strike = safe_float(leg.strike, parsed[3] if parsed else 0.0)
    if strike <= 0.0:
        raise HTTPException(status_code=422, detail="期权行权价必须大于 0")

    exp_str = (leg.expiration or (parsed[1] if parsed else "")).strip()
    if leg.dte is not None:
        dte = max(0.0, safe_float(leg.dte, 30.0))
    elif exp_str:
        try:
            dte = float(max(0, (date.fromisoformat(exp_str[:10]) - date.today()).days))
        except ValueError:
            dte = 30.0
    else:
        dte = 30.0

    contracts = leg.quantity if leg.quantity is not None else (leg.contracts or 1)
    iv = safe_float(leg.iv, 0.42) if leg.iv is not None else 0.42
    if leg.entry_price is not None:
        entry_px = safe_float(leg.entry_price, 0.0)
    else:
        t_years = max(1.0, dte) / 365.0
        entry_px = round(bsm_price_and_greeks(spot, strike, t_years, r=r, q=0.0, sigma=iv, option_type=opt_type).price, 4)

    return StrategyLegInput(
        option_type=opt_type,
        side=leg.side,
        strike=strike,
        contracts=max(1, int(contracts)),
        entry_price=max(0.0, entry_px),
        iv=max(0.01, iv),
        dte=dte,
        option_symbol=raw_occ.upper() or f"{default_underlying}:{opt_type}:{strike}",
    )


def simulate_us_lab(
    db: DuckDBClient,
    req: UsLabSimulateRequest,
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Simulate multi-leg strategy payoff curves, breakevens, extrema & aggregate Greeks."""
    cfg = settings or get_settings()
    try:
        sym = normalize_us_symbol(req.underlying)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if req.spot_price is not None and req.spot_price > 0:
        spot = safe_float(req.spot_price, 100.0)
    else:
        quote_bundle = get_us_quote_and_bars(db, sym, settings=cfg, rt=rt)
        spot = max(0.5, safe_float(quote_bundle.get("price"), 100.0))

    resolved_legs = [_resolve_leg_input(leg, sym, spot, req.r) for leg in req.legs]
    strikes = [leg.strike for leg in resolved_legs]
    spot_grid = _build_spot_grid(spot, strikes)

    sim = simulate_strategy_payoff(
        legs=resolved_legs,
        spot_grid=spot_grid,
        iv_shift=safe_float(req.iv_shift, 0.0),
        dte_offset=safe_float(req.dte_offset, 0.0),
        r=safe_float(req.r, 0.045),
        spot_current=spot,
    )
    exp_curve = [round(safe_float(v, 0.0), 4) for v in sim.expiration_pnl]
    tn_curve = [round(safe_float(v, 0.0), 4) for v in sim.tn_pnl]
    return {
        "underlying": sym,
        "spot_price": round(spot, 4),
        "spot_grid": [round(safe_float(s, 0.0), 4) for s in sim.spot_grid],
        "expiration_payoff": exp_curve,
        "t_plus_n_payoff": tn_curve,
        "expiration_pnl": exp_curve,
        "tn_pnl": tn_curve,
        "breakevens": [round(safe_float(b, 0.0), 4) for b in sim.breakevens],
        "max_profit": round(safe_float(sim.max_profit, 0.0), 2) if sim.max_profit is not None else None,
        "max_loss": round(safe_float(sim.max_loss, 0.0), 2) if sim.max_loss is not None else None,
        "grid_max_profit": round(safe_float(sim.grid_max_profit, 0.0), 2),
        "grid_max_loss": round(safe_float(sim.grid_max_loss, 0.0), 2),
        "aggregate_greeks": {
            "net_delta": round(safe_float(sim.net_greeks.net_delta, 0.0), 4),
            "net_gamma": round(safe_float(sim.net_greeks.net_gamma, 0.0), 4),
            "net_theta": round(safe_float(sim.net_greeks.net_theta, 0.0), 4),
            "net_vega": round(safe_float(sim.net_greeks.net_vega, 0.0), 4),
            "net_rho": round(safe_float(sim.net_greeks.net_rho, 0.0), 4),
        },
        "net_entry_cost": round(safe_float(sim.net_entry_cost, 0.0), 2),
    }


def _row_to_strategy_item(row: dict[str, Any]) -> dict[str, Any]:
    raw_legs = row.get("legs_json") or "[]"
    try:
        legs = json.loads(raw_legs) if isinstance(raw_legs, str) else list(raw_legs)
    except Exception:
        legs = []
    return {
        "strategy_id": str(row["strategy_id"]),
        "user_id": str(row["user_id"]),
        "underlying": str(row["underlying"]),
        "strategy_name": str(row["strategy_name"]),
        "strategy_type": str(row["strategy_type"]),
        "legs": legs if isinstance(legs, list) else [],
        "notes": str(row.get("notes") or ""),
        "created_at": str(row.get("created_at") or ""),
        "updated_at": str(row.get("updated_at") or ""),
    }


def list_us_strategies(db: DuckDBClient, user_id: str) -> list[dict[str, Any]]:
    rows = db.fetchall_dicts(
        "SELECT strategy_id, user_id, underlying, strategy_name, strategy_type, legs_json, notes, created_at, updated_at "
        "FROM us_option_strategies WHERE user_id = ? ORDER BY updated_at DESC, created_at DESC",
        [user_id],
    )
    return [_row_to_strategy_item(r) for r in rows]


def create_us_strategy(db: DuckDBClient, user_id: str, req: UsStrategyCreateRequest) -> dict[str, Any]:
    try:
        sym = normalize_us_symbol(req.underlying)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    sid = f"strat-{uuid.uuid4().hex[:12]}"
    now = datetime.now(UTC).replace(tzinfo=None)
    legs_payload = [leg.model_dump(exclude_none=True) for leg in req.legs]
    legs_json = json.dumps(legs_payload, ensure_ascii=False)
    db.execute(
        """
        INSERT INTO us_option_strategies
        (strategy_id, user_id, underlying, strategy_name, strategy_type, legs_json, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            sid,
            user_id,
            sym[:16],
            req.strategy_name.strip()[:64],
            req.strategy_type.strip().upper()[:32],
            legs_json,
            req.notes.strip()[:512],
            now,
            now,
        ],
    )
    write_audit_log(
        db,
        category="user_action",
        action="us_strategy_create",
        actor_user_id=user_id,
        resource_type="us_option_strategy",
        resource_id=sid,
        detail={"underlying": sym, "strategy_type": req.strategy_type},
    )
    row = db.fetchone_dict(
        "SELECT strategy_id, user_id, underlying, strategy_name, strategy_type, legs_json, notes, created_at, updated_at "
        "FROM us_option_strategies WHERE strategy_id = ?",
        [sid],
    )
    assert row is not None
    return _row_to_strategy_item(row)


def delete_us_strategy(db: DuckDBClient, user_id: str, strategy_id: str) -> dict[str, Any]:
    row = db.fetchone_dict(
        "SELECT strategy_id FROM us_option_strategies WHERE strategy_id = ? AND user_id = ?",
        [strategy_id, user_id],
    )
    if row is None:
        raise HTTPException(status_code=404, detail="未找到该期权策略模板")
    db.execute(
        "DELETE FROM us_option_strategies WHERE strategy_id = ? AND user_id = ?",
        [strategy_id, user_id],
    )
    write_audit_log(
        db,
        category="user_action",
        action="us_strategy_delete",
        actor_user_id=user_id,
        resource_type="us_option_strategy",
        resource_id=strategy_id,
    )
    return {"deleted": True, "strategy_id": strategy_id}
