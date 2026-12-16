"""Read the existing CN snapshot timestamps without triggering a market refresh."""

import json
from datetime import UTC, date, datetime, time
from typing import Any

from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from app.config import Settings
from app.domains.market import sessions
from app.domains.market.freshness import MAX_SYNC_AGE_SECONDS
from app.infra.redis_client import get_redis_runtime
from app.schemas import IntradayFreshnessStatus
from app.storage.duckdb_client import DuckDBClient


def _in_window(cn: datetime) -> bool:
    clock = cn.time().replace(second=0, microsecond=0)
    return time(9, 20) <= clock <= time(11, 35) or time(12, 55) <= clock <= time(15, 5)


def _read_metadata(settings: Settings, keys: list[str]) -> dict[str, Any]:
    try:
        if not settings.redis_url.strip():
            return get_redis_runtime(settings).get_json_many(keys)
        # The shared cache client has multi-second timeouts and retries. A liveness
        # probe gets just one short MGET, without changing the application pool.
        with Redis.from_url(
            settings.redis_url, socket_connect_timeout=0.1, socket_timeout=0.15,
            retry=Retry(NoBackoff(), 0),
        ) as client:
            values = client.mget(keys)
    except Exception:
        return {}
    result = {}
    for key, raw in zip(keys, values, strict=False):
        if raw:
            try:
                result[key] = json.loads(raw)
            except (TypeError, ValueError):
                continue
    return result


def _timestamp(source: str, row: object, day: date) -> datetime | None:
    if not isinstance(row, dict):
        return None
    try:
        if source == "market_snapshot":
            stamp = datetime.fromisoformat(row.get("quotes_observed_at") or row.get("updated_at"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=UTC)
        elif source == "screener":
            stamp = datetime.fromtimestamp(row["ts"], UTC)
        else:
            stamp = datetime.combine(day, time.fromisoformat(row["fetched_at"]), sessions.CN)
        return stamp.astimezone(UTC)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def _latest(db: DuckDBClient, settings: Settings, now: datetime) -> tuple[datetime | None, str, bool]:
    day = now.date()
    # The full live_daily payload has no timestamp. Its bars are not evidence of freshness.
    keys = {
        "market_snapshot": "pgc:market:snapshot:latest",
        "screener": f"pgc:screener:last_sync:{day}",
        "live_limit_pool": f"pgc:strategy:live_limit_pool:v2:{day}",
    }
    rows = _read_metadata(settings, list(keys.values()))
    observations = []
    failed_today = False
    for source in ("market_snapshot", "screener"):
        row = rows.get(keys[source])
        if not isinstance(row, dict):
            continue
        stamp = _timestamp(source, row, day)
        observed_day = stamp.astimezone(sessions.CN).date().isoformat() if stamp else None
        if source == "market_snapshot" and (row.get("synced") is False or row.get("daily_days_fetched") == 0):
            # A failed heartbeat can still name the previous day's last successful trade.
            failed_today = (observed_day or row.get("trade_date")) == day.isoformat()
        elif stamp and row.get("trade_date", observed_day) == observed_day:
            observations.append((stamp, f"redis:{source}"))
    today = [item for item in observations if item[0].astimezone(sessions.CN).date() == day]
    if today:
        return *max(today), False
    if failed_today:
        return None, "redis:market_snapshot", True

    # Auxiliary activity cannot override stale or explicitly failed full-market data.
    pool = rows.get(keys["live_limit_pool"])
    if isinstance(pool, dict) and pool.get("trade_date", day.isoformat()) == day.isoformat():
        if stamp := _timestamp("live_limit_pool", pool, day):
            return stamp, "redis:live_limit_pool", False
    try:
        path = getattr(db, "olap", db).db_path
        modified = datetime.fromtimestamp(path.stat().st_mtime, sessions.CN)
        if modified.date() == day and sessions.session_day(day) and _in_window(modified):
            return modified.astimezone(UTC), "duckdb_mtime", False
    except (AttributeError, OSError, ValueError, OverflowError):
        pass
    return *max(observations, default=(None, "")), False


def intraday_freshness(db: DuckDBClient, settings: Settings) -> IntradayFreshnessStatus:
    now = sessions.now_cn()
    last, source, failed_today = _latest(db, settings, now)
    active = sessions.session_day(now.date()) and _in_window(now)
    age = None
    if active and last and last.astimezone(sessions.CN).date() == now.date():
        age = max(0, int((now.astimezone(UTC) - last).total_seconds()))
    fresh = age <= MAX_SYNC_AGE_SECONDS if age is not None else not failed_today and now.time() < time(9, 27)
    return IntradayFreshnessStatus(
        status="closed" if not active else "live" if fresh else "stale",
        is_trading_session=active,
        last_snapshot_at=last.isoformat() if last else None,
        stale_seconds=age,
        source=source,
    )
