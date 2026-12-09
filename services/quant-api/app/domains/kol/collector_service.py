"""KOL forum ingestion, B-tier noise filtering, mention mapping & market cross-verification."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.config import Settings
from app.connectors.kol_forum_sources import (
    KolRawPost,
    fetch_public_author_feed,
    fetch_public_stock_posts,
    fetch_tgb_hot_stocks,
    fetch_ths_hot_stocks,
)
from app.domains.intel.baseline_seed import _latest_db_trade_date
from app.domains.intel.clip_parser import (
    _call_multimodal_llm,
    _extract_mentions_from_text_offline,
    _infer_local_stance,
    _lookup_stock_price_on_or_near,
    _resolve_mention_symbol,
)
from app.domains.intel.dossier_service import get_stock_intel_dossier
from app.domains.kol.repository import (
    compute_review_content_hash,
    find_author_by_name_or_handle,
    insert_review_if_new,
    list_authors,
    update_author_tier_and_active,
    upsert_author,
)
from app.domains.kol.seed_authors import (
    ensure_seed_kol_authors,
    is_system_aggregator_author,
    make_live_author_id,
)
from app.engines.intel_crosscheck import CrowdingVerdict, evaluate_clip_mention
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

CN_TZ = ZoneInfo("Asia/Shanghai")

SPAM_NOISE_KEYWORDS: tuple[str, ...] = (
    "加微信",
    "加V",
    "加v",
    "荐股",
    "收费群",
    "内部消息",
    "明天一字",
    "必涨停",
    "垃圾股",
)

_LEVEL_CUE_RE = re.compile(
    r"(?:5日线|10日线|20日线|均价线|均线|回踩[^，。；;\s]{0,12}|封板[^，。；;\s]{0,10}|"
    r"分歧承接[^，。；;\s]{0,10}|低吸[^，。；;\s]{0,10}|止损[^，。；;\s]{0,10}|\d+(?:\.\d{1,2})?元)"
)


def _map_stance(raw_stance: str) -> str:
    st = str(raw_stance or "").strip().upper()
    if st in ("BULL", "PULLBACK", "DIVERGE", "BEAR"):
        return st
    if st == "WATCH":
        return "DIVERGE"
    return "DIVERGE"


def _extract_key_levels(text: str) -> str:
    hits: list[str] = []
    for m in _LEVEL_CUE_RE.finditer(str(text or "")):
        token = m.group(0).strip()
        if token and token not in hits:
            hits.append(token)
        if len(hits) >= 4:
            break
    return " / ".join(hits)[:200]


def _match_whitelist_author(post: KolRawPost, authors: list[dict[str, Any]]) -> dict[str, Any] | None:
    p_name = str(post.author_name or "").strip()
    p_handle = str(post.author_handle or "").strip()
    p_plat = str(post.source_platform or "").strip()
    for a in authors:
        disp = str(a.get("display_name") or "").strip()
        if disp and (disp == p_name or disp == p_handle):
            return a
        handles = a.get("platform_handles") or {}
        if isinstance(handles, dict):
            bound = str(handles.get(p_plat) or "").strip()
            if bound and (bound == p_handle or bound == p_name):
                return a
            for val in handles.values():
                v = str(val or "").strip()
                if v and (v == p_handle or v == p_name):
                    return a
    return None


def passes_kol_quality_filter(
    post: KolRawPost,
    authors: list[dict[str, Any]],
) -> tuple[bool, dict[str, Any] | None, str]:
    """Filter out retail shills/noise; admit S/A whitelist or substantive high-like B-tier posts."""
    merged = f"{post.title} {post.content}"
    if any(bad in merged for bad in SPAM_NOISE_KEYWORDS):
        return False, None, "spam_keyword"

    matched = _match_whitelist_author(post, authors)
    if matched is not None:
        return True, matched, "whitelist"

    clean_len = len(str(post.content or "").strip())
    likes = int(post.likes or 0)
    replies = int(post.replies or 0)
    if post.is_essence and clean_len >= 24 and (likes >= 10 or replies >= 10):
        return True, None, "b_tier_essence"
    if clean_len >= 60 and (likes >= 20 or replies >= 15):
        return True, None, "b_tier_essence"
    return False, None, "low_substance_noise"


def _build_crowding_obj(dossier: dict[str, Any]) -> CrowdingVerdict:
    c = dossier.get("crowding") or {}
    return CrowdingVerdict(
        signal_code=str(c.get("signal_code") or "NEUTRAL"),
        signal_label=str(c.get("signal_label") or "常态关注"),
        crowd_score=int(c.get("crowd_score") or 20),
        tone=str(c.get("tone") or "neutral"),
        verdict_text=str(c.get("verdict_text") or ""),
    )


def ingest_kol_posts(
    db: DuckDBClient,
    posts: list[KolRawPost],
    *,
    default_symbol: str | None = None,
    default_stock_name: str | None = None,
    trade_date_iso: str | None = None,
    force_admit: bool = False,
) -> dict[str, int]:
    """Filter, map stock mentions, cross-verify against live market state, and persist new reviews."""
    ensure_seed_kol_authors(db)
    authors = list_authors(db, active_only=False)
    td_iso = (trade_date_iso or _latest_db_trade_date(db) or datetime.now(CN_TZ).date().isoformat())[:10]

    stats = {"fetched_posts": len(posts), "saved_reviews": 0, "skipped_noise": 0, "deduped": 0}
    dossier_cache: dict[str, dict[str, Any]] = {}

    for post in posts:
        if not force_admit:
            ok, matched_author, _ = passes_kol_quality_filter(post, authors)
            if not ok:
                stats["skipped_noise"] += 1
                continue
        else:
            matched_author = _match_whitelist_author(post, authors)

        full_text = f"{post.title}\n{post.content}".strip()
        mentions = _extract_mentions_from_text_offline(db, full_text)

        if not mentions and default_symbol:
            sym = normalize_symbol(default_symbol)
            code = sym.split(".")[0]
            s_name = str(default_stock_name or code)
            if (code and code in full_text) or (s_name and s_name in full_text) or force_admit:
                mentions = [
                    {
                        "symbol": sym,
                        "name": s_name,
                        "stance": _infer_local_stance(full_text),
                        "logic": str(post.content or post.title)[:160],
                    }
                ]

        if not mentions:
            stats["skipped_noise"] += 1
            continue

        raw_author_name = str(post.author_name or "社区精华").strip()
        if matched_author is None and not is_system_aggregator_author(raw_author_name):
            matched_author = find_author_by_name_or_handle(
                db,
                raw_author_name,
                platform=post.source_platform,
                handle=post.author_handle,
            )
            if matched_author is None:
                plat = str(post.source_platform or "公开社区").strip() or "公开社区"
                matched_author = upsert_author(
                    db,
                    author_id=make_live_author_id(raw_author_name),
                    display_name=raw_author_name,
                    tier="B",
                    school_tag=f"{plat}实战博主",
                    platform_handles={plat: raw_author_name},
                    bio=(
                        f"活跃于{plat}的公开实盘复盘博主，"
                        "系统持续跟踪其近30日个股观点与盘后次日验真表现。"
                    ),
                    is_active=True,
                )
            elif not bool(matched_author.get("is_active", True)):
                update_author_tier_and_active(db, str(matched_author["author_id"]), is_active=True)
                matched_author["is_active"] = True
            authors.append(matched_author)

        author_id = str(matched_author["author_id"]) if matched_author else None
        author_name = str(matched_author["display_name"]) if matched_author else raw_author_name
        author_tier = str(matched_author["tier"]) if matched_author else "B"

        pub_ts = str(post.published_at or "").strip()
        pub_day = pub_ts[:10] if len(pub_ts) >= 10 else td_iso

        for m in mentions[:8]:
            sym = normalize_symbol(str(m["symbol"]))
            stock_name = str(m.get("name") or sym.split(".")[0])[:32]
            stance = _map_stance(str(m.get("stance") or "DIVERGE"))
            excerpt = str(m.get("logic") or post.content or post.title).strip()
            summary = f"{post.title}：{excerpt}" if (post.title and post.title not in excerpt) else excerpt
            summary_clean = summary[:180]
            key_levels = _extract_key_levels(f"{excerpt} {post.content}")

            if sym not in dossier_cache:
                try:
                    dossier_cache[sym] = get_stock_intel_dossier(db, sym)
                except Exception:
                    dossier_cache[sym] = {}
            dossier = dossier_cache[sym]

            price = _lookup_stock_price_on_or_near(db, sym, pub_day)
            if price <= 0 and pub_day == td_iso:
                price = safe_float(dossier.get("price"), 0.0)
            pct = safe_float(dossier.get("pct_chg"), 0.0)
            boards = int(dossier.get("boards") or 0)
            lhb_latest = (dossier.get("lhb") or {}).get("latest") or {}
            lhb_profile = str(lhb_latest.get("seat_profile") or "")
            anom_risk = str((dossier.get("anomaly") or {}).get("risk_level") or "SAFE")

            cross_grade, cross_note = evaluate_clip_mention(
                stance="WATCH" if stance == "DIVERGE" else stance,
                pct_chg=pct,
                boards=boards,
                vol_mult=1.5,
                crowding=_build_crowding_obj(dossier),
                lhb_profile=lhb_profile,
                anomaly_risk=anom_risk,
                meta_pct=0,
            )

            c_hash = compute_review_content_hash(
                source_platform=post.source_platform,
                author_name=author_name,
                symbol=sym,
                title_and_excerpt=f"{post.title} {excerpt}",
                trade_date=pub_day,
            )

            inserted = insert_review_if_new(
                db,
                {
                    "trade_date": pub_day,
                    "symbol": sym,
                    "stock_name": str(dossier.get("name") or stock_name)[:32],
                    "author_id": author_id,
                    "author_name": author_name,
                    "author_tier": author_tier,
                    "source_platform": post.source_platform,
                    "source_url": post.source_url,
                    "content_hash": c_hash,
                    "published_at": pub_ts or datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
                    "stance": stance,
                    "summary_text": summary_clean,
                    "key_levels_text": key_levels,
                    "raw_excerpt": str(post.content or "")[:600],
                    "is_ai_simulated": False,
                    "crosscheck_grade": cross_grade,
                    "crosscheck_note": cross_note,
                    "entry_close": price if price > 0 else None,
                    "outcome_status": "PENDING",
                },
            )
            if inserted:
                stats["saved_reviews"] += 1
            else:
                stats["deduped"] += 1

    return stats


def _collect_hot_target_stocks(
    db: DuckDBClient,
    *,
    max_symbols: int = 55,
    include_live_rankings: bool = False,
) -> list[tuple[str, str]]:
    """Gather high-priority stocks using separate OLAP & OLTP queries (never cross-layer join)."""
    targets: dict[str, str] = {}

    # 1. Hot ranks (OLAP)
    latest_hot = db.fetch_scalar("SELECT MAX(trade_date) FROM intel_hot_ranks")
    if latest_hot:
        for r in db.fetchall_dicts(
            "SELECT symbol, name FROM intel_hot_ranks WHERE trade_date = ? ORDER BY rank_num ASC LIMIT 15",
            [str(latest_hot)[:10]],
        ):
            sym = normalize_symbol(str(r.get("symbol") or ""))
            if sym and sym not in targets:
                targets[sym] = str(r.get("name") or sym.split(".")[0])

    # 2. Latest snapshot strong/active movers (OLAP)
    latest_snap = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if latest_snap:
        for r in db.fetchall_dicts(
            """
            SELECT symbol, name FROM screener_daily_snapshot
            WHERE trade_date = ? AND pct_chg >= 7.0
            ORDER BY amount_yi DESC LIMIT 12
            """,
            [str(latest_snap)[:10]],
        ):
            sym = normalize_symbol(str(r.get("symbol") or ""))
            if sym and sym not in targets:
                targets[sym] = str(r.get("name") or sym.split(".")[0])

    # 3. User watchlists & battle plans (OLTP — separate query)
    oltp_syms: list[str] = []
    for tbl in ("user_watchlists", "user_battle_plan_meta"):
        try:
            for r in db.fetchall_dicts(f"SELECT DISTINCT symbol FROM {tbl} LIMIT 15"):
                sym = normalize_symbol(str(r.get("symbol") or ""))
                if sym and sym not in targets and sym not in oltp_syms:
                    oltp_syms.append(sym)
        except Exception:
            continue

    if oltp_syms:
        placeholders = ", ".join("?" for _ in oltp_syms)
        dir_rows = db.fetchall_dicts(
            f"SELECT symbol, name FROM stock_directory WHERE UPPER(symbol) IN ({placeholders})",
            oltp_syms,
        )
        name_lookup = {str(r["symbol"]).upper(): str(r["name"]) for r in dir_rows}
        for sym in oltp_syms:
            if sym not in targets:
                targets[sym] = name_lookup.get(sym, sym.split(".")[0])

    # 4. External public live hot rankings (10jqka hourly hot + Taoguba 24h notice)
    if include_live_rankings and len(targets) < max_symbols:
        for sym, s_name in [*fetch_ths_hot_stocks(limit=35), *fetch_tgb_hot_stocks(limit=25)]:
            if sym and sym not in targets:
                targets[sym] = s_name
            if len(targets) >= max_symbols:
                break

    return list(targets.items())[: max(1, max_symbols)]


def sync_kol_public_reviews(
    db: DuckDBClient,
    *,
    max_symbols: int = 55,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Scheduled batch crawl across KOL author feeds + priority hot/watchlist stock pools."""
    from app.domains.kol.scorecard_service import backfill_kol_outcomes_and_scorecards

    ensure_seed_kol_authors(db)
    authors = list_authors(db, active_only=True)
    td_iso = _latest_db_trade_date(db, settings) or datetime.now(CN_TZ).date().isoformat()

    total_fetched = 0
    total_saved = 0
    total_noise = 0
    total_deduped = 0

    # A. Author feeds first (1 post can cover many stocks)
    author_posts = fetch_public_author_feed(authors, limit_per_source=40)
    if author_posts:
        st = ingest_kol_posts(db, author_posts, trade_date_iso=td_iso)
        total_fetched += st["fetched_posts"]
        total_saved += st["saved_reviews"]
        total_noise += st["skipped_noise"]
        total_deduped += st["deduped"]

    # B. Target stock pool pre-crawl
    targets = _collect_hot_target_stocks(
        db, max_symbols=max_symbols, include_live_rankings=True
    )
    for sym, name in targets:
        stock_posts = fetch_public_stock_posts(sym, name, limit_per_source=6)
        if not stock_posts:
            continue
        st = ingest_kol_posts(
            db,
            stock_posts,
            default_symbol=sym,
            default_stock_name=name,
            trade_date_iso=td_iso,
        )
        total_fetched += st["fetched_posts"]
        total_saved += st["saved_reviews"]
        total_noise += st["skipped_noise"]
        total_deduped += st["deduped"]

    backfill_summary = backfill_kol_outcomes_and_scorecards(db)

    return {
        "trade_date": td_iso,
        "target_symbols": len(targets),
        "fetched_posts": total_fetched,
        "saved_reviews": total_saved,
        "skipped_noise": total_noise,
        "deduped": total_deduped,
        "backfill": backfill_summary,
    }


