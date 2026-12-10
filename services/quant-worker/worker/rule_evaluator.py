"""Centralized monitor rule evaluation hook (Phase 3 will publish alerts via Redis Pub/Sub)."""

from __future__ import annotations

from typing import Any

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.infra.redis_client import INTRADAY_EVENTS_CHANNEL, get_redis_runtime  # noqa: E402
from app.services.monitor_service import (  # noqa: E402
    compute_snapshot_vol_mult_map,
    evaluate_rules_for_ticks,
)
from app.storage.duckdb_client import DuckDBClient  # noqa: E402
from app.utils.math_safe import safe_float  # noqa: E402


def evaluate_all_active_rules_from_latest_snapshot(db: DuckDBClient) -> dict[str, Any]:
    """Evaluate enabled user monitor rules against the latest real market snapshot (zero synthetic ticks)."""
    snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if snap_td is None:
        return {"trade_date": None, "users_checked": 0, "alerts_triggered": 0}

    snap_rows = db.fetchall_dicts(
        "SELECT symbol, close, pct_chg FROM screener_daily_snapshot WHERE trade_date = ?",
        [str(snap_td)],
    )
    tick_map = {}
    for r in snap_rows:
        px = safe_float(r.get("close"), 0.0)
        if px <= 0:
            continue
        tick_map[str(r["symbol"]).upper()] = {
            "price": round(px, 2),
            "pct_chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
        }
    vol_map = compute_snapshot_vol_mult_map(db, str(snap_td), list(tick_map.keys()))
    for sym, vm in vol_map.items():
        if sym in tick_map:
            tick_map[sym]["vol_mult"] = vm
    user_rows = db.fetchall_dicts("SELECT DISTINCT user_id FROM monitor_rules WHERE enabled = TRUE")
    rt = get_redis_runtime()
    total_alerts = 0
    for u in user_rows:
        uid = str(u["user_id"])
        alerts = evaluate_rules_for_ticks(db, uid, tick_map)
        for ra in alerts:
            rt.publish_event(
                {"type": "rule_triggered", "target_user_id": uid, **ra},
                channel=INTRADAY_EVENTS_CHANNEL,
            )
        total_alerts += len(alerts)

    return {
        "trade_date": str(snap_td)[:10],
        "users_checked": len(user_rows),
        "alerts_triggered": total_alerts,
    }
