"""4-Stage Hybrid Stock-Picking & Judgment Funnel fused with Layer-1 Hard-Risk Gate.

Stage 1: Deduplicated L1/L2/L3 intel collection (via collector_service)
Stage 2: Catalyst extraction & Atlas 20-track + Stock Dictionary mapping
Stage 3: Deterministic Quant & Risk Verification (K-line, MA, chip peak, LHB, crowding,
         10D/30D anomaly redline, 688/300 non-metaphysics guard, ARB_01~05 gate)
Stage 4: Evidence-chain bull/bear synthesis via fast/reasoning LLM (with Engine B fallback)
         Strict invariant: LLM can NEVER bypass Layer-1 hard vetoes or invent fake prices/codes.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, date, datetime
from typing import Any

import httpx  # noqa: F401 - preserved for test monkeypatching of funnel_engine.httpx.AsyncClient

from app.config import Settings
from app.connectors.research_sources.base import RawIntelRecord, evaluate_materiality
from app.domains.copilot.llm_gateway import (
    call_openai_chat_metered,
    pop_last_llm_usage,
    reset_last_llm_usage,
)
from app.domains.copilot.metering import is_current_request_llm_allowed, should_degrade_llm_for_budget
from app.domains.market.emotion_cycle import EMOTION_CAP_MAP, EMOTION_LABEL_MAP
from app.domains.market.emotion_service import get_latest_market_emotion
from app.domains.market.pulse_fields import observed
from app.domains.trading_agent.candidate_review import _evaluate_candidate_quant
from app.domains.trading_agent.mapper_service import enrich_item_mappings, map_text_to_atlas_tracks
from app.domains.trading_agent.personas_loader import (
    evaluate_hard_risk_gate,
    normalize_emotion_stage,
    normalize_index_regime,
)
from app.services.hotmoney_review_service import get_hotmoney_panoramic_review
from app.services.llm_config_service import resolve_llm_route_chain
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient


def get_current_market_gate(
    db: DuckDBClient,
    *,
    trade_date: str | None = None,
    capital_tier: str = "MID",
    max_single_pos_pct: float = 25.0,
) -> dict[str, Any]:
    """Compute today's deterministic Layer-1 Market Regime & Arbitration Gate snapshot."""
    daily = get_latest_market_emotion(db, trade_date=trade_date)
    day = str(daily.get("trade_date") or trade_date or "")[:10]
    key = daily.get("emotion_stage")
    score = daily.get("emotion_score")
    zt, dt, broken = daily.get("zt_cnt"), daily.get("dt_cnt"), daily.get("break_rate")
    if key not in EMOTION_LABEL_MAP:
        # A connected review can have a dated observation before the daily file.
        # Refuse a fallback from any other session, even the closest prior one.
        try:
            report = get_hotmoney_panoramic_review(db, trade_date=day or None)
        except Exception:
            report = {}
        report_date = str(report.get("trade_date") or "")[:10]
        header = (report.get("emotion_header") or {}) if report_date and (not day or day == report_date) else {}
        if header.get("stage_key") in EMOTION_LABEL_MAP:
            day, key = report_date, header["stage_key"]
            score = header.get("temperature")
            metrics = header.get("pulse_metrics") or {}
            zt = observed(metrics.get("zt_count"), zt)
            dt = observed(metrics.get("dt_count"), dt)
            broken = observed(metrics.get("break_rate_pct"), broken)

    known = key in EMOTION_LABEL_MAP
    label = EMOTION_LABEL_MAP.get(key, "待补")
    mode = normalize_emotion_stage(label) if known else "待核验"
    index = {"BULL": "双指数多头", "BEAR": "单边熊市破位", "NEUTRAL": "震荡分化"}.get(daily.get("index_regime"))
    if not index and daily.get("sh_pct") is not None and daily.get("cy_pct") is not None:
        index = normalize_index_regime(sh_pct=daily["sh_pct"], cy_pct=daily["cy_pct"])
    gate = evaluate_hard_risk_gate(
        emotion_stage=mode, index_regime=index or "指数待确认",
        capital_tier=capital_tier, max_single_pos_pct=max_single_pos_pct,
    )
    reference = EMOTION_CAP_MAP.get(key)
    cap = min(gate["position_cap_pct"], reference) if known else 0
    return {
        **gate, "market_stage": label, "market_temp": score, "market_cap_pct": reference,
        "market_known": known, "trade_date": day, "zt_cnt": zt, "dt_cnt": dt,
        "break_rate": round(broken, 1) if broken is not None else None,
        "position_cap_pct": cap, "single_pos_cap_pct": min(gate["single_pos_cap_pct"], cap),
        "allow_new_buy": gate["allow_new_buy"] and cap > 0,
    }


