"""Centralized monitor rule evaluation hook (Phase 3 will publish alerts via Redis Pub/Sub)."""

from __future__ import annotations

from typing import Any

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.services.monitor_service import evaluate_rules_for_ticks  # noqa: E402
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
    tick_map = {
        str(r["symbol"]).upper(): {
            "price": round(max(0.01, safe_float(r["close"], 0.0)), 2),
            "pct_chg": round(safe_float(r.get("pct_chg"), 0.0), 2),
        }
        for r in snap_rows
    }
    user_rows = db.fetchall_dicts("SELECT DISTINCT user_id FROM monitor_rules WHERE enabled = TRUE")
    total_alerts = 0
    for u in user_rows:
        alerts = evaluate_rules_for_ticks(db, str(u["user_id"]), tick_map)
        total_alerts += len(alerts)

    return {
        "trade_date": str(snap_td)[:10],
        "users_checked": len(user_rows),
        "alerts_triggered": total_alerts,
    }
