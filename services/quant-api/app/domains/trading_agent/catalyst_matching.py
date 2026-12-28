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
    _CODE_RE,
    _get_directory_index,
    enrich_item_mappings,
    map_text_to_atlas_tracks,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol

Row = dict[str, Any]

_COMPARE_CUES = (
    "对比", "相比", "相较", "较", "对标", "不及", "优于", "高于", "低于", "不同于", "而非", "而不是", "类似", "参考", "反观",
)
_UNIT_AFTER_CODE = frozenset("年月日元万亿股手吨台套件名人次%倍点")
_COMPANY_HEADLINE_RE = re.compile(
    r"^\s*[\u4e00-\u9fffA-Za-z]{2,8}(?:股份|科技|集团|有限|实业|电子|软件|生物|医药|材料|能源|控股|银行|证券|重工|电气|通信|汽车|传媒|化工|矿业|铜业)[:：\s（(]"
)
_ENTITY_STORY_CUES = (
    "公司公告", "个股研报", "首次覆盖", "目标价", "维持买入", "维持增持", "股东减持", "拟减持", "被立案", "收到警示函",
)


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


def _is_comparison(text: str, start: int) -> bool:
    prefix = text[max(0, start - 8) : start]
    return any(cue in prefix for cue in _COMPARE_CUES)


def _is_unit_number(text: str, start: int, end: int) -> bool:
    if end < len(text) and text[end] in _UNIT_AFTER_CODE:
        before = text[max(0, start - 4) : start]
        if not any(ch in before for ch in ("(", "（", "代码", "股票", ".")):
            return True
    return False


def _scan_text_symbols(
    text: str, code_map: dict[str, str], name_pairs: list[tuple[str, str]], *, allow_compare: bool
) -> list[str]:
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for m in _CODE_RE.finditer(text):
        if _is_unit_number(text, m.start(), m.end()):
            continue
        if not allow_compare and _is_comparison(text, m.start()):
            continue
        sym = code_map.get(m.group(1))
        if sym and sym not in seen:
            seen.add(sym)
            found.append(sym)
    for nm, sym in name_pairs:
        idx = text.find(nm)
        while idx != -1:
            if allow_compare or not _is_comparison(text, idx):
                if sym not in seen:
                    seen.add(sym)
                    found.append(sym)
                break
            idx = text.find(nm, idx + len(nm))
    return found


def _resolve_subjects(
    rec: RawIntelRecord, code_map: dict[str, str], name_pairs: list[tuple[str, str]], sym_to_name: dict[str, str]
) -> tuple[list[str], bool]:
    title = rec.title or ""
    summary = rec.summary or ""
    title_syms = _scan_text_symbols(title, code_map, name_pairs, allow_compare=False)
    body_syms = _scan_text_symbols(summary, code_map, name_pairs, allow_compare=False)
    text_syms = list(dict.fromkeys([*title_syms, *body_syms]))
    src_syms = list(dict.fromkeys(s for raw in rec.symbols if (s := normalize_symbol(raw))))
    has_company_cue = (
        rec.category == "LHB"
        or bool(_COMPANY_HEADLINE_RE.search(title))
        or any(cue in f"{title} {summary}" for cue in _ENTITY_STORY_CUES)
    )
    if rec.category == "OVERSEAS":
        return [], False
    if title_syms:
        if len(title_syms) == 1 and has_company_cue:
            return title_syms, True
        return text_syms, True
    if body_syms:
        return body_syms, True
    if src_syms:
        # Industry flash items with multiple mapped symbols but zero company mentions in text
        # are industry-wide stories, not exclusive single-company announcements.
        if rec.category not in ("ANNOUNCEMENT", "LHB") and not has_company_cue and len(src_syms) >= 2:
            return [], False
        # Reject source tags when the headline explicitly names another company.
        if _COMPANY_HEADLINE_RE.search(title):
            filtered = [s for s in src_syms if not sym_to_name.get(s) or sym_to_name[s] in f"{title} {summary}"]
            return filtered, True
        return src_syms, True
    return [], has_company_cue


