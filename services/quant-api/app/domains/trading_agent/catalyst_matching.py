"""Separate reported evidence from market-only drivers throughout the funnel."""

from __future__ import annotations

import re
import uuid
from datetime import UTC
from typing import Any, NamedTuple

from app.connectors.research_sources.base import RawIntelRecord, evaluate_materiality
from app.domains.cross_market.clocks import cn_time, observation_time
from app.domains.cross_market.subtheme_catalog import BY_CODE, display_text, match_codes
from app.domains.cross_market.us_trends import confirmed_themes
from app.domains.market import sessions
from app.domains.sector.super_sectors import normalize_theme_key
from app.domains.trading_agent.archive_reads import dated_public_items
from app.domains.trading_agent.mapper_service import (
    enrich_item_mappings,
    map_text_to_atlas_tracks,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol

from .catalyst_subjects import (
    directory,
    industry_report,
    industry_text,
    news_text,
    qualified_event,
    split_subjects,
    unconfirmed_claim,
)

Row = dict[str, Any]

_PUBLIC_CATALYST_KEYS = frozenset(
    (
        "catalyst_id",
        "run_id",
        "market",
        "trade_date",
        "title",
        "summary",
        "event_type",
        "direction",
        "atlas_track_key",
        "atlas_part_id",
        "strength",
        "themes",
        "candidate_symbols",
        "subtheme_codes",
        "evidence_item_ids",
        "score",
    )
)


def public_catalyst(row):
    return {key: value for key, value in row.items() if key in _PUBLIC_CATALYST_KEYS}


class QueryFocus(NamedTuple):
    symbols: set[str]
    tracks: set[str]


def query_focus(db: DuckDBClient, query: str) -> QueryFocus:
    symbols, _, tracks = enrich_item_mappings(db, query) if query.strip() else ([], [], [])
    return QueryFocus(set(symbols), {m["track_key"] for m in tracks})


def _infer_event_type(text: str, category: str) -> str:
    low = text.lower()
    if category == "LHB":
        return "龙虎榜席位"
    if category == "ANNOUNCEMENT" or any(k in text for k in ("中标", "重大合同", "业绩预增", "回购", "重组")):
        return "公告订单"
    if category == "OVERSEAS" or any(
        k in low for k in ("nvidia", "nvda", "tesla", "openai", "fed", "海外", "英伟达")
    ):
        return "海外映射"
    if any(k in text for k in ("国务院", "发改委", "工信部", "央行", "政策", "补贴")):
        return "政策催化"
    if any(k in text for k in ("涨价", "缺货", "停产", "提价")):
        return "涨价周期"
    if any(k in text for k in ("减持", "立案", "亏损", "警示函", "停牌")):
        return "利空排雷"
    return "主线题材"


def _articles(rec: RawIntelRecord, codes, names) -> list[Row]:
    domestic = rec.category != "OVERSEAS"
    subjects = split_subjects(rec, codes, names)

    def make_row(scope, syms, sub_codes, grounded, title=rec.title, summary=rec.summary):
        text = f"{title} {summary}"
        matches = map_text_to_atlas_tracks(text)
        track = matches[0]["track_key"] if matches else ""
        event = _infer_event_type(text, rec.category)
        isolated = (title, summary) != (rec.title, rec.summary)
        imp, _, direction = evaluate_materiality(
            title,
            summary,
            category=rec.category,
            source_tier=rec.source_tier,
            symbols=syms if domestic else [],
            atlas_tracks=([track] if track else [])
            if isolated
            else rec.atlas_tracks or ([track] if track else []),
        )
        if qualified_event(text) and direction != "BEAR":
            direction = "MIXED"
        # Preserve news prominence separately from eligibility to nominate a stock.
        bonus = {"公告订单": 14 if syms or rec.symbols else 8, "政策催化": 9, "涨价周期": 7, "龙虎榜席位": 6}
        score = 48 + round(max(0, imp - 30) * 0.30) + (bonus.get(event, 2) if domestic else 0)
        return {
            "title": display_text(title[:140]),
            "subtheme_codes": sub_codes,
            "grounded_themes": grounded,
            "catalyst_scope": scope,
            "summary": display_text(summary[:500] or title),
            "event_type": event,
            "direction": direction,
            "atlas_track_key": track,
            "atlas_part_id": matches[0]["part_id"] if matches else "",
            "themes": [
                *(t for t in rec.themes if not isolated or t in text),
                *(m["track_name"] for m in matches),
            ],
            "candidate_symbols": syms,
            "score": min(83, score),
            "domestic": domestic,
            "source": rec.source_name.strip(),
            "item": rec.item_id,
            "content": rec.content_hash,
        }

    if subjects:
        rows = []
        for sym, parts in subjects.items():
            if unconfirmed_claim(*parts):
                # Keep the entire qualification, including a denial in a later sentence.
                body = parts[1] if parts[0] in parts[1] else "。".join(parts)
                rows.append(make_row("MARKET", [], [], [], body, body))
            else:
                rows.append(make_row("ENTITY", [sym], [], [], *parts))
        return rows
    if subjects is not None:
        return [make_row("MARKET", [], [], [])]
    text = f"{news_text(rec.title)} {news_text(rec.summary)}"
    if not domestic:
        text = industry_text(text)
    explicit_subthemes = [c for c in match_codes(text) if c in BY_CODE]
    if not domestic and re.search(r"\b(?:servers?|datacenter rack)\b", text, re.I):
        if "SUB:AI_COMPUTE" not in explicit_subthemes:
            explicit_subthemes.append("SUB:AI_COMPUTE")
    grounded_themes = list(
        dict.fromkeys(t.strip() for t in rec.themes if t and t.strip() and t.strip() in text)
    )
    if domestic and (sector := industry_report(rec.title, rec.summary)):
        grounded_themes.append(sector)
    # A translated industry noun still requires the corresponding dated local membership.
    if not domestic and re.search(r"\b(?:humanoid robot[s]?|robotics)\b", text, re.I):
        grounded_themes.append("机器人")
    if explicit_subthemes or grounded_themes:
        return [
            make_row(
                "INDUSTRY",
                [],
                explicit_subthemes,
                grounded_themes,
                news_text(rec.title),
                news_text(rec.summary),
            )
        ]
    return [make_row("MARKET", [], [], [])]


def build_structured_catalysts(
    db: DuckDBClient,
    run_id: str,
    trade_date: str,
    raw_items: list[RawIntelRecord],
    *,
    query: str = "",
    max_catalysts: int = 8,
    cutoff_cn=None,
    focus: QueryFocus | None = None,
) -> list[Row]:
    """Count independent sources once. Never merge distinct companies or diffuse entity stories."""
    query_syms, tracks = focus or query_focus(db, query)
    groups: dict[tuple[str, object, bool], list[Row]] = {}
    seen = set()
    upper = observation_time(cutoff_cn)
    replay = cutoff_cn is not None and sessions.now_cn() > cn_time(cutoff_cn)
    archived = None
    directory_codes, names = directory(db)
    for rec in raw_items:
        if rec.source_tier != "INTERNAL" and cutoff_cn is not None:
            if rec.observed_utc is not None:
                seen_at = rec.observed_utc
                if not seen_at.tzinfo:
                    seen_at = seen_at.replace(tzinfo=UTC)
                if seen_at > upper:
                    continue
            elif replay:
                # Supplemental inputs have no provenance. Only use the actual archived body.
                if archived is None:
                    archived = {r.item_id: r for r in dated_public_items(db, trade_date, upper)}
                if rec.item_id not in archived:
                    continue
                rec = archived[rec.item_id]
        clock = rec.release_utc or (rec.published_at if rec.source_tier != "INTERNAL" else None)
        if clock:
            stamp = clock if clock.tzinfo else clock.replace(tzinfo=UTC)
            if stamp > upper or stamp.astimezone(sessions.CN).date().isoformat() > trade_date:
                continue
        if (
            not rec.item_id
            or not rec.trade_date
            or rec.trade_date[:10] > trade_date[:10]
            or not rec.title
            or rec.item_id in seen
        ):
            continue
        seen.add(rec.item_id)
        for article in _articles(rec, directory_codes, names):
            scope = article["catalyst_scope"]
            if scope == "ENTITY":
                key = article["candidate_symbols"][0]
            elif scope == "INDUSTRY":
                key = (
                    next(iter(article["subtheme_codes"]), "")
                    or next(iter(article["grounded_themes"]), "")
                    or article["atlas_track_key"]
                    or rec.item_id
                )
            else:
                # An internal index tag can retrieve background for a search.
                # It cannot nominate a stock or change the evidence score.
                if query_syms and rec.source_tier == "INTERNAL" and rec.category == "FLASH":
                    article["index_hit"] = any(normalize_symbol(s) in query_syms for s in rec.symbols)
                # Aggregate repeated coverage as background only, never as a stock nomination.
                key = (
                    (tuple(sorted(rec.symbols)), tuple(match_codes(article["title"])))
                    if (len(rec.symbols) > 1 and rec.category == "ANNOUNCEMENT")
                    else rec.item_id
                )
            groups.setdefault((scope, key, article["direction"] == "BEAR"), []).append(article)

    result = []
    confirmed = (
        confirmed_themes(db, trade_date, cutoff_cn)
        if any(not a["domestic"] for group in groups.values() for a in group)
        else set()
    )
    for group in groups.values():
        group.sort(key=lambda a: (a["domestic"], a["score"]), reverse=True)
        lead = group[0]
        scope = lead["catalyst_scope"]
        symbols = list(dict.fromkeys(s for a in group for s in a["candidate_symbols"]))
        if (
            (tracks or query_syms)
            and lead["atlas_track_key"] not in tracks
            and not query_syms.intersection(symbols)
            and not lead.get("index_hit")
        ):
            continue
        sources, contents = set(), set()
        for a in group:
            if a["source"] and a["source"] not in sources and a["content"] not in contents:
                sources.add(a["source"])
                contents.add(a["content"])
        bonus = (0, 3, 5)[min(2, max(0, len(sources) - 1))]
        codes = [code for code in lead["subtheme_codes"] if code in BY_CODE] if scope == "INDUSTRY" else []
        grounded = (
            list(dict.fromkeys(t for a in group for t in a["grounded_themes"])) if scope == "INDUSTRY" else []
        )
        supported = bool(
            codes and ((not lead["domestic"] and confirmed.intersection(codes)) or len(sources) >= 2)
        )
        cap = 88 if lead["domestic"] else (82 if supported else 65)
        score = min(cap, lead["score"] + bonus + (12 if supported else 0))
        result.append(
            {
                "catalyst_id": f"cat_{uuid.uuid4().hex[:12]}",
                "run_id": run_id,
                "market": "CN_A",
                "trade_date": trade_date,
                **{
                    k: lead[k]
                    for k in (
                        "title",
                        "summary",
                        "event_type",
                        "direction",
                        "atlas_track_key",
                        "atlas_part_id",
                    )
                },
                "strength": "HIGH" if score >= 74 else ("MEDIUM" if score >= 56 else "LOW"),
                "themes": list(
                    dict.fromkeys(display_text(t.strip()) for a in group for t in a["themes"] if t.strip())
                ),
                "candidate_symbols": symbols,
                "subtheme_codes": codes,
                "grounded_themes": grounded,
                "catalyst_scope": scope,
                "evidence_item_ids": [a["item"] for a in group],
                "score": score,
                "_domestic": lead["domestic"],
            }
        )
    result.sort(key=lambda c: (c["score"], c["_domestic"], len(c["candidate_symbols"])), reverse=True)
    for c in result:
        del c["_domestic"]
    return result[:max_catalysts]


def _themes(ctx: Row) -> tuple[set[str], set[str]]:
    labels = [ctx["industry"], ctx["resonance_sector"], *ctx["concepts"]]
    themes = {normalize_theme_key(t) for t in labels if t and t not in ("其他", "A股个股", "未知")}
    tracks = {m["track_key"] for m in map_text_to_atlas_tracks(" ".join(sorted(themes)))}
    return themes, tracks


def _match(ctx: Row, catalysts: list[Row], themes: set[str]) -> Row | None:
    direct = [c for c in catalysts if ctx["symbol"] in (c.get("candidate_symbols") or ())]
    if direct:
        # Direct entity evidence always outranks indirect industry stories; own BEAR still overrides own BULL.
        return max(direct, key=lambda c: (c["direction"] == "BEAR", c["score"]))

    industry_cats = [
        c
        for c in catalysts
        if not c.get("candidate_symbols") and c.get("catalyst_scope", "INDUSTRY") == "INDUSTRY"
    ]
    sub_hits = [
        c
        for c in industry_cats
        if set(ctx.get("subtheme_codes") or ()).intersection(c.get("subtheme_codes") or ())
    ]
    if sub_hits:
        return max(sub_hits, key=lambda c: (c["direction"] == "BEAR", c["score"]))

    theme_hits = [
        c
        for c in industry_cats
        if any(normalize_theme_key(t) in themes for t in (c.get("grounded_themes") or ()))
    ]
    if theme_hits:
        return max(theme_hits, key=lambda c: (c["direction"] == "BEAR", c["score"]))
    return None


def match_candidates(
    candidates: list[Row],
    catalysts: list[Row],
    *,
    run_id: str,
    trade_date: str,
    focus: QueryFocus | None = None,
) -> list[tuple[Row, Row]]:
    """Never reuse a market-only bucket as independent evidence for another name."""
    pairs = []
    buckets: dict[tuple[str, tuple[str, ...]], Row] = {}
    for ctx in candidates:
        if focus and focus.symbols and ctx["symbol"] not in focus.symbols:
            continue
        themes, tracks = _themes(ctx)
        cat = _match(ctx, catalysts, themes)
        ctx["has_catalyst_resonance"] = cat is not None
        if cat is None:
            if not ctx["is_market_strong"]:
                continue
            if focus and not focus.symbols and focus.tracks and tracks.isdisjoint(focus.tracks):
                continue
            sector = ctx["resonance_sector"] or ctx["industry"] or "个股强势"
            # Existing market-only selections may link a sector headline for reference.
            # Never count it as resonance, pass its direction, or use it to expand the pool.
            background = tuple(
                item
                for c in catalysts
                if c.get("catalyst_scope") == "MARKET"
                and any(
                    normalize_theme_key(t) in themes and c["title"] == t + suffix
                    for t in c["themes"]
                    for suffix in ("扩产", "走强", "回暖", "承压")
                )
                for item in c["evidence_item_ids"]
            )
            key = sector, background
            if key not in buckets:
                buckets[key] = {
                    "catalyst_id": f"cat_{uuid.uuid4().hex[:12]}",
                    "run_id": run_id,
                    "market": "CN_A",
                    "trade_date": trade_date,
                    "title": f"盘面主线驱动 · {sector}",
                    "event_type": "盘面主线驱动",
                    "strength": "MEDIUM",
                    "score": 56,
                    "direction": "BULL",
                    "summary": "依据当日盘面筛选，暂未匹配到独立消息催化。",
                    "themes": [sector] if sector != "个股强势" else [],
                    "atlas_track_key": "",
                    "atlas_part_id": "",
                    "evidence_item_ids": list(background),
                    "candidate_symbols": [],
                }
            cat = buckets[key]
        pairs.append((ctx, cat))
    return pairs
