"""Layer-1/2/3 Intelligence Collector, Materiality Gate & `intel_catalyst_news` Bridge."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

from app.config import Settings
from app.connectors.research_sources.base import (
    RawIntelRecord,
    compute_content_hash,
    evaluate_materiality,
    make_item_id,
)
from app.connectors.research_sources.public_feeds import collect_public_feeds
from app.connectors.research_sources.web_search import search_web_intel
from app.domains.intel.baseline_seed import _latest_db_trade_date, ensure_intel_baseline_if_empty
from app.domains.trading_agent.mapper_service import enrich_item_mappings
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


def _collect_internal_l1(
    db: DuckDBClient,
    trade_date: str,
    *,
    owner_user_id: str = "",
    include_personal_clips: bool = False,
) -> list[RawIntelRecord]:
    """Pull Layer-1 structured station intelligence. Strictly isolates private user clips."""
    ensure_intel_baseline_if_empty(db)
    records: list[RawIntelRecord] = []

    news_rows = db.fetchall_dicts(
        """
        SELECT news_id, trade_date, pub_time, source, title, summary, symbols_json, themes_json, sentiment_tag
        FROM intel_catalyst_news
        ORDER BY trade_date DESC, created_at DESC
        LIMIT 25
        """
    )
    for r in news_rows:
        title = str(r.get("title") or "").strip()
        if not title:
            continue
        summary = str(r.get("summary") or title).strip()
        src = _normalize_source_label(r.get("source"))
        ch = compute_content_hash(title, src, "")
        records.append(
            RawIntelRecord(
                item_id=make_item_id(ch),
                trade_date=str(r.get("trade_date") or trade_date),
                source_tier="INTERNAL",
                source_name=src,
                category="FLASH",
                title=title,
                summary=summary,
                url="",
                content_hash=ch,
                symbols=[str(s) for s in _safe_json_list(r.get("symbols_json")) if s],
                themes=[str(t) for t in _safe_json_list(r.get("themes_json")) if t],
            )
        )

    lhb_rows = db.fetchall_dicts(
        """
        SELECT trade_date, symbol, name, net_yi, seat_profile, profile_note
        FROM intel_lhb_summary
        ORDER BY trade_date DESC, ABS(net_yi) DESC
        LIMIT 12
        """
    )
    for r in lhb_rows:
        sym = str(r.get("symbol") or "").upper()
        if sym.startswith(("200", "900")):
            # Exclude B-share tickers from A-share LHB catalysts
            continue
        nm = str(r.get("name") or sym)
        prof = str(r.get("seat_profile") or "龙虎榜异动")
        note = str(r.get("profile_note") or "")
        net_yi = float(r.get("net_yi") or 0.0)
        if abs(net_yi) > 500.0:
            # Guard against upstream unit distortion (e.g. raw yuan written as yi)
            net_yi = round(net_yi / 1e4, 2) if abs(net_yi) > 1e4 else 0.0
        title = f"{nm}龙虎榜：{prof}（净额 {net_yi:+.2f} 亿）"
        ch = compute_content_hash(title, "龙虎榜席位", "")
        records.append(
            RawIntelRecord(
                item_id=make_item_id(ch),
                trade_date=str(r.get("trade_date") or trade_date),
                source_tier="INTERNAL",
                source_name="龙虎榜席位",
                category="LHB",
                title=title,
                summary=note or title,
                content_hash=ch,
                symbols=[sym] if sym else [],
            )
        )

    # Strict multi-tenant isolation: ONLY include owner's private clips on private USER_MISSION
    if include_personal_clips and owner_user_id.strip():
        clip_rows = db.fetchall_dicts(
            """
            SELECT clip_id, trade_date, source_platform, author_name, title, ai_summary
            FROM intel_clips
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT 8
            """,
            [owner_user_id.strip()],
        )
        for r in clip_rows:
            title = str(r.get("title") or "").strip()
            if not title:
                continue
            ch = compute_content_hash(f"clip:{owner_user_id}:{r.get('clip_id')}:{title}", "个人剪报", "")
            records.append(
                RawIntelRecord(
                    item_id=make_item_id(ch),
                    trade_date=str(r.get("trade_date") or trade_date),
                    source_tier="INTERNAL",
                    source_name=f"个人剪报·{r.get('author_name') or '笔记'}",
                    category="CLIP",
                    title=title,
                    summary=str(r.get("ai_summary") or title),
                    content_hash=ch,
                )
            )

    return records


def _persist_raw_items_and_bridge(
    db: DuckDBClient,
    records: list[RawIntelRecord],
    *,
    persist_public: bool = True,
) -> int:
    """Persist deduplicated raw items to `intel_raw_items` & bridge high-signal items to `intel_catalyst_news`."""
    if not records or not persist_public:
        return 0

    now = datetime.now(UTC).replace(tzinfo=None)
    raw_rows = []
    bridge_rows = []

    for rec in records:
        if rec.category == "CLIP":
            # Never persist private user clips into shared `intel_raw_items` or `intel_catalyst_news`
            continue
        try:
            td_obj = date.fromisoformat(rec.trade_date[:10])
        except ValueError:
            td_obj = now.date()

        raw_rows.append(
            (
                rec.item_id,
                rec.market,
                td_obj,
                rec.source_tier,
                rec.source_name[:32],
                rec.category[:24],
                rec.title[:250],
                rec.summary[:1450],
                rec.url[:500],
                rec.content_hash[:64],
                rec.published_at,
                json.dumps(rec.symbols, ensure_ascii=False),
                json.dumps(rec.themes, ensure_ascii=False),
                json.dumps(rec.atlas_tracks, ensure_ascii=False),
                int(rec.importance_score),
                bool(rec.materiality_passed),
                now,
            )
        )

        # Bridge high-signal L2/L3 items into `intel_catalyst_news` so `/theme` & `StockIntelTab` light up
        if rec.source_tier in ("PUBLIC_FEED", "WEB_SEARCH") and rec.materiality_passed:
            sentiment_tag = "利空排雷" if "减持" in rec.title or "立案" in rec.title or "亏损" in rec.title else "主线催化"
            bridge_rows.append(
                (
                    f"ag_{rec.content_hash[:24]}",
                    td_obj,
                    rec.published_at.strftime("%H:%M"),
                    rec.source_name[:32],
                    rec.title[:250],
                    rec.summary[:1000],
                    json.dumps(rec.symbols, ensure_ascii=False),
                    json.dumps(rec.themes, ensure_ascii=False),
                    sentiment_tag,
                    now,
                )
            )

    if raw_rows:
        db.executemany(
            """
            INSERT OR REPLACE INTO intel_raw_items (
                item_id, market, trade_date, source_tier, source_name, category,
                title, summary, url, content_hash, published_at,
                symbols_json, themes_json, atlas_tracks_json,
                importance_score, materiality_passed, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            raw_rows,
        )

    if bridge_rows and not getattr(db, "read_only", False):
        db.executemany(
            """
            INSERT OR REPLACE INTO intel_catalyst_news (
                news_id, trade_date, pub_time, source, title, summary,
                symbols_json, themes_json, sentiment_tag, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            bridge_rows,
        )

    return len(raw_rows)


async def collect_multilayer_intel(
    db: DuckDBClient,
    *,
    settings: Settings | None = None,
    trade_date: str | None = None,
    query: str = "",
    owner_user_id: str = "",
    include_public_feeds: bool = True,
    include_web_search: bool = False,
    include_personal_clips: bool = False,
    offline_only: bool = False,
    extra_records: list[RawIntelRecord] | None = None,
) -> tuple[list[RawIntelRecord], dict[str, Any]]:
    """Collect, enrich, materiality-score, deduplicate & persist multi-layer intel."""
    td_iso = trade_date or _latest_db_trade_date(db, settings)
    collected: list[RawIntelRecord] = []
    stats: dict[str, Any] = {
        "trade_date": td_iso,
        "l1_internal": 0,
        "l2_public": 0,
        "l3_web_search": 0,
        "materiality_passed": 0,
        "sources_used": [],
        "web_search_mode": "skipped",
    }

    # Layer 1: Internal PGC-AI structured database (+ owner-only private clips if private mission)
    l1 = _collect_internal_l1(
        db,
        td_iso,
        owner_user_id=owner_user_id,
        include_personal_clips=include_personal_clips,
    )
    collected.extend(l1)
    stats["l1_internal"] = len(l1)
    if l1:
        stats["sources_used"].append("站内情报底库")

    # Layer 2: Free public feeds (skipped when offline_only=True)
    if include_public_feeds and not offline_only:
        l2, l2_stats = collect_public_feeds(td_iso)
        collected.extend(l2)
        stats["l2_public"] = len(l2)
        stats["sources_used"].extend(l2_stats.get("sources_ok") or [])

    # Layer 3: Pluggable Bocha/Tavily search (only when query present & not offline_only)
    if include_web_search and query.strip() and not offline_only:
        l3, l3_stats = await search_web_intel(query.strip(), trade_date=td_iso, db=db, settings=settings)
        collected.extend(l3)
        stats["l3_web_search"] = len(l3)
        stats["web_search_mode"] = l3_stats.get("web_search_mode", "fallback_no_key")
        stats["sources_used"].extend(l3_stats.get("sources") or [])
    elif include_web_search and offline_only:
        stats["web_search_mode"] = "offline_fallback"

    if extra_records:
        collected.extend(extra_records)

    # Deduplicate by content_hash + enrich mappings + evaluate deterministic materiality gate
    deduped: list[RawIntelRecord] = []
    seen_hashes: set[str] = set()
    q_low = query.strip().lower()

    for rec in collected:
        if rec.content_hash in seen_hashes:
            continue
        seen_hashes.add(rec.content_hash)

        explicit_syms = list(rec.symbols)
        syms, themes, atlas_matches = enrich_item_mappings(
            db,
            rec.title,
            rec.summary,
            existing_symbols=explicit_syms,
        )
        rec.symbols = syms
        rec.themes = list(dict.fromkeys([*rec.themes, *themes]))[:5]
        rec.atlas_tracks = [str(m["track_key"]) for m in atlas_matches]

        # Score materiality using explicit symbols for overseas RSS so Atlas core-stock
        # expansion doesn't inflate generic foreign headlines over A-share announcements/LHB.
        score_symbols = explicit_syms if rec.category == "OVERSEAS" else rec.symbols
        imp, passed, _ = evaluate_materiality(
            rec.title,
            rec.summary,
            category=rec.category,
            source_tier=rec.source_tier,
            symbols=score_symbols,
            atlas_tracks=rec.atlas_tracks,
        )
        if q_low and (q_low in rec.title.lower() or q_low in rec.summary.lower()):
            imp = min(100, imp + 18)
            passed = True
        rec.importance_score = imp
        rec.materiality_passed = passed
        deduped.append(rec)

    deduped.sort(key=lambda r: (-r.importance_score, r.published_at), reverse=False)
    deduped.sort(key=lambda r: -r.importance_score)
    stats["total_deduped"] = len(deduped)
    stats["materiality_passed"] = sum(1 for r in deduped if r.materiality_passed)
    stats["sources_used"] = list(dict.fromkeys(stats["sources_used"])) or ["站内情报底库"]

    _persist_raw_items_and_bridge(db, deduped, persist_public=True)
    return deduped, stats


def query_intel_raw_feed(
    db: DuckDBClient,
    *,
    category: str = "ALL",
    track_key: str = "",
    q: str = "",
    limit: int = 40,
) -> list[dict[str, Any]]:
    """Query archived multi-source intelligence items for the War Room left stream."""
    ensure_intel_baseline_if_empty(db)
    rows = db.fetchall_dicts(
        """
        SELECT item_id, market, trade_date, source_tier, source_name, category,
               title, summary, url, published_at, symbols_json, themes_json,
               atlas_tracks_json, importance_score, materiality_passed
        FROM intel_raw_items
        ORDER BY trade_date DESC, importance_score DESC, published_at DESC
        LIMIT 120
        """
    )

    if not rows:
        # Seamless fallback from existing `intel_catalyst_news` before first collection run
        fallback_rows = db.fetchall_dicts(
            """
            SELECT news_id, trade_date, pub_time, source, title, summary, symbols_json, themes_json, sentiment_tag
            FROM intel_catalyst_news
            ORDER BY trade_date DESC, created_at DESC
            LIMIT 40
            """
        )
        items: list[dict[str, Any]] = []
        for r in fallback_rows:
            title = str(r.get("title") or "")
            summary = str(r.get("summary") or "")
            syms = _safe_json_list(r.get("symbols_json"))
            themes = _safe_json_list(r.get("themes_json"))
            imp, passed, _ = evaluate_materiality(title, summary, symbols=syms)
            items.append(
                {
                    "item_id": str(r["news_id"]),
                    "market": "CN_A",
                    "trade_date": str(r["trade_date"]),
                    "source_tier": "INTERNAL",
                    "source_name": str(r.get("source") or "盘中快讯"),
                    "category": "FLASH",
                    "title": title,
                    "summary": summary,
                    "url": "",
                    "published_at": f"{r['trade_date']} {r.get('pub_time') or '09:30'}",
                    "symbols": syms,
                    "themes": themes,
                    "atlas_tracks": [],
                    "importance_score": imp,
                    "materiality_passed": passed,
                }
            )
        return items[:limit]

    cat_up = (category or "ALL").strip().upper()
    tk_clean = (track_key or "").strip().lower()
    q_low = (q or "").strip().lower()
    out: list[dict[str, Any]] = []
    for r in rows:
        if cat_up != "ALL" and str(r.get("category") or "").upper() != cat_up:
            continue
        atlas_tracks = _safe_json_list(r.get("atlas_tracks_json"))
        if tk_clean and tk_clean not in [str(t).lower() for t in atlas_tracks]:
            continue
        title = str(r.get("title") or "")
        summary = str(r.get("summary") or "")
        if q_low and q_low not in title.lower() and q_low not in summary.lower():
            continue
        out.append(
            {
                "item_id": str(r["item_id"]),
                "market": str(r.get("market") or "CN_A"),
                "trade_date": str(r["trade_date"]),
                "source_tier": str(r.get("source_tier") or "PUBLIC_FEED"),
                "source_name": str(r.get("source_name") or ""),
                "category": str(r.get("category") or "FLASH"),
                "title": title,
                "summary": summary,
                "url": str(r.get("url") or ""),
                "published_at": str(r.get("published_at") or ""),
                "symbols": _safe_json_list(r.get("symbols_json")),
                "themes": _safe_json_list(r.get("themes_json")),
                "atlas_tracks": atlas_tracks,
                "importance_score": int(r.get("importance_score") or 0),
                "materiality_passed": bool(r.get("materiality_passed")),
            }
        )
        if len(out) >= limit:
            break
    return out
