"""Effective intervals belong to version history, independent of verification metrics."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from app.engines.strategy_arena import LIVE_STRATEGY_IDS
from app.infra.oltp_store import PostgresOLTPStore
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
POST_CLOSE = "post_close_verification"


def without_post_close(value: Any) -> Any:
    """Keep internal evidence out of public metrics and derived versions, including legacy proposals."""
    if isinstance(value, dict):
        return {k: without_post_close(v) for k, v in value.items() if k != POST_CLOSE}
    if isinstance(value, list):
        return [without_post_close(item) for item in value]
    return value


def summary_object(raw: Any) -> Row:
    # PostgreSQL returns a decoded object, DuckDB a JSON string.
    if isinstance(raw, str) and not raw.strip():
        return {}
    value = json.loads(raw) if isinstance(raw, str) else raw
    return dict(value) if isinstance(value, dict) else {}


def clean_params_json(row: Row) -> str:
    """Remove legacy evidence when a locked version changes status."""
    raw = row["params_json"]
    value = json.loads(raw) if isinstance(raw, str) else raw
    clean = without_post_close(value)
    return raw if isinstance(raw, str) and clean == value else json.dumps(clean, ensure_ascii=False)


def utc_timestamp(value: Any) -> datetime:
    stamp = datetime.fromisoformat(str(value))
    return stamp.astimezone(UTC).replace(tzinfo=None) if stamp.tzinfo else stamp


def _iso(value: Any) -> str:
    return utc_timestamp(value).isoformat() + "Z"


def _window(start: Any, end: Any = None) -> dict[str, str | None]:
    return {"from": _iso(start), "to": _iso(end) if end else None}


def initial_summary(metrics: Row, now: datetime, end: datetime | None = None) -> str:
    return json.dumps({**without_post_close(metrics), "activation_windows": [_window(now, end)]}, ensure_ascii=False)


def archive_active(db: DuckDBClient, now: datetime, *, strategy_id: str = "", version_id: str = "") -> Row | None:
    """Claim the current row and close its open interval inside the switching transaction."""
    field, key = ("version_id", version_id) if version_id else ("strategy_id", strategy_id)
    current = db.execute_returning_one(
        f"""UPDATE strategy_versions SET status='ARCHIVED' WHERE {field}=? AND status='ACTIVE'
            RETURNING version_id, strategy_id, params_json, created_at, promoted_at, summary_json""", [key],
    )
    if not current:
        return None
    summary = without_post_close(summary_object(current["summary_json"]))
    windows = summary.get("activation_windows") or [_window(current["promoted_at"] or current["created_at"])]
    for window in windows:
        if window["to"] is None:
            window["to"] = _iso(now)
    summary["activation_windows"] = windows
    db.execute("UPDATE strategy_versions SET summary_json=?, params_json=? WHERE version_id=?",
               [json.dumps(summary, ensure_ascii=False), clean_params_json(current), current["version_id"]])
    return current


def locked_version(tx: DuckDBClient, version_id: str) -> Row | None:
    """Serialize summary changes with activation. DuckDB already holds the transaction lock."""
    lock = " FOR UPDATE" if isinstance(getattr(tx, "oltp", tx), PostgresOLTPStore) else ""
    return tx.fetchone_dict("SELECT * FROM strategy_versions WHERE version_id=?" + lock, [version_id])


def activated_summary(target: Row, current: Row, now: datetime, *, siblings: list[Row]) -> str:
    summary = without_post_close(summary_object(target["summary_json"]))
    windows = summary.get("activation_windows") or []
    if target["status"] == "ARCHIVED" and not windows:
        # A rollback may skip several releases. The first known successor
        # closed the old interval, even if it has since been promoted again.
        start = utc_timestamp(target["promoted_at"] or target["created_at"])
        starts = [utc_timestamp(now)]
        if current["promoted_at"]:
            starts.append(utc_timestamp(current["promoted_at"]))
        for sibling in siblings:
            if sibling["promoted_at"]:
                starts.append(utc_timestamp(sibling["promoted_at"]))
            prior = summary_object(sibling["summary_json"]).get("activation_windows") or []
            starts.extend(utc_timestamp(window["from"]) for window in prior)
        end = min((stamp for stamp in starts if stamp > start), default=None)
        if end is not None:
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
        summary = without_post_close(summary_object(row["summary_json"]))
        # Replacement metrics invalidate the old batch until the entire run succeeds.
        keys = ("activation_windows", "retired_at", "retired_from")
        updated = {k: v for k, v in without_post_close(metrics).items() if k not in keys}
        updated.update({k: summary[k] for k in keys if k in summary})
        tx.execute("UPDATE strategy_versions SET summary_json=? WHERE version_id=?",
                   [json.dumps(updated, ensure_ascii=False), version_id])


def _version_at_cutoff(rows: list[Row], cutoff: datetime) -> str | None:
    explicit: list[tuple[datetime, bool, str]] = []
    legacy: list[tuple[datetime, bool, str]] = []
    unexplained_prior_future: set[str] = set()
    future_archived: set[str] = set()
    retired = False
    for row in rows:
        vid = row["version_id"]
        active = row["status"] == "ACTIVE"
        summary = summary_object(row["summary_json"])
        if summary.get("retired_from") == "SHADOW":
            continue
        if row["status"] == "RETIRED":
            # A retired strategy has no successor. A legacy sibling without
            # a recorded end must not become the fallback after retirement.
            if summary.get("retired_at") and utc_timestamp(summary["retired_at"]) < cutoff:
                retired = True
                continue
            if not summary.get("retired_at") and not summary.get("activation_windows"):
                continue
        promoted = utc_timestamp(row["promoted_at"]) if row.get("promoted_at") else None
        if row["status"] == "ARCHIVED" and promoted and promoted >= cutoff:
            future_archived.add(vid)
        if not row.get("created_at"):
            continue
        created = utc_timestamp(row["created_at"])
        if created >= cutoff:
            continue
        if not promoted and (
            row.get("parent_version_id") or "@shadow-" in vid.lower() or str(row["version_tag"]).lower().startswith("shadow")
        ):
            continue

        windows = summary.get("activation_windows") or []
        has_prior_window = False
        if windows:
            for window in windows:
                start = utc_timestamp(window["from"])
                end = utc_timestamp(window["to"]) if window["to"] is not None else None
                if start >= cutoff:
                    continue
                has_prior_window = True
                if end is None or end >= cutoff:
                    explicit.append((start, active, vid))
        elif not promoted or promoted < cutoff:
            legacy.append((promoted or created, active, vid))
        if promoted and promoted >= cutoff and not has_prior_window:
            unexplained_prior_future.add(vid)

    if explicit:
        return max(explicit)[2]
    # Archiving a restored version again does not recover its missing history.
    # A single archived version must not count as its own second promotion.
    if retired or not legacy or any(future_archived - {vid} for vid in unexplained_prior_future):
        return None
    return max(legacy)[2]


def effective_versions(history: list[Row], cutoff: datetime) -> dict[str, str]:
    grouped = defaultdict(list)
    for row in history:
        grouped[row["strategy_id"]].append(row)
    versions = {}
    for sid, rows in grouped.items():
        try:
            if version := _version_at_cutoff(rows, cutoff):
                versions[sid] = version
        except (KeyError, TypeError, ValueError, OverflowError):
            # A malformed interval cannot prove membership or invalidate other strategies.
            continue
    return versions


def _shadow_at(v: Row, cutoff: datetime, retired: dict[str, Any]) -> bool:
    vid = v["version_id"]
    tag = str(v.get("version_tag") or "").lower()
    summary = v.get("summary") or {}
    retired_shadow = v["status"] == "RETIRED" and summary.get("retired_from") == "SHADOW"
    if not (retired_shadow or v["status"] == "SHADOW" or "@shadow-" in vid.lower() or tag.startswith("shadow") or tag.endswith("-影")):
        return False
    try:
        if not v.get("created_at") or utc_timestamp(v["created_at"]) >= cutoff:
            return False
        # A shadow's retirement interval records monitoring, never promotion.
        ends = [] if retired_shadow else [utc_timestamp(w["from"]) for w in summary.get("activation_windows") or ()]
        ends.extend(utc_timestamp(t) for t in (
            v.get("promoted_at"), summary.get("retired_at"), v.get("retired_at"), retired.get(vid)
        ) if t)
        return min(ends) >= cutoff if ends else v["status"] == "SHADOW"
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def at_close(versions: list[Row], day: str | None, db: DuckDBClient | None = None) -> list[Row]:
    """Resolve the Shanghai day's active versions, including any prior rollback windows."""
    if not day:
        return [v for v in versions if v["status"] in ("ACTIVE", "SHADOW") and v["strategy_id"] in LIVE_STRATEGY_IDS]
    from app.domains.review.seat_registry import review_day_cutoff

    cutoff = review_day_cutoff(day)
    history = [dict(v, summary_json=v.get("summary") or v.get("summary_json") or {}) for v in versions
               if v["status"] in ("ACTIVE", "ARCHIVED", "RETIRED")]
    active = effective_versions(history, cutoff)
    retired = {}
    if db and any(v["status"] == "ARCHIVED" and not v.get("promoted_at") for v in versions):
        # Before retirement was frozen in summary_json the proposal carried its timestamp.
        retired = dict(db.fetchall_tuples(
            """SELECT shadow_version_id, min(resolved_at) FROM strategy_evolution_proposals
               WHERE status='DISMISSED' AND shadow_version_id IS NOT NULL GROUP BY shadow_version_id"""
        ))
    result = []
    for v in versions:
        if v["version_id"] == active.get(v["strategy_id"]):
            result.append(dict(v, status="ACTIVE"))
        elif _shadow_at(v, cutoff, retired):
            result.append(dict(v, status="SHADOW"))
    return result
