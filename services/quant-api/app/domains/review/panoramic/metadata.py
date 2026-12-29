"""Read public OLTP evidence once, and bind both cache keys to exactly those rows."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from app.domains.review.panoramic.lhb_loader import Row, alias_window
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
    prior_aliases: dict[str, list[Row]] = field(default_factory=dict)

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


def review_metadata(db: DuckDBClient, day: str, until=None) -> ReviewMetadata:
    # Include the two earlier sessions used by the accumulation scanner. A
    # later rename must neither change those identities nor poison the cache.
    prior_days = []
    try:
        prior_days = [str(r["trade_date"])[:10] for r in db.fetchall_dicts(
            """SELECT DISTINCT trade_date FROM intel_lhb_seats
               WHERE trade_date < ? ORDER BY trade_date DESC LIMIT 2""", [day],
        )]
        prior = alias_window(db, [day, *prior_days],until) if until else alias_window(db,[day,*prior_days])
        rows = prior.pop(day)
        aliases_available = True
    except Exception:
        rows, prior, aliases_available = [], {td: [] for td in prior_days}, False
    try:
        history = _version_history(db)
        versions_available = True
    except Exception:
        history, versions_available = [], False
    versions = effective_versions(history, until or review_day_cutoff(day))
    evidence = [aliases_available, rows, prior, versions_available, history]
    serialized = json.dumps(evidence, sort_keys=True, default=str, separators=(",", ":"))
    fingerprint = hashlib.blake2s(serialized.encode(), digest_size=16).hexdigest()
    return ReviewMetadata(rows, versions, fingerprint, aliases_available, versions_available, prior)
