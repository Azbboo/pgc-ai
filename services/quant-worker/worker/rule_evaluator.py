"""Publish A-share price alerts only for a recent sync in the current trading session."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.domains.market.freshness import eligible_batch, in_session  # noqa: E402
from app.domains.market.pulse_fields import observed  # noqa: E402
from app.domains.monitor.away import record as record_checks  # noqa: E402
from app.domains.monitor.history import record_alert  # noqa: E402
from app.domains.monitor.preferences import preferences  # noqa: E402
from app.infra.redis_client import INTRADAY_EVENTS_CHANNEL, get_redis_runtime  # noqa: E402
from app.services.monitor_service import (  # noqa: E402
    compute_snapshot_vol_mult_map,
    evaluate_rules_for_ticks,
)
from app.storage.duckdb_client import DuckDBClient  # noqa: E402
from app.utils.math_safe import safe_float  # noqa: E402

_SHANGHAI = ZoneInfo("Asia/Shanghai")


def evaluate_all_active_rules_from_latest_snapshot(
    db: DuckDBClient,
    *,
    now_cn: datetime | None = None,
) -> dict[str, Any]:
    """Skip historical, undated or stale intraday snapshots before evaluating any user rule."""
    cn = now_cn or datetime.now(_SHANGHAI)
    cn = cn.astimezone(_SHANGHAI) if cn.tzinfo else cn.replace(tzinfo=_SHANGHAI)
    snap_td = db.fetch_scalar(
        "SELECT MAX(trade_date) FROM screener_daily_snapshot WHERE trade_date<=?", [cn.date()]
    )
    if snap_td is None:
        return {"trade_date": None, "users_checked": 0, "alerts_triggered": 0}

    day = str(snap_td)[:10]
    skipped = {"trade_date": day, "users_checked": 0, "alerts_triggered": 0}
    if day != cn.date().isoformat() or not in_session(cn):
        return {**skipped, "reason": "outside_current_session"}
    rt = get_redis_runtime()
    # Use the daily refresh timestamp, never a heartbeat or an unrelated backfill.
    meta = rt.get_json(f"pgc:screener:last_sync:{day}")
    verified, reason = eligible_batch(day, cn, meta)
    if reason:
        return {**skipped, "reason": reason}

    synced_at = datetime.fromtimestamp(safe_float(meta["ts"]), tz=_SHANGHAI)
    snap_rows = db.fetchall_dicts(
        "SELECT symbol, close, pct_chg FROM screener_daily_snapshot WHERE trade_date = ?",
        [str(snap_td)],
    )
    tick_map = {}
    for r in snap_rows:
        symbol = str(r["symbol"]).upper()
        if symbol not in verified:
            continue
        px = safe_float(r.get("close"), 0.0)
        if px <= 0:
            continue
        tick_map[symbol] = {
            "price": round(px, 2),
            "pct_chg": observed(r.get("pct_chg")),
        }
    vol_map = compute_snapshot_vol_mult_map(db, day, list(tick_map), now_cn=synced_at)
    for sym, vm in vol_map.items():
        if sym in tick_map:
            tick_map[sym]["vol_mult"] = vm
    user_rows = db.fetchall_dicts(
        "SELECT DISTINCT user_id FROM monitor_rules WHERE enabled = TRUE "
        "AND COALESCE(market, 'CN_A') = 'CN_A' AND user_id != 'user-demo-trader'"
    )
    total_alerts = 0
    for u in user_rows:
        uid = str(u["user_id"])
        checked: list[dict[str, Any]] = []
        alerts = evaluate_rules_for_ticks(db, uid, tick_map, at=synced_at, checked=checked)
        if not checked:
            continue
        policy = preferences(db, uid)
        if policy.get("away_from") and not policy.get("away_until"):
            record_checks(rt, uid, policy, synced_at, checked)
        for ra in alerts:
            event = record_alert(db, uid, "CN_A", ra, at=synced_at, policy=policy)
            if not event:
                continue
            total_alerts += 1
            rt.publish_event(
                {
                    "type": "rule_triggered",
                    "target_user_id": uid,
                    "trade_date": day,
                    "snapshot_synced_at": synced_at.isoformat(),
                    **event,
                },
                channel=INTRADAY_EVENTS_CHANNEL,
            )

    return {
        "trade_date": day,
        "users_checked": len(user_rows),
        "alerts_triggered": total_alerts,
    }
