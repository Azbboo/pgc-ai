"""Effective intervals belong to version history, independent of verification metrics."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from app.infra.oltp_store import PostgresOLTPStore
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def summary_object(raw: Any) -> Row:
    # PostgreSQL returns a decoded object, DuckDB a JSON string.
    value = json.loads(raw) if isinstance(raw, str) else raw
    return dict(value) if isinstance(value, dict) else {}


def utc_timestamp(value: Any) -> datetime:
    stamp = datetime.fromisoformat(str(value))
    return stamp.astimezone(UTC).replace(tzinfo=None) if stamp.tzinfo else stamp


def _iso(value: Any) -> str:
    return utc_timestamp(value).isoformat() + "Z"


def _window(start: Any, end: Any = None) -> dict[str, str | None]:
    return {"from": _iso(start), "to": _iso(end) if end else None}


def initial_summary(metrics: Row, now: datetime, end: datetime | None = None) -> str:
    return json.dumps({**metrics, "activation_windows": [_window(now, end)]}, ensure_ascii=False)


def archive_active(db: DuckDBClient, now: datetime, *, strategy_id: str = "", version_id: str = "") -> Row | None:
    """Claim the current row and close its open interval inside the switching transaction."""
    field, key = ("version_id", version_id) if version_id else ("strategy_id", strategy_id)
    current = db.execute_returning_one(
        f"""UPDATE strategy_versions SET status='ARCHIVED' WHERE {field}=? AND status='ACTIVE'
            RETURNING version_id, created_at, promoted_at, summary_json""", [key],
    )
    if not current:
        return None
    summary = summary_object(current["summary_json"])
    windows = summary.get("activation_windows") or [_window(current["promoted_at"] or current["created_at"])]
    for window in windows:
        if window["to"] is None:
            window["to"] = _iso(now)
    summary["activation_windows"] = windows
    db.execute("UPDATE strategy_versions SET summary_json=? WHERE version_id=?",
               [json.dumps(summary, ensure_ascii=False), current["version_id"]])
    return current


def locked_version(tx: DuckDBClient, version_id: str) -> Row | None:
    """Serialize summary changes with activation. DuckDB already holds the transaction lock."""
    lock = " FOR UPDATE" if isinstance(getattr(tx, "oltp", tx), PostgresOLTPStore) else ""
    return tx.fetchone_dict("SELECT * FROM strategy_versions WHERE version_id=?" + lock, [version_id])


def activated_summary(target: Row, current: Row, now: datetime) -> str:
    summary = summary_object(target["summary_json"])
    windows = summary.get("activation_windows") or []
    if target["status"] == "ARCHIVED" and not windows:
        # Older versions have a single activation timestamp. Preserve it before
        # promoted_at is overwritten for the new review revision.
        start = target["promoted_at"] or target["created_at"]
        end = current["promoted_at"] or now
        if utc_timestamp(start) < utc_timestamp(end):
            windows.append(_window(start, end))
    windows.append(_window(now))
    summary["activation_windows"] = windows
    return json.dumps(summary, ensure_ascii=False)


def store_metrics(db: DuckDBClient, version_id: str, metrics: Row) -> None:
    # A rescan may have started before a promotion. Merge with the locked row,
    # never with the stale summary passed to the worker at the start of its run.
    with db.oltp_transaction() as tx:
        row = locked_version(tx, version_id)
        if not row:
            return
        summary = summary_object(row["summary_json"])
        updated = {k: v for k, v in metrics.items() if k != "activation_windows"}
        if "activation_windows" in summary:
            updated["activation_windows"] = summary["activation_windows"]
        tx.execute("UPDATE strategy_versions SET summary_json=? WHERE version_id=?",
                   [json.dumps(updated, ensure_ascii=False), version_id])
