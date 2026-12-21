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
from app.domains.cross_market.subtheme_catalog import match_codes
from app.domains.intel.baseline_seed import _latest_db_trade_date, ensure_intel_baseline_if_empty
from app.domains.intel.public_versions import VersionBatch, bridge_versions, new_versions
from app.domains.market import sessions
from app.domains.market.pulse_fields import observed
from app.domains.trading_agent.archive_reads import (
    _normalize_source_label,
    _safe_json_list,
    dated_public_items,
)
from app.domains.trading_agent.archive_reads import query_intel_raw_feed as query_intel_raw_feed
from app.domains.trading_agent.mapper_service import enrich_item_mappings
from app.storage.duckdb_client import DuckDBClient


def slot_deadline_cn(trade_date: str, slot: str) -> datetime:
    """The clock for replayed reports cannot move beyond the original slot."""
    clock = {
        "PREMARKET_0845": "08:45",
        "AUCTION_0926": "09:26",
        "INTRADAY_ALERT": "15:00",
        "POSTMARKET_1525": "15:25",
        "POSTMARKET_1730": "17:30",
    }[slot]
    return datetime.fromisoformat(f"{trade_date}T{clock}").replace(tzinfo=sessions.CN)


def slot_cutoff_cn(trade_date: str, slot: str) -> datetime:
    return min(sessions.now_cn(), slot_deadline_cn(trade_date, slot))


def _available_at(record: RawIntelRecord, cutoff_cn: datetime | None) -> bool:
    # Storage and source sorting both use UTC without zone information.
    if record.release_utc and record.release_utc.tzinfo:
        record.release_utc = record.release_utc.astimezone(UTC).replace(tzinfo=None)
    if record.published_at and record.published_at.tzinfo:
        record.published_at = record.published_at.astimezone(UTC).replace(tzinfo=None)
    if record.observed_utc and record.observed_utc.tzinfo:
        record.observed_utc = record.observed_utc.astimezone(UTC).replace(tzinfo=None)
    if cutoff_cn is None:
        return True
    if not record.trade_date or record.trade_date[:10] > cutoff_cn.date().isoformat():
        return False
    if record.observed_utc and record.observed_utc > cutoff_cn.astimezone(UTC).replace(tzinfo=None):
        return False
    stamp = record.release_utc or record.published_at
    return stamp is not None and stamp <= cutoff_cn.astimezone(UTC).replace(tzinfo=None)


