"""US Options Grounding Context Builder for AI Copilot (Spot, IVR, 3 Expirations, GEX, Flow)."""

from __future__ import annotations

from typing import Any

from app.config import Settings, get_settings
from app.domains.us_options.flow_service import list_us_flow
from app.domains.us_options.market_service import (
    get_us_expirations,
    get_us_gex_structure,
    get_us_quote_and_bars,
    validate_pool_symbol,
)
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient, get_db
from app.storage.us_duckdb_client import UsDuckDBClient, get_us_duckdb
from app.utils.math_safe import safe_div, safe_float


def _compute_252d_ivr(us_db: UsDuckDBClient | None, underlying: str) -> float:
    """Compute 252-day Implied Volatility Rank (0..100) from US historical IV table."""
    if us_db is None:
        return 50.0
    try:
        stats = us_db.fetchone_dict(
            """
            SELECT MIN(atm_iv_30d) AS iv_low,
                   MAX(atm_iv_30d) AS iv_high,
                   (SELECT atm_iv_30d FROM us_iv_history_daily
                    WHERE underlying = ? ORDER BY trade_date DESC LIMIT 1) AS iv_cur,
                   (SELECT iv_rank_252d FROM us_iv_history_daily
                    WHERE underlying = ? ORDER BY trade_date DESC LIMIT 1) AS stored_ivr
            FROM us_iv_history_daily
            WHERE underlying = ?
            """,
            [underlying, underlying, underlying],
        )
        if not stats:
            return 50.0
        iv_low = safe_float(stats.get("iv_low"), -1.0)
        iv_high = safe_float(stats.get("iv_high"), -1.0)
        iv_cur = safe_float(stats.get("iv_cur"), -1.0)
        if iv_cur >= 0.0 and iv_high > iv_low and iv_low >= 0.0:
            ivr = 100.0 * safe_div(iv_cur - iv_low, iv_high - iv_low, 0.5)
            return round(max(0.0, min(100.0, ivr)), 2)
        if stats.get("stored_ivr") is not None:
            return round(max(0.0, min(100.0, safe_float(stats["stored_ivr"], 50.0))), 2)
    except Exception:
        pass
    return 50.0


def build_us_options_context(
    underlying: str,
    *,
    db: DuckDBClient | None = None,
    us_db: UsDuckDBClient | None = None,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Assemble grounded US options context: spot, IVR, 3 expirations, GEX walls, Max Pain & 30m flow."""
    target_db = db or get_db()
    cfg = settings or get_settings()
    olap = us_db or get_us_duckdb(cfg)
    redis_rt = rt or get_redis_runtime(cfg)

    sym, meta = validate_pool_symbol(target_db, underlying)
    quote = get_us_quote_and_bars(target_db, sym, period="day", limit=30, settings=cfg, rt=redis_rt, us_db=olap)
    exps_payload = get_us_expirations(target_db, sym, settings=cfg, rt=redis_rt)
    expirations = exps_payload.get("expirations", [])[:3]
    primary_exp = str(expirations[0]["expiration"]) if expirations else None

    structure = get_us_gex_structure(target_db, sym, expiration=primary_exp, settings=cfg, rt=redis_rt, us_db=olap)
    flow_payload = list_us_flow(target_db, underlying=sym, limit=6, settings=cfg, rt=redis_rt)
    recent_flow = [
        {
            "option_symbol": ev["option_symbol"],
            "option_type": ev["option_type"],
            "strike": ev["strike"],
            "expiration": ev["expiration"],
            "notional_usd": ev["notional_usd"],
            "side_sentiment": ev["side_sentiment"],
            "flow_tag": ev["flow_tag"],
            "vol_gt_oi": ev["vol_gt_oi"],
        }
        for ev in flow_payload.get("events", [])[:6]
    ]

    spot = round(safe_float(quote.get("price"), 0.0), 4)
    pct_chg = round(safe_float(quote.get("pct_chg"), 0.0), 2)
    ivr = _compute_252d_ivr(olap, sym)

    return {
        "underlying": sym,
        "name_cn": str(meta.get("name_cn") or sym),
        "spot": spot,
        "spot_price": spot,
        "pct_chg": pct_chg,
        "ivr": ivr,
        "iv_rank_252d": ivr,
        "expirations": [
            {
                "expiration": str(e["expiration"]),
                "dte": int(e["dte"]),
                "cycle_type": str(e.get("cycle_type") or "WEEKLY"),
            }
            for e in expirations
        ],
        "call_wall": structure.get("call_wall"),
        "put_wall": structure.get("put_wall"),
        "zero_gamma_flip": structure.get("zero_gamma_flip"),
        "total_net_gex": round(safe_float(structure.get("total_net_gex"), 0.0), 2),
        "max_pain": structure.get("max_pain"),
        "recent_flow_30m": recent_flow,
        "is_delayed": bool(quote.get("is_delayed", True)),
        "delay_minutes": int(quote.get("delay_minutes", 15)),
        "source_mode": str(quote.get("source_mode") or "starter_delayed"),
    }
