"""Read public OLTP evidence once, and bind both cache keys to exactly those rows."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from app.domains.review.panoramic.lhb_loader import Row, aliases
from app.domains.review.seat_registry import review_day_cutoff
from app.domains.strategy.activation import summary_object, utc_timestamp
from app.storage.duckdb_client import DuckDBClient


@dataclass(frozen=True)
class ReviewMetadata:
    alias_rows: list[Row]
    versions: dict[str, str]
    fingerprint: str
    aliases_available: bool
    versions_available: bool

    @property
    def cacheable(self) -> bool:
        return self.aliases_available and self.versions_available


def _version_history(db: DuckDBClient) -> list[Row]:
    # A rollback overwrites promoted_at. Both later rows and the recorded
    # intervals are needed to distinguish a rollback from a first promotion.
    return db.fetchall_dicts(
        """SELECT strategy_id, version_id, version_tag, parent_version_id,
                  status, created_at, promoted_at, summary_json
           FROM strategy_versions WHERE status IN ('ACTIVE', 'ARCHIVED')
           ORDER BY strategy_id, version_id""",
    )


def _version_at_cutoff(rows: list[Row], cutoff: datetime) -> str | None:
    explicit: list[tuple[datetime, bool, str]] = []
    legacy: list[tuple[datetime, bool, str]] = []
    unexplained_prior_future: set[str] = set()
    future_archived: set[str] = set()
    for row in rows:
        vid = row["version_id"]
        active = row["status"] == "ACTIVE"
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

        windows = summary_object(row["summary_json"]).get("activation_windows") or []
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
    if not legacy or any(future_archived - {vid} for vid in unexplained_prior_future):
        return None
    return max(legacy)[2]


def _effective_versions(history: list[Row], cutoff: datetime) -> dict[str, str]:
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


def review_metadata(db: DuckDBClient, day: str) -> ReviewMetadata:
    # Include disabled rows so historical tags cannot reactivate a retired alias.
    try:
        rows = aliases(db, as_of=day, active_only=False)
        aliases_available = True
    except Exception:
        rows, aliases_available = [], False
    try:
        history = _version_history(db)
        versions_available = True
    except Exception:
        history, versions_available = [], False
    versions = _effective_versions(history, review_day_cutoff(day))
    evidence = [aliases_available, rows, versions_available, history]
    serialized = json.dumps(evidence, sort_keys=True, default=str, separators=(",", ":"))
    fingerprint = hashlib.blake2s(serialized.encode(), digest_size=16).hexdigest()
    return ReviewMetadata(rows, versions, fingerprint, aliases_available, versions_available)
