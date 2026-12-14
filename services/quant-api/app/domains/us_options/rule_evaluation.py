"""Run the same entitlement, priority, grouping and delivery policy in the worker and inbox."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from app.domains.membership.entitlement import get_user_entitlement
from app.domains.monitor.history import record_alert
from app.domains.monitor.preferences import preferences
from app.domains.monitor.quota_order import selected
from app.domains.us_options.observations import NY
from app.domains.us_options.rule_evidence import hit, observations
from app.domains.us_options.rule_options import approved, details
from app.domains.us_options.watch_health import checked
from app.infra.redis_client import US_ALERT_CHANNEL, RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient, get_db

Row = dict[str, Any]


def _parse_ts_utc(raw: object) -> datetime | None:
    if raw:
        try:
            dt = datetime.fromisoformat(str(raw))
            return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
        except (TypeError, ValueError):
            pass
    return None


def _active(db: DuckDBClient, rt: RedisRuntime, symbols: set[str], at: datetime) -> list[Row]:
    if not symbols:
        return []
    # Preserve quota order across all the owner's rules, even on a poll for one symbol.
    pool = db.fetchall_dicts("""SELECT rule_id,user_id,symbol,underlying_symbol,asset_class,name,rule_type,
        threshold,note,last_triggered_at,created_at,meta_json
        FROM monitor_rules WHERE market='US' AND enabled=TRUE ORDER BY user_id,created_at,rule_id""")
    result = []
    grouped: dict[str, list[Row]] = {}
    for row in pool:
        if row["user_id"] != "user-demo-trader":
            grouped.setdefault(row["user_id"], []).append(row)
    for owner, rows in grouped.items():
        if any(row["symbol"].removeprefix("O:") in symbols for row in rows):
            active = selected(db, owner, "US", rows, get_user_entitlement(db, owner, rt=rt), at)
            result.extend(row for row in active if row["symbol"].removeprefix("O:") in symbols)
    return result


def evaluate_us_monitor_rules(
    db: DuckDBClient | None = None,
    *,
    quotes: Mapping[str, Any] | None = None,
    structures: Mapping[str, Any] | None = None,
    chains: Mapping[str, Any] | None = None,
    rt: RedisRuntime | None = None,
    cooldown_seconds: float = 60.0,
    publish: bool = True,
    at: datetime | None = None,
) -> list[Row]:
    clock = at or datetime.now(UTC)
    if clock.tzinfo is None:
        return []
    now = clock.astimezone(NY)
    points, walls = observations(quotes or {}, chains or {}, structures or {}, now)
    if not points and not walls:
        return []
    target = db or get_db()
    redis = rt or get_redis_runtime()
    triggered = []
    policies = {}
    for row in _active(target, redis, set(points) | set(walls), now):
        owner = row["user_id"]
        kind = row["rule_type"]
        sym = row["symbol"]
        ul = row["underlying_symbol"] or sym
        structure = kind in ("GEX_WALL_TOUCH", "ZERO_GAMMA_CROSS")
        point = walls.get(ul) if structure else points.get(sym.removeprefix("O:"))
        if not point:
            continue
        if kind.startswith("OPTION_"):
            from app.engines.us_options.flow_detector import parse_occ_symbol

            parsed = parse_occ_symbol(sym)
            if not parsed or parsed[0] != ul or row["asset_class"] != "OPTION":
                continue
        elif ul != sym or row["asset_class"] == "OPTION":
            continue
        start = _parse_ts_utc(details(row.get("meta_json")).get("active_since")) or _parse_ts_utc(
            row.get("created_at")
        )
        if not start or point["at"] < start:
            continue
        if owner not in policies:
            policies[owner] = preferences(target, owner, "US")
        policy = policies[owner]
        delayed = point["is_delayed"]
        if delayed and not policy["settings"].get("delayed_watch"):
            continue
        message = hit(row, point)
        if message is None:
            continue
        checked(redis, row, now, point, bool(message))
        if not message:
            continue
        prev = _parse_ts_utc(row.get("last_triggered_at"))
        if prev and (now - prev).total_seconds() < cooldown_seconds:
            continue
        lag = point["delay_minutes"]
        if delayed:
            message = f"延迟 {lag} 分钟观察 · " + message
        plan = approved(row)
        payload = {
            "rule_id": row["rule_id"],
            "symbol": sym,
            "underlying_symbol": ul,
            "name": row.get("name") or sym,
            "source": "rule",
            "market": "US",
            "subject": row["rule_id"],
            "rule_type": kind,
            "price": point["price"],
            "iv": point["iv"],
            "threshold": row["threshold"],
            "message": message,
            "priority": 2 if plan and not delayed else 4,
            "triggered_at": now.astimezone(UTC).isoformat(),
            "market_time": point["at"].astimezone(UTC).isoformat(),
            "is_delayed": delayed,
            "delay_minutes": lag,
            "basis": point["basis"],
            "confirmed_plan": plan,
        }
        saved = record_alert(target, owner, "US", payload, at=now, policy=policy)
        if not saved:
            continue
        if publish:
            redis.publish_event(
                {
                    "type": "rule_triggered",
                    "target_user_id": owner,
                    "synthetic_ticks": False,
                    "payload": saved,
                },
                channel=US_ALERT_CHANNEL,
            )
        triggered.append(saved)
    return triggered
