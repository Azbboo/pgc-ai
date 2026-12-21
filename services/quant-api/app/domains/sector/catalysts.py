"""Replay a 72-hour news window without admitting later backfills or withdrawn stories."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from app.domains.market import sessions
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def _batches(values):
    keys = sorted(values)
    for start in range(0, len(keys), 500):
        batch = keys[start : start + 500]
        yield batch, ",".join("?" for _ in batch)


def _public_history(db, prefixes: set[str], last: date):
    """Resolve bridge identities first. A correction need not have its own analytical row."""
    owners = {}
    versions = defaultdict(list)
    legacy = {}
    if not prefixes:
        return owners, versions, legacy

    # Inspect the transactional schema, not the separate read-only market snapshot.
    store = getattr(db, "oltp", db)
    if store.fetch_scalar(
        """SELECT count(*) FROM information_schema.tables
           WHERE table_schema=current_schema() AND table_name='intel_raw_items'"""
    ):
        for batch, bind in _batches(prefixes):
            for item_id, key in db.fetchall_tuples(
                f"""SELECT item_id,content_hash FROM intel_raw_items
                    WHERE item_id IN ({bind})
                       OR (LEFT(item_id,4)<>'raw_' AND LEFT(content_hash,24) IN ({bind}))""",
                [*("raw_" + prefix for prefix in batch), *batch],
            ):
                prefix = item_id[4:] if item_id.startswith("raw_") else key[:24]
                owners[prefix] = (item_id, key)

    # Keep all public versions, even if the latest one no longer passes the materiality gate.
    for batch, bind in _batches({key for _, key in owners.values()}):
        for row in db.fetchall_dicts(
            f"""SELECT i.item_id,i.content_hash,i.trade_date,i.created_at,i.materiality_passed,
                       t.released_at,t.first_seen
                FROM intel_raw_items i JOIN intel_release_times t
                  ON i.item_id=t.item_id AND i.content_hash=t.content_hash
                WHERE i.content_hash IN ({bind}) AND i.trade_date<=?
                  AND i.market='CN_A' AND i.source_tier='PUBLIC_FEED' AND i.category<>'CLIP'
                  AND i.created_at IS NOT NULL AND t.released_at<=t.first_seen
                ORDER BY t.first_seen DESC,i.created_at DESC,i.item_id DESC""",
            [*batch, last],
        ):
            versions[row["content_hash"]].append(row)

    # Only unowned bridges may use the release-only archive from older snapshots.
    for batch, bind in _batches(prefixes - owners.keys()):
        for prefix, release, seen in db.fetchall_tuples(
            f"""SELECT CASE WHEN LEFT(item_id,4)='raw_' THEN substr(item_id,5)
                            ELSE LEFT(content_hash,24) END, released_at, first_seen
                FROM intel_release_times WHERE substr(item_id,5) IN ({bind})
                   OR LEFT(content_hash,24) IN ({bind}) ORDER BY first_seen""",
            [*batch, *batch],
        ):
            legacy.setdefault(prefix, (release, seen))
    return owners, versions, legacy


def _latest_at(versions, day: date, end: datetime):
    latest = {}
    for key, history in versions.items():
        for row in history:
            if row["trade_date"] <= day and row["first_seen"] <= end and row["created_at"] <= end:
                latest[key] = row
                break
    return latest


def _local_clock(row: Row):
    text = str(row["pub_time"] or "").strip()
    try:
        local = datetime.fromisoformat(text if len(text) > 8 else row["td"] + "T" + text)
    except ValueError:
        return None, None
    if local.tzinfo or local.date() != row["trade_date"]:
        return None, None
    return local - timedelta(hours=8), row["created_at"]


def available_news(db: DuckDBClient, dates: list[str]) -> dict[str, list[Row]]:
    if not dates:
        return {}
    first = date.fromisoformat(min(dates)) - timedelta(days=3)
    last = date.fromisoformat(max(dates))
    rows = db.fetchall_dicts(
        """SELECT CAST(n.trade_date AS VARCHAR) AS td,n.title,n.themes_json,n.sentiment_tag,
                  n.news_id,n.trade_date,n.source,n.summary,n.symbols_json,n.created_at,n.pub_time
           FROM intel_catalyst_news n
           WHERE n.trade_date BETWEEN ? AND ? ORDER BY n.created_at DESC,n.news_id DESC""",
        [first, last],
    )
    titles = {r["news_id"][3:]: r["title"] for r in rows if r["news_id"].startswith("ag_")}
    owners, versions, legacy = _public_history(db, set(titles), last)
    now = sessions.now_cn().astimezone(UTC).replace(tzinfo=None)
    output = {}
    for td in dates:
        day = date.fromisoformat(td)
        end = min(now, datetime.combine(day, time(7)))  # 15:00 Shanghai in UTC
        latest = _latest_at(versions, day, end)
        # Block same-title copies before examining any older rows, regardless of insertion order.
        seen = {
            titles[prefix]
            for prefix, (_, key) in owners.items()
            if key in latest and not latest[key]["materiality_passed"]
        }
        output[td] = []
        for row in rows:
            if row["title"] in seen or row["trade_date"] > day:
                continue
            news_id = row["news_id"]
            if not news_id.startswith("ag_"):
                release, seen_at = _local_clock(row)
            elif news_id[3:] in owners:
                item_id, key = owners[news_id[3:]]
                current = latest.get(key)
                if not current or current["item_id"] != item_id:
                    continue
                release = current["released_at"]
                seen_at = max(current["first_seen"], current["created_at"])
            else:
                release, seen_at = legacy.get(news_id[3:], (None, None))
                if seen_at and row["created_at"]:
                    seen_at = max(seen_at, row["created_at"])
            if release and seen_at and end - timedelta(hours=72) < release <= seen_at <= end:
                output[td].append({**row, "released_at": release, "first_seen": seen_at})
                seen.add(row["title"])
    return output
