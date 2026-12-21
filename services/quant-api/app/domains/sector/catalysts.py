"""Replay a 72-hour news window without admitting later backfills or withdrawn stories."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from app.connectors.research_sources.base import compute_content_hash
from app.domains.market import sessions
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def _batches(values):
    keys = sorted(values)
    for start in range(0, len(keys), 500):
        batch = keys[start : start + 500]
        yield batch, ",".join("?" for _ in batch)


def _public_history(db, prefixes: set[str], title_hashes: dict[str, str], last: date):
    """Load both linked stories and public versions of standalone intraday copies."""
    owners = {}
    versions = defaultdict(list)
    legacy = {}
    if not title_hashes:
        return owners, versions, legacy

    # Inspect the transactional schema, not the separate read-only market snapshot.
    store = getattr(db, "oltp", db)
    tables = {
        name
        for (name,) in store.fetchall_tuples(
            """SELECT table_name FROM information_schema.tables WHERE table_schema=current_schema()
               AND table_name IN ('intel_raw_items','intel_release_times')"""
        )
    }
    if "intel_release_times" not in tables:
        return owners, versions, legacy
    keys = set()
    if "intel_raw_items" in tables:
        for batch, bind in _batches(prefixes):
            for item_id, key in db.fetchall_tuples(
                f"""SELECT item_id,content_hash FROM intel_raw_items
                    WHERE item_id IN ({bind})
                       OR (LEFT(item_id,4)<>'raw_' AND LEFT(content_hash,24) IN ({bind}))
                    ORDER BY CASE WHEN LEFT(item_id,4)='raw_' THEN 1 ELSE 0 END, item_id""",
                [*("raw_" + prefix for prefix in batch), *batch],
            ):
                prefix = item_id[4:] if item_id.startswith("raw_") else key[:24]
                owners[prefix] = (item_id, key)

        keys.update(key for _, key in owners.values())
        keys.update(title_hashes.values())
        # Older importers may have used a different fingerprint for the same headline.
        for batch, bind in _batches(title_hashes):
            keys.update(
                key
                for (key,) in db.fetchall_tuples(
                    f"""SELECT DISTINCT content_hash FROM intel_raw_items
                        WHERE title IN ({bind}) AND trade_date<=?
                          AND market='CN_A' AND source_tier='PUBLIC_FEED' AND category<>'CLIP'""",
                    [*batch, last],
                )
            )

    # Keep all public versions, even if the latest one no longer passes the materiality gate.
    for batch, bind in _batches(keys):
        for row in db.fetchall_dicts(
            f"""SELECT i.item_id,i.content_hash,i.title,i.summary,i.trade_date,i.created_at,i.materiality_passed,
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
                   OR LEFT(content_hash,24) IN ({bind}) ORDER BY first_seen,item_id,content_hash""",
            [*batch, *batch],
        ):
            if prefix in batch:
                legacy.setdefault(prefix, (release, seen))
    return owners, versions, legacy


def _latest_at(versions, day: date, end: datetime):
    latest = {}
    by_title = defaultdict(set)
    for key, history in versions.items():
        for row in history:
            if row["trade_date"] > day or row["first_seen"] > end or row["created_at"] > end:
                continue
            # History is newest first. Only visible headlines can establish an alias.
            by_title[row["title"]].add(key)
            latest.setdefault(key, row)
    return latest, by_title


def _norm_text(raw: Any) -> str:
    return re.sub(r"\s+", " ", str(raw or "")).strip()


def _same_body(public_row: Row, local_row: Row) -> bool:
    pub = _norm_text(public_row.get("summary"))
    raw = str(local_row.get("summary") or "")
    loc = _norm_text(raw)
    # Intraday sync truncates at 1000 characters before whitespace normalization.
    return pub == loc or (len(raw) >= 1000 and bool(loc) and pub.startswith(loc))


def _supersedes_local(current: Row, row: Row, release: datetime) -> bool:
    # A reused headline alone cannot link an older event to a fresh local report.
    return current["released_at"] >= release - timedelta(minutes=5) and (
        not current["materiality_passed"] or not _same_body(current, row)
    )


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
    prefixes = {r["news_id"][3:] for r in rows if r["news_id"].startswith("ag_")}
    title_hashes = {r["title"]: compute_content_hash(r["title"], r.get("source") or "", "") for r in rows}
    owners, versions, legacy = _public_history(db, prefixes, title_hashes, last)
    now = sessions.now_cn().astimezone(UTC).replace(tzinfo=None)
    output = {}
    for td in dates:
        day = date.fromisoformat(td)
        end = min(now, datetime.combine(day, time(7)))  # 15:00 Shanghai in UTC
        start = day - timedelta(days=3)
        candidates = [r for r in rows if start <= r["trade_date"] <= day]
        latest, by_title = _latest_at(versions, day, end)
        # The batch is only a prefetch. Build all links and exclusions from this day's candidates.
        for row in candidates:
            title, news_id = row["title"], row["news_id"]
            by_title[title].add(title_hashes[title])
            if news_id.startswith("ag_") and news_id[3:] in owners:
                by_title[title].add(owners[news_id[3:]][1])
        window_start = end - timedelta(hours=72)
        seen = set()
        output[td] = []
        for row in candidates:
            if row["title"] in seen:
                continue
            news_id = row["news_id"]
            local = not news_id.startswith("ag_")
            if local:
                release, seen_at = _local_clock(row)
            elif news_id[3:] in owners:
                item_id, key = owners[news_id[3:]]
                current = latest.get(key)
                if not current or current["item_id"] != item_id or not current["materiality_passed"]:
                    continue
                release = current["released_at"]
                seen_at = max(current["first_seen"], current["created_at"])
            else:
                release, seen_at = legacy.get(news_id[3:], (None, None))
                if seen_at and row["created_at"]:
                    seen_at = max(seen_at, row["created_at"])
            if not (release and seen_at and window_start < release <= seen_at <= end):
                continue
            if local and any(
                _supersedes_local(latest[key], row, release)
                for key in by_title[row["title"]]
                if key in latest
            ):
                continue
            output[td].append({**row, "released_at": release, "first_seen": seen_at})
            seen.add(row["title"])
    return output