async def publish_admin_public_clip(
    db: DuckDBClient,
    *,
    source_platform: str,
    author_name: str,
    title: str = "",
    raw_text: str,
    source_url: str = "",
    trade_date: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Admin bridge pushing curated paid/private notes into public `stock_kol_reviews`."""
    clean_text = str(raw_text or "").strip()
    if len(clean_text) < 4:
        raise ValueError("剪报正文过短，请先粘贴有效的观点内容。")

    td_iso = (trade_date or _latest_db_trade_date(db, settings) or datetime.now(CN_TZ).date().isoformat())[:10]
    llm_parsed, _ = await _call_multimodal_llm(clean_text, None, settings, db=db)
    mentions: list[dict[str, Any]] = []

    if llm_parsed and isinstance(llm_parsed.get("mentions"), list):
        for item in llm_parsed["mentions"]:
            if not isinstance(item, dict):
                continue
            resolved = _resolve_mention_symbol(db, str(item.get("name") or ""), str(item.get("code") or ""))
            if not resolved:
                continue
            sym, name = resolved
            mentions.append(
                {
                    "symbol": sym,
                    "name": name,
                    "stance": _map_stance(str(item.get("stance") or "DIVERGE")),
                    "logic": str(item.get("logic") or clean_text)[:180],
                }
            )

    offline = _extract_mentions_from_text_offline(db, f"{title}\n{clean_text}")
    seen_syms = {m["symbol"] for m in mentions}
    for item in offline:
        if item["symbol"] not in seen_syms:
            mentions.append(item)
            seen_syms.add(item["symbol"])

    if not mentions:
        raise ValueError("未能在文本中识别出 A 股标的，请补充股票简称或 6 位代码。")

    post = KolRawPost(
        source_platform=source_platform.strip() or "私域投研摘录",
        author_name=author_name.strip() or "特邀复盘博主",
        author_handle=author_name.strip(),
        title=title.strip() or "精选复盘观点",
        content=clean_text,
        source_url=source_url.strip(),
        published_at=f"{td_iso} {datetime.now(CN_TZ).strftime('%H:%M:%S')}",
        likes=99,
        replies=20,
        is_essence=True,
    )
    stats = ingest_kol_posts(db, [post], trade_date_iso=td_iso, force_admit=True)
    return {
        "published": True,
        "trade_date": td_iso,
        "mentions_found": len(mentions),
        "saved_reviews": stats["saved_reviews"],
        "deduped": stats["deduped"],
    }
