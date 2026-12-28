"""Read the existing CN snapshot timestamps without triggering a market refresh."""

import json
from datetime import UTC, date, datetime, time
from typing import Any

import duckdb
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


_BATCH_KEYS = frozenset({
    "publication", "duckdb_ready", "duckdb_published", "is_closed_final", "is_settled_final",
    "quotes_observed_at", "latest_requested", "accepted", "submitted", "reason", "receipt_count",
    "receipt_id", "receipt_binding", "responded_at", "requested_at", "verified_symbols", "screener_shared",
})


def batch_metadata(row):
    return not _BATCH_KEYS.isdisjoint(row)


def valid_observation(row, stamp):
    """Validate explicit evidence, including partial records during a rolling upgrade."""
    if not stamp or not stamp.tzinfo or row.get("latest_requested", True) is not True:
        return False
    if row.get("reason", "accepted") != "accepted" or row.get("synced") is False:
        return False
    for key in ("submitted", "accepted", "receipt_count"):
        if key in row and (type(row[key]) is not int or row[key] <= 0):
            return False
    if "submitted" in row and row["submitted"] < row.get("accepted", 0):
        return False
    if "receipt_id" in row and not row["receipt_id"]:
        return False
    if "verified_symbols" in row:
        symbols = row["verified_symbols"]
        if (not isinstance(symbols, list) or not symbols or not all(isinstance(s, str) and s.strip() for s in symbols)
                or len(set(symbols)) != len(symbols) or len(symbols) != row.get("accepted", len(symbols))):
            return False
    observed = stamp.timestamp()
    for key in ("requested_at", "ts", "responded_at"):
        if key not in row:
            continue
        t = row[key]
        if not isinstance(t, (int, float)) or not 0 < t <= observed + 0.000001:
            return False
        if key == "responded_at" and abs(t - observed) > 0.000001:
            return False
        if datetime.fromtimestamp(t, sessions.CN).date() != stamp.astimezone(sessions.CN).date():
            return False
    return True


def _timestamp(source: str, row: object, day: date) -> datetime | None:
    if not isinstance(row, dict):
        return None
    try:
        if batch_metadata(row):
            stamp = datetime.fromisoformat(row["quotes_observed_at"])
            if not valid_observation(row, stamp):
                return None
        elif source == "market_snapshot":
            stamp = datetime.fromisoformat(row["updated_at"])
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=UTC)
        elif source == "screener":
            stamp = datetime.fromtimestamp(row["ts"], UTC)
        else:
            stamp = datetime.combine(day, time.fromisoformat(row["fetched_at"]), sessions.CN)
        return stamp.astimezone(UTC)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def _file_receipt(db, day):
    # Count and outcome must be from one file generation. A cache write can
    # fail even when a zero-acceptance batch has already been published.
    try:
        return getattr(db, "olap", db).fetchone_dict(
            """SELECT count(*) OVER () AS n,accepted FROM market_feed_receipts
               WHERE trade_date=? ORDER BY rowid DESC LIMIT 1""", [day],
        )
    except (AttributeError, duckdb.Error, OSError):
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
    market, screener = rows.get(keys["market_snapshot"]), rows.get(keys["screener"])
    if (isinstance(market, dict) and isinstance(screener, dict)
            and market.get("trade_date") == screener.get("trade_date") == str(day)
            and all(type(r.get("receipt_count")) is int and r["receipt_count"] > 0 for r in (market, screener))):
        # MGET can observe the interval between two writes. Prefer the later daily receipt.
        if market["receipt_count"] == screener["receipt_count"]:
            if market.get("receipt_id") != screener.get("receipt_id"):
                return None, "redis:market_snapshot", True
        elif market["receipt_count"] < screener["receipt_count"]:
            rows.pop(keys["market_snapshot"])
        else:
            rows.pop(keys["screener"])
    observations = []
    failed_today = False
    failure_at = None
    latest_count = 0
    for source in ("market_snapshot", "screener"):
        row = rows.get(keys[source])
        if not isinstance(row, dict):
            continue
        stamp = _timestamp(source, row, day)
        observed_day = str(stamp.astimezone(sessions.CN).date()) if stamp else None
        modern = batch_metadata(row)
        if stamp and stamp > now:
            return None, f"redis:{source}", True
        if source == "market_snapshot":
            invalid = row.get("synced") is False or row.get("daily_days_fetched") == 0
            if modern:
                invalid |= (not stamp or observed_day != str(day)
                            or row.get("trade_date") != observed_day or row.get("accepted") == 0
                            or row.get("latest_requested") is False)
                if invalid:
                    return None, "redis:market_snapshot", True
            elif invalid:
                failed_today = (observed_day or row.get("trade_date", str(day))) == str(day)
                failure_at = stamp
                continue
        elif row.get("synced") is False:
            return None, "redis:screener", True
        elif modern:
            symbols = row.get("verified_symbols")
            if (not stamp or observed_day != str(day) or row.get("trade_date") != observed_day
                    or not isinstance(symbols, list) or not symbols or len(symbols) != row.get("accepted")
                    or not row.get("receipt_id") or not isinstance(row.get("ts"), (int, float))):
                return None, "redis:screener", True
        if stamp and row.get("trade_date", observed_day) == observed_day:
            observations.append((stamp, f"redis:{source}"))
            if observed_day == str(day) and row.get("receipt_id"):
                latest_count = max(latest_count, row.get("receipt_count", 0))
    today = [item for item in observations if item[0].astimezone(sessions.CN).date() == day]
    receipt = _file_receipt(db, day) if sessions.session_day(day) and _in_window(now) else None
    if receipt and (not today or (receipt["accepted"] == 0 and receipt["n"] >= latest_count)):
        return None, "duckdb_receipt", True
    if today:
        latest = max(today)
        # Keep the last known age for diagnostics even if a newer failure blocks live status.
        blocked = failed_today and (failure_at is None or latest[0] <= failure_at)
        return *latest, blocked
    if failed_today:
        return None, "redis:market_snapshot", True

    # Auxiliary activity cannot override stale or explicitly failed full-market data.
    pool = rows.get(keys["live_limit_pool"])
    if isinstance(pool, dict) and pool.get("trade_date", day.isoformat()) == day.isoformat():
        if stamp := _timestamp("live_limit_pool", pool, day):
            if stamp <= now:
                return stamp, "redis:live_limit_pool", False
            return None, "redis:live_limit_pool", True
    try:
        path = getattr(db, "olap", db).db_path
        modified = datetime.fromtimestamp(path.stat().st_mtime, sessions.CN)
        if modified <= now and modified.date() == day and sessions.session_day(day) and _in_window(modified):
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
        age = int((now.astimezone(UTC) - last).total_seconds())
    fresh = not failed_today and (age <= MAX_SYNC_AGE_SECONDS if age is not None else now.time() < time(9, 27))
    return IntradayFreshnessStatus(
        status="closed" if not active else "live" if fresh else "stale",
        is_trading_session=active,
        last_snapshot_at=last.isoformat() if last else None,
        stale_seconds=age,
        source=source,
    )
