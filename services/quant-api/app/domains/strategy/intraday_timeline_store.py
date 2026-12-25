"""Worker-owned DuckDB archive and expiring daily Redis mirror."""

from __future__ import annotations

import json
import logging
from itertools import chain
from typing import Any

from duckdb import CatalogException

from app.config import Settings
from app.engines.strategy_arena import LIVE_STRATEGY_IDS
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

Row = dict[str, Any]
_KEY = "pgc:strategy:intraday_timeline:v1:"
_TTL = 129600
_COLUMNS = """
    trade_date strategy_id symbol name industry strategy_track first_seen_at first_price
    first_pct_chg first_score first_grade first_signal_tag first_reason last_seen_at
    last_active_at exited_at hit_count streak_count reentry_count status latest_price
    latest_pct_chg peak_price_after peak_at trough_price_after trough_at max_score
    close_price close_pct_chg t1_close_price t1_after_trigger_pct events_json updated_at
""".split()
_CACHE_FIELDS = set(_COLUMNS).difference({"events_json"}) | {"events"}
_logger = logging.getLogger(__name__)


def decode_row(raw: Row) -> Row:
    row = {k: safe_float(v) if isinstance(v, float) else v for k, v in raw.items()}
    row["trade_date"] = str(row["trade_date"])
    row["updated_at"] = str(row.get("updated_at") or "")
    if "events_json" in row:
        try:
            events = json.loads(row.pop("events_json") or "[]")
        except (ValueError, TypeError):
            events = []
        row["events"] = events if isinstance(events, list) else []
    return row


def load_timeline_rows_redis(settings: Settings, trade_date: str) -> list[Row]:
    try:
        data = get_redis_runtime(settings).get_json(_KEY + trade_date)
        if isinstance(data, list) and all(
            isinstance(r, dict) and _CACHE_FIELDS.issubset(r) and r["trade_date"] == trade_date
            and r["symbol"] and r["strategy_id"] and r["first_seen_at"]
            and isinstance(r["events"], list) and r["status"] in {"ACTIVE", "LIMIT_UP", "FADED"}
            for r in data
        ):
            return [decode_row(r) for r in data]
    except Exception:
        _logger.warning("Intraday timeline cache unavailable for %s", trade_date)
    return []


def save_timeline_rows_redis(settings: Settings, trade_date: str, rows: list[Row]) -> None:
    try:
        get_redis_runtime(settings).set_json(_KEY + trade_date, rows, ttl_seconds=_TTL)
    except Exception:
        _logger.warning("Could not refresh intraday timeline cache for %s", trade_date)


def load_timeline_rows_db(db: DuckDBClient, trade_date: str) -> list[Row]:
    try:
        rows = db.fetchall_dicts(
            "SELECT * FROM strategy_intraday_signals WHERE trade_date = ? ORDER BY strategy_id, symbol",
            [trade_date],
        )
    except CatalogException:
        # A published read-only snapshot may predate the timeline.
        if not db.read_only:
            raise
        return []
    return [decode_row(r) for r in rows]


def upsert_timeline_rows_db(db: DuckDBClient, rows: list[Row]) -> int:
    if not rows or db.read_only:
        return 0
    values = []
    for row in rows:
        events = row.get("events") or []
        encoded = json.dumps(events[:1] + events[-7:] if len(events) > 8 else events,
                             ensure_ascii=False, allow_nan=False)
        values.append([encoded if col == "events_json" else row[col] for col in _COLUMNS])
    # One vectorized statement per batch keeps the single writer lock short. The
    # dual-store facade's transaction is PostgreSQL-only, so use the OLAP handle.
    olap = getattr(db, "olap", db)
    select = ", ".join("unnest(?)" for _ in _COLUMNS)
    with olap.oltp_transaction() as tx:
        for start in range(0, len(values), 2000):
            batch = values[start:start + 2000]
            tx.execute(
                f"INSERT OR REPLACE INTO strategy_intraday_signals ({', '.join(_COLUMNS)}) SELECT {select}",
                [list(column) for column in zip(*batch, strict=True)],
            )
    return len(rows)


def merge_timeline_rows(trade_date: str, cached: list[Row], persisted: list[Row]) -> list[Row]:
    """Keep the latest observation per hit, preferring the archive on same-minute ties."""
    latest: dict[tuple[str, str], Row] = {}
    for row in chain(cached, persisted):
        if row.get("trade_date") != trade_date:
            continue
        key = row["strategy_id"], row["symbol"]
        old = latest.get(key)
        if old is None or (row.get("last_seen_at") or "") >= (old.get("last_seen_at") or ""):
            latest[key] = row
    return list(latest.values())


def live_timeline_rows(rows: list[Row]) -> list[Row]:
    """Filter current observations only. Historical readers use the raw daily archive."""
    return [row for row in rows if row["strategy_id"] in LIVE_STRATEGY_IDS]


def load_timeline_state(
    db: DuckDBClient, settings: Settings, trade_date: str, *, persisted_rows: list[Row] | None = None,
) -> list[Row]:
    cached = live_timeline_rows(load_timeline_rows_redis(settings, trade_date))
    if persisted_rows is not None:
        return merge_timeline_rows(trade_date, cached, live_timeline_rows(persisted_rows))
    return cached or live_timeline_rows(load_timeline_rows_db(db, trade_date))