def _infer_event_type(text: str, category: str) -> str:
    low = text.lower()
    if category == "ANNOUNCEMENT" or any(k in text for k in ("中标", "重大合同", "业绩预增", "回购", "重组")):
        return "公告订单"
    if category == "OVERSEAS" or any(k in low for k in ("nvidia", "nvda", "tesla", "openai", "fed", "海外", "英伟达")):
        return "海外映射"
    if any(k in text for k in ("国务院", "发改委", "工信部", "央行", "政策", "补贴")):
        return "政策催化"
    if any(k in text for k in ("涨价", "缺货", "停产", "提价")):
        return "涨价周期"
    if any(k in text for k in ("减持", "立案", "亏损", "警示函", "停牌")):
        return "利空排雷"
    return "主线题材"


def build_structured_catalysts(
    db: DuckDBClient,
    run_id: str,
    trade_date: str,
    raw_items: list[RawIntelRecord],
    *,
    query: str = "",
    max_catalysts: int = 6,
) -> list[dict[str, Any]]:
    """Stage 2: Cluster raw intel items into structured catalysts with Atlas track/part anchors."""
    buckets: dict[str, dict[str, Any]] = {}

    for rec in raw_items[:45]:
        if not rec.item_id or not rec.trade_date or rec.trade_date[:10] > trade_date[:10]:
            continue
        atlas_matches = map_text_to_atlas_tracks(f"{rec.title} {rec.summary}")
        track_key = str(atlas_matches[0]["track_key"]) if atlas_matches else ""
        part_id = str(atlas_matches[0]["part_id"]) if atlas_matches else ""
        theme_key = track_key or (rec.themes[0] if rec.themes else rec.item_id)
        is_domestic = rec.category != "OVERSEAS"
        score_syms = [] if not is_domestic else rec.symbols
        imp, _, direction = evaluate_materiality(
            rec.title,
            rec.summary,
            category=rec.category,
            source_tier=rec.source_tier,
            symbols=score_syms,
            atlas_tracks=rec.atlas_tracks,
        )
        if not is_domestic:
            imp = min(imp, 70)

        if theme_key not in buckets:
            buckets[theme_key] = {
                "catalyst_id": f"cat_{uuid.uuid4().hex[:12]}",
                "run_id": run_id,
                "market": "CN_A",
                "trade_date": trade_date,
                "title": rec.title[:140],
                "event_type": _infer_event_type(f"{rec.title} {rec.summary}", rec.category),
                "strength": "HIGH" if imp >= 70 else ("MEDIUM" if imp >= 48 else "LOW"),
                "direction": direction,
                "summary": rec.summary[:500] or rec.title,
                "themes": list(rec.themes),
                "atlas_track_key": track_key,
                "atlas_part_id": part_id,
                "evidence_item_ids": [rec.item_id],
                "candidate_symbols": list(rec.symbols),
                "score": imp,
                "_has_domestic": is_domestic,
            }
        else:
            b = buckets[theme_key]
            # Upgrade overseas-only headline to domestic Chinese catalyst when one joins the bucket
            if is_domestic and not b.get("_has_domestic"):
                b["title"] = rec.title[:140]
                b["summary"] = rec.summary[:500] or rec.title
                b["event_type"] = _infer_event_type(f"{rec.title} {rec.summary}", rec.category)
                b["direction"]=direction
                b["_has_domestic"] = True
            if rec.item_id not in b["evidence_item_ids"]:
                b["evidence_item_ids"].append(rec.item_id)
            for s in rec.symbols:
                if s not in b["candidate_symbols"]:
                    b["candidate_symbols"].append(s)
            for t in rec.themes:
                if t not in b["themes"]:
                    b["themes"].append(t)
            cap = 95 if b.get("_has_domestic") else 74
            b["score"] = min(cap, max(b["score"], imp) + 5)
            if b["score"] >= 70:
                b["strength"] = "HIGH"

    # A question may narrow the search. It cannot create a bullish headline,
    # add a ticker to unrelated evidence or raise the materiality of a report.
    if query.strip():
        q_syms, _, q_atlas = enrich_item_mappings(db, query, "")
        tracks={m["track_key"] for m in q_atlas}
        if tracks or q_syms:
            buckets={k:b for k,b in buckets.items() if b["atlas_track_key"] in tracks
                     or set(q_syms).intersection(b["candidate_symbols"])}

    catalysts = sorted(
        buckets.values(),
        key=lambda x: (
            -(1 if x.get("_has_domestic", True) else 0),
            -int(x["score"]),
            -len(x["candidate_symbols"]),
        ),
    )
    for c in catalysts:
        c.pop("_has_domestic", None)
    return catalysts[:max_catalysts]


