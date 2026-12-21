"""Read shared news and dated evidence with the same visibility and release-time rules."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.connectors.research_sources.base import RawIntelRecord, evaluate_materiality
from app.domains.cross_market.subtheme_catalog import display_text, match_codes
from app.domains.intel.baseline_seed import ensure_intel_baseline_if_empty
from app.domains.intel.public_versions import VISIBLE_PUBLIC_SQL
from app.domains.market import sessions
from app.storage.duckdb_client import DuckDBClient

_SOURCE_LABEL_MAP: dict[str, str] = {
    "yicai_home": "第一财经",
    "yicai": "第一财经",
    "cls": "财联社电报",
    "cls_telegraph": "财联社电报",
    "eastmoney": "东方财富",
    "eastmoney_flash": "东方财富快讯",
    "cninfo": "巨潮公告",
    "stcn": "证券时报",
    "cs": "中证网",
    "jin10": "金十财经",
    "wallstreetcn": "华尔街见闻",
    "sina_724": "新浪财经7x24",
    "ths_flash": "同花顺快讯",
    "em_report": "券商研报",
}


def _normalize_source_label(raw: Any) -> str:
    txt = str(raw or "").strip()
    if not txt:
        return "盘中快讯"
    mapped = _SOURCE_LABEL_MAP.get(txt.lower())
    if mapped:
        return mapped
    if txt.isascii() and ("_" in txt or txt.islower()):
        return "财经快讯"
    return txt[:32]


def _safe_json_list(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            val = json.loads(raw)
            return val if isinstance(val, list) else []
        except Exception:
            return []
    return []


_VISIBLE_FEED_SOURCE = """
        FROM intel_raw_items i LEFT JOIN intel_release_times t
          ON i.item_id=t.item_id AND i.content_hash=t.content_hash
        WHERE i.market='CN_A' AND i.trade_date<=? AND i.category<>'CLIP'
          AND i.source_tier IN ('PUBLIC_FEED','WEB_SEARCH','INTERNAL')
          AND i.published_at<=? AND i.created_at<=?
          AND (t.released_at IS NULL OR (t.released_at<=t.first_seen AND t.first_seen<=?))
