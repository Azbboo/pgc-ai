"""Observed, dated overlap in current inventory. Dated membership and public mentions are not predictions."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import Any

from fastapi import HTTPException

from app.domains.market import sessions
from app.domains.monitor.overnight import _source, _strings
from app.domains.review import personal_trades as journal
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol

Row = dict[str, Any]


def overlap(
    db: DuckDBClient, owner: str, account: journal.Account, revision: int, book_id: str | None = None
) -> Row:
    state = journal.load_journal(db, owner, account, book_id=book_id)
    if state["revision"] != revision:
        raise HTTPException(409, "请先刷新账本")
    positions = {row["symbol"]: row for row in state["positions"]}
    held = set(positions)
    total = sum(row["cost"] for row in positions.values())
    snapshot = state["as_of"]

    def shares(members: set[str]) -> Row:
        cost = sum(positions[s]["cost"] for s in members)
        return {
            "symbols": sorted(members),
            "cost_pct": round(cost / total * 100, 2) if total > 0 and isfinite(cost) else None,
        }

    date = None
    concepts: dict[str, set[str]] = {}
    covered: set[str] = set()
    if snapshot and held:
        dates = db.fetchall_dicts(
            """SELECT DISTINCT trade_date FROM sector_member_map WHERE level='CONCEPT' AND trade_date<=?
               ORDER BY trade_date DESC LIMIT 24""",
            [snapshot],
        )
        date = next((r["trade_date"] for r in dates if sessions.session_day(r["trade_date"])), None)
        if date:
            placeholders = ",".join("?" for _ in held)
            for item in db.fetchall_dicts(
                f"""SELECT symbol, sector_name FROM sector_member_map
                    WHERE trade_date=? AND level='CONCEPT' AND symbol IN ({placeholders})""",
                [date, *sorted(held)],
            ):
                name = str(item["sector_name"] or "").strip()
                if name:
                    concepts.setdefault(name, set()).add(item["symbol"])
                    covered.add(item["symbol"])
    overlaps = [{"name": n, **shares(m)} for n, m in concepts.items() if len(m) > 1]
    overlaps.sort(key=lambda c: (-(c["cost_pct"] or 0), c["name"]))
    now = datetime.now(UTC)
    earliest = now - timedelta(days=7)
    news: list[Row] = []
    seen: set[str] = set()
    if held:
        raw = db.fetchall_dicts(
            """SELECT i.title,t.released_at,t.first_seen,i.source_name,i.url,i.content_hash,i.symbols_json
               FROM intel_raw_items i JOIN intel_release_times t
                 ON i.item_id=t.item_id AND i.content_hash=t.content_hash
               WHERE i.market='CN_A' AND i.source_tier IN ('PUBLIC_FEED','WEB_SEARCH')
                 AND i.category <> 'CLIP' AND i.materiality_passed=TRUE
                 AND t.released_at>=? AND t.first_seen<=? AND t.released_at<=t.first_seen
                 AND i.trade_date<=? AND trim(i.source_name)<>'' AND trim(i.title)<>'' AND i.symbols_json <> '[]'
               ORDER BY t.released_at DESC, i.item_id DESC LIMIT 1200""",
            [
                earliest.replace(tzinfo=None),
                now.replace(tzinfo=None),
                now.astimezone(journal.SHANGHAI).date(),
            ],
        )
        for item in raw:
            codes = {normalize_symbol(v) for v in _strings(item["symbols_json"])} & held
            if not codes or item["content_hash"] in seen:
                continue
            seen.add(item["content_hash"])
            news.append(
                {
                    "title": item["title"],
                    "source": item["source_name"],
                    "url": _source(item["url"]),
                    "at": item["released_at"].replace(tzinfo=UTC).isoformat(),
                    "seen": item["first_seen"].replace(tzinfo=UTC).isoformat(),
                    **shares(codes),
                }
            )
            if len(news) == 20:
                break
    return {
        "as_of": str(date)[:10] if date else None,
        "coverage": shares(covered)["cost_pct"] if date else None,
        "unmatched": sorted(held - covered),
        "overlaps": overlaps,
        "events": news,
        "through": now.isoformat(),
    }
