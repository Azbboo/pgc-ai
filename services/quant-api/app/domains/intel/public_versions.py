"""Immutable public evidence. Version selection precedes topic and score filters."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime

from app.connectors.research_sources.base import RawIntelRecord, make_item_id

# The same release clock must belong to the exact body version being displayed.
VISIBLE_PUBLIC_SQL = """
    SELECT * FROM (
        SELECT i.*, t.released_at, t.first_seen,
               row_number() OVER (PARTITION BY i.content_hash
                   ORDER BY t.first_seen DESC, i.created_at DESC, i.item_id DESC) AS version_rank
        FROM intel_raw_items i JOIN intel_release_times t
          ON i.item_id=t.item_id AND i.content_hash=t.content_hash
        WHERE i.market='CN_A' AND i.source_tier='PUBLIC_FEED' AND i.category<>'CLIP'
          AND i.trade_date<=? AND t.released_at>? AND t.released_at<=t.first_seen
          AND t.first_seen<=? AND i.created_at<=?
    ) versions WHERE version_rank=1
"""


def _fingerprint(title, summary, symbols, tier, source, category):
    body = [title[:250], summary[:1450], sorted(set(symbols)), tier, source[:32], category[:24]]
    return hashlib.sha256(json.dumps(body, ensure_ascii=False).encode()).hexdigest()


@dataclass
class VersionBatch:
    fresh: list[RawIntelRecord] = field(default_factory=list)
    releases: list[tuple[str, str, datetime, datetime]] = field(default_factory=list)


# Read clocks and bodies from the same version, including when an API reader saw it first.
_STORED_VERSION = """
    SELECT i.item_id,i.content_hash,i.title,i.summary,i.symbols_json,i.themes_json,
           i.source_tier,i.source_name,i.category,i.created_at,i.trade_date,i.materiality_passed,
           t.released_at,t.first_seen
    FROM intel_raw_items i LEFT JOIN intel_release_times t
      ON i.item_id=t.item_id AND i.content_hash=t.content_hash
"""


def bridge_versions(db, records: list[RawIntelRecord]):
    """Read committed versions, including the winner of a concurrent insert or clock repair."""
    items = {
        r.item_id: r
        for r in records
        if r.source_tier in ("PUBLIC_FEED", "WEB_SEARCH") and r.category != "CLIP"
    }
    if not items:
        return
    bind = ",".join("?" for _ in items)
    for row in db.fetchall_dicts(
        _STORED_VERSION + f" WHERE i.item_id IN ({bind}) AND i.materiality_passed", list(items)
    ):
        rec = items[row["item_id"]]
        if row["content_hash"] != rec.content_hash[:64] or row["source_tier"] != rec.source_tier:
            continue
        if row["source_tier"] == "WEB_SEARCH":
            # Search results have no public release ledger.
            row["released_at"] = rec.release_utc
            row["first_seen"] = row["created_at"]
        yield row


def new_versions(db, records: list[RawIntelRecord]) -> VersionBatch:
    batch = VersionBatch()
    keys = sorted({r.content_hash[:64] for r in records if r.category != "CLIP"})
    if not keys:
        return batch
    bind = ",".join("?" for _ in keys)
    latest = {}
    for row in db.fetchall_dicts(
        f"""SELECT * FROM (
                SELECT stored.*,row_number() OVER (
                    PARTITION BY content_hash ORDER BY created_at DESC,item_id DESC) AS version_rank
                FROM ({_STORED_VERSION} WHERE i.content_hash IN ({bind})) stored
            ) versions WHERE version_rank=1""",
        keys,
    ):
        try:
            symbols = json.loads(row["symbols_json"])
        except (TypeError, ValueError):
            symbols = []
        signature = _fingerprint(
            row["title"],
            row["summary"] or "",
            [v for v in symbols if isinstance(v, str)] if isinstance(symbols, list) else [],
            row["source_tier"],
            row["source_name"],
            row["category"],
        )
        latest[row["content_hash"]] = (
            row["item_id"],
            signature,
            row["source_tier"],
            row["released_at"] is not None,
        )

    for r in records:
        if r.category == "CLIP":
            continue
        key = r.content_hash[:64]
        signature = _fingerprint(r.title, r.summary, r.symbols, r.source_tier, r.source_name, r.category)
        previous = latest.get(key)
        has_clock = False
        if previous and previous[1] == signature:
            r.item_id, _, _, has_clock = previous
        else:
            if previous:
                previous_id, _, previous_tier, _ = previous
                if r.source_tier == "INTERNAL" and previous_tier != "INTERNAL":
                    # A local bridge copy cannot correct a public story.
                    continue
                # A correction reverting to an earlier body still has its own first sighting.
                digest = hashlib.sha256(f"{key}|{previous_id}|{signature}".encode()).hexdigest()
                r.item_id = make_item_id(digest)
            batch.fresh.append(r)
        if (
            not has_clock
            and r.source_tier == "PUBLIC_FEED"
            and r.release_utc is not None
            and r.observed_utc is not None
            and r.release_utc <= r.observed_utc
        ):
            # An undated body may predate the first observation of its trusted clock.
            batch.releases.append((r.item_id, key, r.release_utc, r.observed_utc))
            has_clock = True
        latest[key] = (r.item_id, signature, r.source_tier, has_clock)
    return batch