async def _optional_llm_refine_picks(
    db: DuckDBClient,
    picks: list[dict[str, Any]],
    catalysts: list[dict[str, Any]],
    market_gate: dict[str, Any],
    *,
    tier: str = "reasoning",
    user_id: str | None = None,
    settings: Settings | None = None,
) -> tuple[str, str, str | None, str | None]:
    """Stage 4: Structured fact-grounded LLM reasoning (honest fallback, never overrides hard vetoes)."""
    chain = resolve_llm_route_chain(tier, settings=settings, db=db)
    base_url, model, api_key = chain[0]
    if not api_key or not picks:
        return "量化规则视图", "ENGINE_B", None, None

    if user_id:
        if not is_current_request_llm_allowed():
            return "量化规则视图", "ENGINE_B", None, None
    else:
        degraded, _ = should_degrade_llm_for_budget(
            db, plan_code="vip", is_background=True, settings=settings
        )
        if degraded:
            return "量化规则视图", "ENGINE_B", None, None

    compact_picks = [
        {
            "symbol": p["symbol"],
            "name": p["name"],
            "grade": p["grade"],
            "has_hard_veto": p["_has_hard_veto"],
            "facts": p["quant_facts"],
            "levels": {
                "strike_low": p.get("strike_low"),
                "strike_high": p.get("strike_high"),
                "stop_price": p.get("stop_price"),
                "target_price": p.get("target_price"),
            },
            "risk_triggers": p["risk_counterpoints"][:2],
        }
        for p in picks[:6]
    ]
    compact_cats = [{"title": c["title"], "type": c["event_type"], "strength": c["strength"]} for c in catalysts[:4]]

    sys_prompt = (
        "你是A股实战情报研判与风控主裁。必须严格基于提供的结构化行情/龙虎榜/拥挤度/异动红线事实直接推理，"
        "用纯股民中文写出各标的明确结论（必须含做多理由/触发价位区间/失效止损条件/反方唱空理由），严禁空话套话，"
        "严禁编造价格或代码，严禁把 has_hard_veto=true 的标的改判为 S 或 A。只输出 JSON："
        '{"brief_title":"...","brief_summary":"...","refinements":[{"symbol":"...","summary":"...","extra_risk":"..."}]}'
    )
    user_prompt = json.dumps(
        {
            "market_gate": {
                "emotion_stage": market_gate["emotion_stage"],
                "index_regime": market_gate["index_regime"],
                "position_cap_pct": market_gate["position_cap_pct"],
                "hard_vetoes": market_gate.get("hard_vetoes") or [],
            },
            "catalysts": compact_cats,
            "picks": compact_picks,
        },
        ensure_ascii=False,
    )

    raw_text, p_tok, c_tok = await call_openai_chat_metered(
        base_url=base_url,
        model=model,
        api_key=api_key,
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.25,
        timeout=20.0,
        bypass_request_guard=(user_id is None),
        fallback_routes=chain[1:],
    )
    if not raw_text:
        return "量化规则视图", "ENGINE_B", None, None

    clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip())
    m = re.search(r"\{[\s\S]*\}", clean)
    if not m:
        return "量化规则视图", "ENGINE_B", None, None
    try:
        parsed = json.loads(m.group(0))
    except Exception:
        return "量化规则视图", "ENGINE_B", None, None

    by_sym = {p["symbol"]: p for p in picks}
    applied_cnt = 0
    for ref in parsed.get("refinements") or []:
        if not isinstance(ref, dict):
            continue
        sym = normalize_symbol(str(ref.get("symbol") or ""))
        target = by_sym.get(sym)
        if not target:
            continue
        new_sum = str(ref.get("summary") or "").strip()
        if new_sum:
            target["conviction_summary"] = new_sum[:580]
            applied_cnt += 1
        extra_risk = str(ref.get("extra_risk") or "").strip()
        if extra_risk and extra_risk not in target["risk_counterpoints"]:
            target["risk_counterpoints"].insert(0, extra_risk[:200])
            applied_cnt += 1

    llm_title = str(parsed.get("brief_title") or "").strip()[:120] or None
    llm_summary = str(parsed.get("brief_summary") or "").strip()[:600] or None
    if applied_cnt == 0 and not llm_summary:
        return "量化规则视图", "ENGINE_B", None, None

    return f"大模型证据链研判({model})", tier.upper(), llm_title, llm_summary


