"""Immutable public evidence. Version selection precedes topic and score filters."""

from __future__ import annotations

import hashlib
import json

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


def new_versions(db, records: list[RawIntelRecord]) -> list[RawIntelRecord]:
    keys = sorted({r.content_hash[:64] for r in records if r.category != "CLIP"})
    if not keys:
        return []
    bind = ",".join("?" for _ in keys)
    latest = {}
    for row in db.fetchall_dicts(
        f"""SELECT item_id,content_hash,title,summary,symbols_json,source_tier,source_name,category
            FROM (
                SELECT *,row_number() OVER (
                    PARTITION BY content_hash ORDER BY created_at DESC,item_id DESC) AS version_rank
                FROM intel_raw_items WHERE content_hash IN ({bind})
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
        latest[row["content_hash"]] = (row["item_id"], signature, row["source_tier"])

    fresh = []
    for r in records:
        if r.category == "CLIP":
            continue
        key = r.content_hash[:64]
        signature = _fingerprint(r.title, r.summary, r.symbols, r.source_tier, r.source_name, r.category)
        if key in latest:
            previous_id, previous_signature, previous_tier = latest[key]
            if previous_signature == signature:
                r.item_id = previous_id
                continue
            if r.source_tier == "INTERNAL" and previous_tier != "INTERNAL":
                # Do not recirculate a bridge copy as a later correction to public evidence.
                continue
            # Include the predecessor to preserve a later correction reverting to an earlier body.
            digest = hashlib.sha256(f"{key}|{previous_id}|{signature}".encode()).hexdigest()
            r.item_id = make_item_id(digest)
        latest[key] = (r.item_id, signature, r.source_tier)
        fresh.append(r)
    return fresh
