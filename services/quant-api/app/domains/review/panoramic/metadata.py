"""Read public OLTP evidence once, and bind both cache keys to exactly those rows."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from app.domains.review.panoramic.lhb_loader import Row, aliases
from app.domains.review.seat_registry import review_day_cutoff
from app.storage.duckdb_client import DuckDBClient


@dataclass(frozen=True)
class ReviewMetadata:
    alias_rows: list[Row]
    versions: dict[str, str]
    fingerprint: str


def _version_history(db: DuckDBClient, day: str) -> list[Row]:
    cutoff = review_day_cutoff(day)
    try:
        # Promotion archives the former version. Reconstruct the latest activation
        # before the cutoff instead of projecting the current ACTIVE row backwards.
        return db.fetchall_dicts(
            """SELECT strategy_id, version_id, version_tag, parent_version_id, status, created_at, promoted_at
               FROM strategy_versions
               WHERE status IN ('ACTIVE', 'ARCHIVED') AND created_at < ?
                 AND (promoted_at IS NULL OR promoted_at < ?)
               ORDER BY strategy_id, COALESCE(promoted_at, created_at) DESC,
                        CASE status WHEN 'ACTIVE' THEN 0 ELSE 1 END, version_id""",
            [cutoff, cutoff],
        )
    except Exception:
        # No confirmed version means no strategy membership, even for a warm review.
        return []


def review_metadata(db: DuckDBClient, day: str) -> ReviewMetadata:
    # Include disabled rows so historical tags cannot reactivate a retired alias.
    rows = aliases(db, as_of=day, active_only=False)
    history = _version_history(db, day)
    versions = {}
    for row in history:
        vid = row["version_id"]
        if not row.get("promoted_at") and (
            row.get("parent_version_id") or "@shadow-" in vid.lower() or str(row.get("version_tag")).lower().startswith("shadow")
        ):
            continue
        versions.setdefault(row["strategy_id"], vid)
    serialized = json.dumps([rows, history], sort_keys=True, default=str, separators=(",", ":"))
    return ReviewMetadata(rows, versions, hashlib.blake2s(serialized.encode(), digest_size=16).hexdigest())