async def run_hybrid_funnel(
    db: DuckDBClient,
    *,
    run_id: str,
    trade_date: str,
    raw_items: list[RawIntelRecord],
    style_mode: str = "short_mainline",
    query: str = "",
    capital_tier: str = "MID",
    max_picks: int = 8,
    model_tier: str = "reasoning",
    owner_user_id: str = "",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Execute full 4-stage hybrid funnel and persist `intel_agent_catalysts` + `intel_agent_picks`."""
    market_gate = get_current_market_gate(db, trade_date=trade_date, capital_tier=capital_tier)
    catalysts = build_structured_catalysts(db, run_id, trade_date, raw_items, query=query)

    # Candidate selection requires a link to a collected item.
    cand_pairs: list[tuple[str, dict[str, Any]]] = []
    seen_syms: set[str] = set()
    for cat in catalysts:
        for sym in cat.get("candidate_symbols") or []:
            norm = normalize_symbol(sym)
            if norm and norm not in seen_syms:
                seen_syms.add(norm)
                cand_pairs.append((norm, cat))

    picks: list[dict[str, Any]] = []
    for sym, cat in cand_pairs[:18]:
        evaluated = _evaluate_candidate_quant(
            db,
            sym,
            cat,
            style_mode=style_mode,
            market_gate=market_gate,
            trade_date=trade_date,
        )
        if evaluated is not None:
            picks.append(evaluated)

    grade_order = {"S": 0, "A": 1, "B": 2, "AVOID": 3}
    picks.sort(key=lambda p: (grade_order.get(p["grade"], 9), -float(p["composite_score"])))
    picks = picks[:max_picks]

    reset_last_llm_usage()
    engine_mode, resolved_tier, llm_title, llm_summary = await _optional_llm_refine_picks(
        db,
        picks,
        catalysts,
        market_gate,
        tier=model_tier,
        user_id=owner_user_id or None,
        settings=settings,
    )
    p_tok, c_tok = pop_last_llm_usage()
    model_name = (
        engine_mode[len("大模型证据链研判(") : -1]
        if engine_mode.startswith("大模型证据链研判(") and engine_mode.endswith(")")
        else ""
    )

    # Persist catalysts & picks
    now = datetime.now(UTC).replace(tzinfo=None)
    try:
        td_obj = date.fromisoformat(trade_date[:10])
    except ValueError:
        td_obj = now.date()

    if catalysts:
        db.executemany(
            """
            INSERT OR REPLACE INTO intel_agent_catalysts (
                catalyst_id, run_id, market, trade_date, title, event_type, strength,
                direction, summary, themes_json, atlas_track_key, atlas_part_id,
                evidence_item_ids_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    c["catalyst_id"],
                    run_id,
                    "CN_A",
                    td_obj,
                    c["title"][:160],
                    c["event_type"][:24],
                    c["strength"][:16],
                    c["direction"][:16],
                    c["summary"][:980],
                    json.dumps(c["themes"], ensure_ascii=False),
                    c["atlas_track_key"][:48],
                    c["atlas_part_id"][:48],
                    json.dumps(c["evidence_item_ids"], ensure_ascii=False),
                    now,
                )
                for c in catalysts
            ],
        )

    if picks:
        db.executemany(
            """
            INSERT OR REPLACE INTO intel_agent_picks (
                pick_id, run_id, catalyst_id, market, trade_date, symbol, name, industry,
                style_mode, grade, composite_score, quant_score, catalyst_score,
                conviction_summary, bull_points_json, risk_counterpoints_json, quant_facts_json,
                strike_low, strike_high, stop_price, target_price, rr_ratio,
                atlas_track_key, atlas_part_id, arbitration_rule_id, auto_sync_eligible, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    p["pick_id"],
                    run_id,
                    p["catalyst_id"],
                    p["market"],
                    td_obj,
                    p["symbol"],
                    p["name"],
                    p["industry"],
                    p["style_mode"],
                    p["grade"],
                    p["composite_score"],
                    p["quant_score"],
                    p["catalyst_score"],
                    p["conviction_summary"],
                    json.dumps(p["bull_points"], ensure_ascii=False),
                    json.dumps(p["risk_counterpoints"], ensure_ascii=False),
                    json.dumps(p["quant_facts"], ensure_ascii=False),
                    p["strike_low"],
                    p["strike_high"],
                    p["stop_price"],
                    p["target_price"],
                    p["rr_ratio"],
                    p["atlas_track_key"],
                    p["atlas_part_id"],
                    p["arbitration_rule_id"],
                    bool(p["auto_sync_eligible"]),
                    now,
                )
                for p in picks
            ],
        )

    for p in picks:
        p.pop("_has_hard_veto", None)

    s_cnt = sum(1 for p in picks if p["grade"] == "S")
    a_cnt = sum(1 for p in picks if p["grade"] == "A")
    avoid_cnt = sum(1 for p in picks if p["grade"] == "AVOID")
    top_cat = catalysts[0]["title"] if catalysts else "全市场主线跟踪"
    brief_title = llm_title or f"{trade_date} 情报研判 · {top_cat[:28]}"
    brief_summary = llm_summary or (
        f"当日天时定调「{market_gate['emotion_stage']}」（{market_gate['index_regime']}，仓位硬顶 {market_gate['position_cap_pct']}%）。"
        f"共提炼 {len(catalysts)} 条主线催化，核验输出 S级 {s_cnt} 只、A级 {a_cnt} 只、排雷回避 {avoid_cnt} 只。"
    )

    return {
        "market_gate": market_gate,
        "catalysts": catalysts,
        "picks": picks,
        "engine_mode": engine_mode,
        "model_tier": resolved_tier,
        "model_name": model_name,
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
        "brief_title": brief_title,
        "brief_summary": brief_summary,
    }
