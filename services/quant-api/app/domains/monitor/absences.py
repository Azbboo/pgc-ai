"""Reopen an ended, per-owner absence without reactivating it or looking up today's rules."""

from __future__ import annotations

import json

from fastapi import HTTPException

from app.domains.monitor.history import events
from app.domains.monitor.preferences import Market, Row, from_stamp, stamp, utcnow
from app.storage.duckdb_client import DuckDBClient

# Page through changes, not days. Reads stay bounded even for frequent preference edits.
CHANGES = 40


def _windows(
    db: DuckDBClient, owner: str, market: Market, before: int, limit: int
) -> tuple[list, int | None]:
    revisions = db.fetchall_dicts(
        """SELECT revision, payload FROM user_alert_preferences WHERE user_id = ? AND market = ?
           AND revision < ? ORDER BY revision DESC LIMIT ?""",
        [owner, market, before, limit + 1],
    )
    windows = []
    # Keep only the revision that marked the return. The next (older) row is read
    # even at the page edge so copied settings cannot create an extra receipt.
    previous = None
    for i in range(len(revisions) - 1, -1, -1):
        row = revisions[i]
        policy = json.loads(row["payload"])
        start = from_stamp(policy.get("away_from"))
        end = from_stamp(policy.get("away_until"))
        if i < limit and start and end and end >= start and (start, end) != previous:
            windows.append((int(row["revision"]), start, end, policy))
        previous = start, end
    return list(reversed(windows)), revisions[limit - 1]["revision"] if len(revisions) > limit else None


def recent(db: DuckDBClient, owner: str, market: Market, before: int | None) -> Row:
    windows, cursor = _windows(db, owner, market, before or 2**63 - 1, CHANGES)
    return {
        "items": [
            {
                "revision": revision,
                "start": stamp(start),
                "end": stamp(end),
                "size": len(saved["away_rules"]) if "away_rules" in saved else None,
            }
            for revision, start, end, saved in windows
        ],
        "before": cursor,
    }


def detail(db: DuckDBClient, owner: str, market: Market, revision: int, cursor: str | None) -> Row:
    windows, _ = _windows(db, owner, market, revision + 1, 1)
    if not windows or windows[0][0] != revision:
        raise HTTPException(404, "未找到这次离席回顾")
    _, start, end, saved = windows[0]
    return {
        "revision": revision,
        "start": stamp(start),
        "end": stamp(end),
        "coverage": saved.get("away_coverage"),
        **events(db, owner, market, "away", cursor, utcnow(), start, end),
    }
