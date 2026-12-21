"""Replay a 72-hour news window without admitting later backfills."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from app.domains.market import sessions
from app.storage.duckdb_client import DuckDBClient


def available_news(db: DuckDBClient, dates: list[str]) -> dict[str, list[dict[str, Any]]]:
    if not dates:
        return {}
    first = date.fromisoformat(min(dates)) - timedelta(days=3)
    last = date.fromisoformat(max(dates))
    rows = db.fetchall_dicts(
        """SELECT CAST(n.trade_date AS VARCHAR) AS td,n.title,n.themes_json,n.sentiment_tag,
                  n.news_id,n.trade_date,n.source,n.summary,n.symbols_json,n.created_at,n.pub_time
           FROM intel_catalyst_news n
           WHERE n.trade_date BETWEEN ? AND ? ORDER BY n.trade_date DESC,n.pub_time DESC,n.news_id""",
        [first, last],
    )
    # The catalyst archive is analytical. Release times are transactional.
    hashes = sorted({row["news_id"][3:] for row in rows if row["news_id"].startswith("ag_")})
    stamps = {}
    for i in range(0, len(hashes), 500):
        batch = hashes[i:i+500]
        placeholders = ",".join("?" for _ in batch)
        for release in db.fetchall_dicts(
            f"""SELECT CASE WHEN LEFT(item_id,4)='raw_' THEN RIGHT(item_id,24)
                           ELSE LEFT(content_hash,24) END AS prefix, released_at, first_seen
                FROM intel_release_times WHERE RIGHT(item_id,24) IN ({placeholders})
                   OR LEFT(content_hash,24) IN ({placeholders}) ORDER BY first_seen""",
            [*batch, *batch],
        ):
            stamps.setdefault(release["prefix"], (release["released_at"],release["first_seen"]))
    now = sessions.now_cn().astimezone(sessions.CN).replace(tzinfo=None) - timedelta(hours=8)
    ends = {td: min(now,datetime.combine(date.fromisoformat(td), time(7))) for td in dates}  # 15:00 Shanghai in UTC
    output: dict[str, list[dict[str, Any]]] = {td: [] for td in dates}
    seen = {td: set() for td in dates}

    def version_order(row):
        created = row["created_at"] or datetime.min
        key = row["news_id"]
        first_seen = stamps.get(key[3:], (None, None))[1] if key.startswith("ag_") else None
        return created, first_seen or created, key

    for row in sorted(rows, key=version_order, reverse=True):
        if row["news_id"].startswith("ag_"):
            release, seen_at = stamps.get(row["news_id"][3:], (None, None))
            if seen_at is not None and row["created_at"]:
                seen_at = max(seen_at, row["created_at"])
        else:
            text = str(row["pub_time"] or "").strip()
            try:
                local = datetime.fromisoformat(text) if len(text) > 8 else datetime.fromisoformat(row["td"] + "T" + text)
            except ValueError:
                continue
            if local.tzinfo or local.date().isoformat() != row["td"]:
                continue
            release = local - timedelta(hours=8)
            seen_at = row["created_at"]
        if release is None or seen_at is None or seen_at < release:
            continue
        for td, end in ends.items():
            if end - timedelta(hours=72) < release <= seen_at <= end and row["title"] not in seen[td]:
                output[td].append({**row, "released_at": release, "first_seen": seen_at})
                seen[td].add(row["title"])
    return output