"""


def query_intel_raw_feed(
    db: DuckDBClient,
    *,
    category: str = "ALL",
    track_key: str = "",
    q: str = "",
    limit: int = 40,
    evidence_ids: list[str] | None = None,
    through_day: str = "",
    known_at: datetime | None = None,
    read_only: bool = False,
) -> list[dict[str, Any]]:
    """Query archived multi-source intelligence items for the War Room left stream."""
    if not read_only:
        ensure_intel_baseline_if_empty(db)
    local = sessions.now_cn()
    now = local.astimezone(UTC).replace(tzinfo=None)
    upper = min(local.date(), date.fromisoformat(through_day)) if through_day else local.date()
    if known_at is not None:
        limit_at = known_at.astimezone(UTC).replace(tzinfo=None) if known_at.tzinfo else known_at
        now = min(now, limit_at)
        local = now.replace(tzinfo=UTC).astimezone(sessions.CN)
        upper = min(upper, local.date())
    filters: list[str] = []
    visible_at = [upper, now, now, now]
    params: list[Any] = [*visible_at]
    if evidence_ids is not None:
        if not evidence_ids:
            return []
        filters.append("i.item_id IN (" + ",".join("?" for _ in evidence_ids) + ")")
        params.extend(evidence_ids)
    else:
        # Search the current version only. An evidence link can still name a specific earlier one.
        filters.append("i.version_rank = 1")
    cat_up = (category or "ALL").strip().upper()
    tk_clean = (track_key or "").strip().lower()
    q_low = (q or "").strip().lower()
    if cat_up != "ALL":
        filters.append("UPPER(i.category) = ?")
        params.append(cat_up)
    if tk_clean:
        filters.append("strpos(LOWER(i.atlas_tracks_json), ?) > 0")
        params.append(json.dumps(tk_clean, ensure_ascii=False))
    if q_low:
        filters.append(
            "strpos(LOWER(concat_ws(' ', i.title, i.summary, i.source_name, i.symbols_json, i.themes_json)), ?) > 0"
        )
        params.append(q_low)
    where = " AND ".join(filters)
    rows = db.fetchall_dicts(
        f"""
        SELECT * FROM (
        SELECT i.item_id,i.market,i.trade_date,i.source_tier,i.source_name,i.category,
               i.title,i.summary,i.url,t.released_at,i.symbols_json,i.themes_json,
               i.atlas_tracks_json,i.importance_score,i.materiality_passed,i.published_at,
               row_number() OVER (PARTITION BY i.content_hash
                 ORDER BY coalesce(t.first_seen,i.created_at) DESC,i.created_at DESC,i.item_id DESC) AS version_rank
        {_VISIBLE_FEED_SOURCE}
        ) i WHERE {where}
        ORDER BY trade_date DESC, importance_score DESC, published_at DESC
        LIMIT 120
        """,
        params,
    )
    for row in rows:
        stamp = row.get("released_at")
        row["published_at"] = (
            stamp.replace(tzinfo=UTC).astimezone(sessions.CN).isoformat(timespec="minutes") if stamp else ""
        )
    if (read_only or not rows) and evidence_ids is None and not tk_clean and cat_up in ("ALL", "FLASH"):
        news = db.fetchall_dicts(
            """
            SELECT news_id AS item_id, trade_date, TRY_CAST(pub_time AS TIME) AS clock, source AS source_name,
                   title, summary, symbols_json, themes_json
            FROM (
                SELECT *, row_number() OVER (
                    PARTITION BY title ORDER BY created_at DESC, news_id DESC
                ) AS version_rank
                FROM intel_catalyst_news
                WHERE trade_date<=? AND created_at<=? AND LEFT(news_id, 3)<>'ag_'
                  AND (trade_date<? OR TRY_CAST(pub_time AS TIME)<=? OR COALESCE(pub_time, '')='')
            ) local_news
            WHERE version_rank=1
              AND contains(LOWER(concat_ws(' ', title, summary, source, symbols_json, themes_json)), ?)
            ORDER BY trade_date DESC, created_at DESC
            LIMIT 120
            """,
            [upper, now, local.date(), local.time(), q_low],
        )
        if news:
            # Legacy local copies may lack the ag_ prefix. The two stores cannot be joined.
            titles = [n["title"] for n in news]
            bind = ",".join("?" for _ in titles)
            covered = db.fetchall_tuples(
                f"SELECT DISTINCT i.title {_VISIBLE_FEED_SOURCE} AND i.title IN ({bind})",
                [*visible_at, *titles],
            )
            archived_titles = {title for (title,) in covered}
            news = [n for n in news if n["title"] not in archived_titles]
        rows.extend(news)
        for row in news:
            rank, passed, _ = evaluate_materiality(
                row["title"], row.get("summary") or "", symbols=_safe_json_list(row.get("symbols_json"))
            )
            row.update(
                importance_score=rank, materiality_passed=passed, category="FLASH", source_tier="INTERNAL"
            )
            stamp = row.get("clock")
            row["published_at"] = (
                datetime.combine(row["trade_date"], stamp, tzinfo=sessions.CN).isoformat(timespec="minutes")
                if stamp
                else ""
            )

    if read_only:
        rows.sort(key=lambda item: (str(item["trade_date"]), item.get("published_at", "")), reverse=True)
    out: list[dict[str, Any]] = []
    for r in rows:
        if cat_up != "ALL" and str(r.get("category") or "").upper() != cat_up:
            continue
        atlas_tracks = _safe_json_list(r.get("atlas_tracks_json"))
        if tk_clean and tk_clean not in [str(t).lower() for t in atlas_tracks]:
            continue
        title = str(r.get("title") or "")
        summary = str(r.get("summary") or "")
        out.append(
            {
                "item_id": str(r["item_id"]),
                "market": str(r.get("market") or "CN_A"),
                "trade_date": str(r["trade_date"]),
                "source_tier": str(r.get("source_tier") or "PUBLIC_FEED"),
                "source_name": display_text(_normalize_source_label(r.get("source_name"))),
                "category": str(r.get("category") or "FLASH"),
                "title": display_text(title),
                "summary": display_text(summary),
                "subtheme_codes": match_codes(title + " " + summary),
                "url": str(r.get("url") or ""),
                "published_at": str(r.get("published_at") or ""),
                "symbols": _safe_json_list(r.get("symbols_json")),
                "themes": [
                    display_text(x) for x in _safe_json_list(r.get("themes_json")) if isinstance(x, str)
                ],
                "atlas_tracks": atlas_tracks,
                "importance_score": int(r.get("importance_score") or 0),
                "materiality_passed": bool(r.get("materiality_passed")),
            }
        )
        if len(out) >= limit:
            break
    return out


def dated_public_items(db: DuckDBClient, day: str, cutoff_cn: datetime) -> list[RawIntelRecord]:
    """Restore the original tier instead of recirculating the ag_ bridge as a domestic source."""
    at = min(cutoff_cn, sessions.now_cn()).astimezone(UTC).replace(tzinfo=None)
    records = db.fetchall_dicts(
        VISIBLE_PUBLIC_SQL
        + " ORDER BY trade_date DESC,importance_score DESC,released_at DESC,item_id LIMIT 120",
        [day, at - timedelta(hours=72), at, at],
    )
    return [
        RawIntelRecord(
            item_id=r["item_id"],
            content_hash=r["content_hash"],
            trade_date=str(r["trade_date"]),
            source_tier="PUBLIC_FEED",
            source_name=r["source_name"],
            category=r["category"],
            title=r["title"],
            summary=r["summary"] or "",
            url=r["url"] or "",
            published_at=r["released_at"],
            release_utc=r["released_at"],
            observed_utc=max(r["first_seen"], r["created_at"]),
            symbols=[v for v in _safe_json_list(r["symbols_json"]) if isinstance(v, str) and v],
            themes=[v for v in _safe_json_list(r["themes_json"]) if isinstance(v, str)],
        )
        for r in records
    ]