def _collect_internal_l1(
    db: DuckDBClient,
    trade_date: str,
    *,
    owner_user_id: str = "",
    include_personal_clips: bool = False,
    cutoff_cn: datetime | None = None,
    lhb_trade_date: str | None = None,
) -> list[RawIntelRecord]:
    """Pull Layer-1 structured station intelligence. Strictly isolates private user clips."""
    ensure_intel_baseline_if_empty(db)
    records: list[RawIntelRecord] = []
    local = sessions.now_cn()
    if cutoff_cn is not None:
        local = min(local, cutoff_cn.astimezone(sessions.CN))
    now = local.astimezone(UTC).replace(tzinfo=None)
    cutoff = min(date.fromisoformat(trade_date), local.date())

    news_rows = db.fetchall_dicts(
        """
        SELECT news_id, trade_date, pub_time, source, title, summary, symbols_json, themes_json, sentiment_tag
        FROM intel_catalyst_news
        WHERE trade_date<=? AND created_at<=? AND (? OR LEFT(news_id,3)<>'ag_')
          AND (trade_date<? OR TRY_CAST(pub_time AS TIME)<=? OR COALESCE(pub_time, '')='')
        ORDER BY trade_date DESC, created_at DESC
        LIMIT 25
        """,
        [cutoff, now, cutoff_cn is None, local.date(), local.time()],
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
                # Re-extract legacy agent bridge mentions from the text. Old ag_ rows
                # may contain Atlas constituents that were never named in the article.
                symbols=[]
                if str(r["news_id"]).startswith("ag_")
                else [str(s) for s in _safe_json_list(r.get("symbols_json")) if s],
                themes=[str(t) for t in _safe_json_list(r.get("themes_json")) if t],
            )
        )

    last_close = min(cutoff, sessions.closed_through(local))
    if lhb_trade_date is not None:
        last_close = min(last_close, date.fromisoformat(lhb_trade_date))
    lhb_rows = db.fetchall_dicts(
        """
        SELECT trade_date, symbol, name, net_yi, seat_profile, profile_note
        FROM intel_lhb_summary
        WHERE trade_date<=? AND (CAST(? AS DATE) IS NULL OR trade_date=?)
          AND (? OR updated_at<=?)
        ORDER BY trade_date DESC, ABS(net_yi) DESC
        LIMIT 12
        """,
        [last_close, lhb_trade_date, lhb_trade_date, cutoff_cn is None, now],
    )
    for r in lhb_rows:
        sym = str(r.get("symbol") or "").upper()
        if sym.startswith(("200", "900")):
            # Exclude B-share tickers from A-share LHB catalysts
            continue
        nm = str(r.get("name") or sym)
        prof = str(r.get("seat_profile") or "龙虎榜异动")
        note = str(r.get("profile_note") or "")
        net_yi = observed(r.get("net_yi"))
        amount = f"（净额 {net_yi:+.2f} 亿）" if net_yi is not None and abs(net_yi) <= 500 else ""
        title = f"{nm}龙虎榜：{prof}{amount}"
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
            WHERE user_id = ? AND trade_date <= ? AND created_at <= ?
            ORDER BY created_at DESC
            LIMIT 8
            """,
            [owner_user_id.strip(), cutoff, now],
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
    observed_by_collector: bool = False,
) -> int:
    """Persist deduplicated raw items to `intel_raw_items` & bridge high-signal items to `intel_catalyst_news`."""
    if not records or not persist_public:
        return 0

    now = datetime.now(UTC).replace(tzinfo=None)
    for rec in records:
        if not observed_by_collector or rec.observed_utc is None:
            rec.observed_utc = now
    with db.oltp_transaction() as tx:
        batch = new_versions(tx, records)
        _write_versions(tx, batch)
    # API readers may have committed a version without a writable analytical snapshot.
    if not getattr(db, "read_only", False):
        _bridge_public(db, records)
    return len(batch.fresh)


def _write_versions(db, batch: VersionBatch):
    raw_rows = []
    for rec in batch.fresh:
        try:
            td_obj = date.fromisoformat(rec.trade_date[:10])
        except ValueError:
            td_obj = rec.observed_utc.date()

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
                rec.observed_utc,
            )
        )

    if raw_rows:
        db.executemany(
            """
            INSERT INTO intel_raw_items (
                item_id, market, trade_date, source_tier, source_name, category,
                title, summary, url, content_hash, published_at,
                symbols_json, themes_json, atlas_tracks_json,
                importance_score, materiality_passed, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(item_id) DO NOTHING
            """,
            raw_rows,
        )

    if batch.releases:
        db.executemany(
            """INSERT INTO intel_release_times (item_id,content_hash,released_at,first_seen)
               VALUES (?,?,?,?) ON CONFLICT(item_id,content_hash) DO NOTHING""",
            batch.releases,
        )


def _bridge_public(db, records):
    versions = {
        "ag_" + (r["item_id"][4:] if r["item_id"].startswith("raw_") else r["content_hash"][:24]): r
        for r in bridge_versions(db, records)
    }
    if not versions:
        return
    bind = ",".join("?" for _ in versions)
    existing = dict(
        db.fetchall_tuples(
            f"SELECT news_id, pub_time FROM intel_catalyst_news WHERE news_id IN ({bind})", list(versions)
        )
    )
    bridge_rows = []
    repairs = []
    for news_id, row in versions.items():
        release = row["released_at"]
        clock = ""
        if release and row["first_seen"] and release <= row["first_seen"]:
            clock = release.replace(tzinfo=UTC).astimezone(sessions.CN).strftime("%H:%M")
        if news_id in existing:
            if clock and not existing[news_id]:
                repairs.append((clock, news_id))
            continue
        title = row["title"]
        sentiment = "利空排雷" if any(word in title for word in ("减持", "立案", "亏损")) else "主线催化"
        bridge_rows.append(
            (
                news_id,
                row["trade_date"],
                clock,
                row["source_name"],
                title,
                (row["summary"] or "")[:1000],
                row["symbols_json"],
                row["themes_json"],
                sentiment,
                row["created_at"],
            )
        )
    if repairs:
        db.executemany(
            "UPDATE intel_catalyst_news SET pub_time=? WHERE news_id=? AND coalesce(pub_time,'')=''",
            repairs,
        )
    if bridge_rows:
        db.executemany(
            """
            INSERT INTO intel_catalyst_news (
                news_id, trade_date, pub_time, source, title, summary,
                symbols_json, themes_json, sentiment_tag, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(news_id) DO NOTHING
            """,
            bridge_rows,
        )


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
    cutoff_cn: datetime | None = None,
    lhb_trade_date: str | None = None,
    offline_only: bool = False,
    extra_records: list[RawIntelRecord] | None = None,
    scheduled_search: bool = False,
    include_archived_public: bool = False,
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
        cutoff_cn=cutoff_cn,
        lhb_trade_date=lhb_trade_date,
    )
    replay = cutoff_cn is not None and sessions.now_cn() > cutoff_cn
    archived = []
    if cutoff_cn and include_public_feeds and (include_archived_public or replay):
        archived = dated_public_items(db, td_iso, cutoff_cn)
        stats["archived_public"] = len(archived)
    collected.extend(l1)
    stats["l1_internal"] = len(l1)
    if l1:
        stats["sources_used"].append("站内情报底库")

    def accept_live(records):
        seen = sessions.now_cn()
        if cutoff_cn is not None and seen > cutoff_cn:
            return []
        accepted = []
        for rec in records:
            if not _available_at(rec, seen if cutoff_cn else None):
                continue
            rec.observed_utc = seen.astimezone(UTC).replace(tzinfo=None)
            accepted.append(rec)
        return accepted

    # Layer 2: Free public feeds (skipped when offline_only=True)
    if include_public_feeds and not offline_only and not replay:
        l2, l2_stats = collect_public_feeds(td_iso)
        l2 = accept_live(l2)
        collected.extend(l2)
        stats["l2_public"] = len(l2)
        stats["sources_used"].extend(l2_stats.get("sources_ok") or [])

    # Layer 3: Pluggable Bocha/Tavily search (only when query present & not offline_only)
    if (
        include_web_search
        and query.strip()
        and not offline_only
        and not replay
        and (cutoff_cn is None or sessions.now_cn() <= cutoff_cn)
    ):
        l3, l3_stats = await search_web_intel(query.strip(), trade_date=td_iso, db=db, settings=settings)
        l3 = accept_live(l3)
        collected.extend(l3)
        stats["l3_web_search"] = len(l3)
        stats["web_search_mode"] = l3_stats.get("web_search_mode", "fallback_no_key")
        stats["sources_used"].extend(l3_stats.get("sources") or [])
    elif include_web_search and offline_only:
        stats["web_search_mode"] = "offline_fallback"

    if extra_records and not replay:
        collected.extend(accept_live(extra_records))
    # A current public correction takes priority over the archived version of the same headline.
    collected.extend(archived)

    # Deduplicate by content_hash + enrich mappings + evaluate deterministic materiality gate
    deduped: list[RawIntelRecord] = []
    seen_hashes: set[str] = set()

    for rec in sorted(collected, key=lambda r: r.release_utc is None):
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
        rec.subtheme_codes = match_codes(f"{rec.title} {rec.summary}")
        rec.themes = list(dict.fromkeys([*rec.themes, *themes]))[:5]
        rec.atlas_tracks = [str(m["track_key"]) for m in atlas_matches]

        # Prefer original source tags when weighting an overseas headline.
        score_symbols = explicit_syms if rec.category == "OVERSEAS" else rec.symbols
        imp, passed, _ = evaluate_materiality(
            rec.title,
            rec.summary,
            category=rec.category,
            source_tier=rec.source_tier,
            symbols=score_symbols,
            atlas_tracks=rec.atlas_tracks,
        )
        rec.importance_score = imp
        rec.materiality_passed = passed
        deduped.append(rec)

    deduped.sort(key=lambda r: (-r.importance_score, r.published_at), reverse=False)
    deduped.sort(key=lambda r: -r.importance_score)
    stats["total_deduped"] = len(deduped)
    stats["materiality_passed"] = sum(1 for r in deduped if r.materiality_passed)
    stats["sources_used"] = list(dict.fromkeys(stats["sources_used"])) or ["站内情报底库"]

    # Replaying a dated story must not move its publication, observation or archive date.
    restored = {id(r) for r in archived}
    _persist_raw_items_and_bridge(
        db,
        [r for r in deduped if id(r) not in restored],
        observed_by_collector=True,
        persist_public=not replay and not owner_user_id and (not query.strip() or scheduled_search),
    )
    return deduped, stats
