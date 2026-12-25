"""Read public OLTP evidence once, and bind both cache keys to exactly those rows."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from app.domains.review.panoramic.lhb_loader import Row, aliases
from app.domains.review.seat_registry import review_day_cutoff
from app.domains.strategy.activation import effective_versions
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
           FROM strategy_versions WHERE status IN ('ACTIVE', 'ARCHIVED', 'RETIRED')
           ORDER BY strategy_id, version_id""",
    )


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
    versions = effective_versions(history, review_day_cutoff(day))
    evidence = [aliases_available, rows, versions_available, history]
    serialized = json.dumps(evidence, sort_keys=True, default=str, separators=(",", ":"))
    fingerprint = hashlib.blake2s(serialized.encode(), digest_size=16).hexdigest()
    return ReviewMetadata(rows, versions, fingerprint, aliases_available, versions_available)