def _articles(
    rec: RawIntelRecord, code_map: dict[str, str], name_pairs: list[tuple[str, str]], sym_to_name: dict[str, str]
) -> list[Row]:
    text = f"{rec.title} {rec.summary}"
    matches = map_text_to_atlas_tracks(text)
    track = matches[0]["track_key"] if matches else next(iter(rec.atlas_tracks), "")
    domestic = rec.category != "OVERSEAS"
    subjects, has_company_cue = _resolve_subjects(rec, code_map, name_pairs, sym_to_name)
    event = _infer_event_type(text, rec.category)

    def make_row(scope: str, syms: list[str], sub_codes: list[str], grounded: list[str]) -> Row:
        imp, _, direction = evaluate_materiality(
            rec.title,
            rec.summary,
            category=rec.category,
            source_tier=rec.source_tier,
            symbols=syms if domestic else [],
            atlas_tracks=rec.atlas_tracks or ([track] if track else []),
        )
        bonus = {"公告订单": 14 if syms else 8, "政策催化": 9, "涨价周期": 7, "龙虎榜席位": 6}
        score = 48 + round(max(0, imp - 30) * 0.30) + (bonus.get(event, 2) if domestic else 0)
        return {
            "title": display_text(rec.title[:140]),
            "subtheme_codes": sub_codes,
            "grounded_themes": grounded,
            "catalyst_scope": scope,
            "summary": display_text(rec.summary[:500] or rec.title),
            "event_type": event,
            "direction": direction,
            "atlas_track_key": track,
            "atlas_part_id": matches[0]["part_id"] if matches else "",
            "themes": [*rec.themes, *(m["track_name"] for m in matches)],
            "candidate_symbols": syms,
            "score": min(83, score),
            "domestic": domestic,
            "source": rec.source_name.strip(),
            "item": rec.item_id,
            "content": rec.content_hash,
        }

    if 1 <= len(subjects) <= 3:
        # Split multi-entity stories per company so distinct firms never merge into one catalyst.
        return [make_row("ENTITY", [sym], [], []) for sym in subjects]
    if len(subjects) > 3 or has_company_cue:
        return [make_row("MARKET", [], [], [])]

    explicit_subthemes = [c for c in match_codes(text) if c in BY_CODE]
    grounded_themes = list(dict.fromkeys(t.strip() for t in rec.themes if t and t.strip() and t.strip() in text))
    overseas_track = track if (not domestic and track) else ""
    if explicit_subthemes or grounded_themes or overseas_track:
        return [make_row("INDUSTRY", [], explicit_subthemes, grounded_themes)]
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
    groups: dict[tuple[str, str, bool], list[Row]] = {}
    seen = set()
    upper = observation_time(cutoff_cn)
    replay = cutoff_cn is not None and sessions.now_cn() > cn_time(cutoff_cn)
    archived = None
    code_map, name_pairs = _get_directory_index(db)
    sym_to_name = {sym: nm for nm, sym in name_pairs}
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
        for article in _articles(rec, code_map, name_pairs, sym_to_name):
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
                key = rec.item_id
            groups.setdefault((scope, key, article["direction"] == "BEAR"), []).append(article)

    query_syms, tracks = focus or query_focus(db, query)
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


def _match(ctx: Row, catalysts: list[Row], themes: set[str], tracks: set[str]) -> Row | None:
    direct = [c for c in catalysts if ctx["symbol"] in (c.get("candidate_symbols") or ())]
    if direct:
        # Direct entity evidence always outranks indirect industry stories; own BEAR still overrides own BULL.
        return max(direct, key=lambda c: (c["direction"] == "BEAR", c["score"]))

    industry_cats = [
        c
        for c in catalysts
        if not c.get("candidate_symbols")
        and c.get("catalyst_scope", "INDUSTRY") == "INDUSTRY"
    ]
    sub_hits = [
        c for c in industry_cats if set(ctx.get("subtheme_codes") or ()).intersection(c.get("subtheme_codes") or ())
    ]
    if sub_hits:
        return max(sub_hits, key=lambda c: (c["direction"] == "BEAR", c["score"]))

    theme_hits = [
        c
        for c in industry_cats
        if (c.get("event_type") == "海外映射" and c.get("atlas_track_key") and c["atlas_track_key"] in tracks)
        or any(normalize_theme_key(t) in themes for t in (c.get("grounded_themes") or ()))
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
    buckets: dict[str, Row] = {}
    for ctx in candidates:
        if focus and focus.symbols and ctx["symbol"] not in focus.symbols:
            continue
        themes, tracks = _themes(ctx)
        cat = _match(ctx, catalysts, themes, tracks)
        ctx["has_catalyst_resonance"] = cat is not None
        if cat is None:
            if not ctx["is_market_strong"]:
                continue
            if focus and not focus.symbols and focus.tracks and tracks.isdisjoint(focus.tracks):
                continue
            sector = ctx["resonance_sector"] or ctx["industry"] or "个股强势"
            if sector not in buckets:
                buckets[sector] = {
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
                    "evidence_item_ids": [],
                    "candidate_symbols": [],
                }
            cat = buckets[sector]
        pairs.append((ctx, cat))
    return pairs
