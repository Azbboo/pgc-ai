"""4-Stage Hybrid Stock-Picking & Judgment Funnel fused with Layer-1 Hard-Risk Gate.

Stage 1: Deduplicated L1/L2/L3 intel collection (via collector_service)
Stage 2: Catalyst extraction & Atlas 20-track + Stock Dictionary mapping
Stage 3: Deterministic Quant & Risk Verification (K-line, MA, chip peak, LHB, crowding,
         10D/30D anomaly redline, 688/300 non-metaphysics guard, ARB_01~05 gate)
Stage 4: Evidence-chain bull/bear synthesis via fast/reasoning LLM (with Engine B fallback)
         Strict invariant: LLM can NEVER bypass Layer-1 hard vetoes or invent fake prices/codes.
"""

from __future__ import annotations

import inspect
import json
import uuid
from datetime import UTC, date, datetime
from typing import Any

import httpx  # noqa: F401 - preserved for test monkeypatching of funnel_engine.httpx.AsyncClient

from app.config import Settings
from app.connectors.research_sources.base import RawIntelRecord
from app.domains.copilot.llm_gateway import (
    pop_last_llm_usage,
    reset_last_llm_usage,
)
from app.domains.cross_market.clocks import observation_time
from app.domains.market import sessions
from app.domains.market.emotion_cycle import EMOTION_CAP_MAP, EMOTION_LABEL_MAP
from app.domains.market.emotion_service import get_latest_market_emotion
from app.domains.market.pulse_fields import observed
from app.domains.trading_agent.brief_synthesizer import title_for
from app.domains.trading_agent.candidate_review import _evaluate_candidate_quant
from app.domains.trading_agent.catalyst_matching import (
    build_structured_catalysts,
    match_candidates,
    public_catalyst,
    query_focus,
)
from app.domains.trading_agent.funnel_synthesis import _optional_llm_refine_picks, enrich_picks
from app.domains.trading_agent.market_candidates import build_market_candidates
from app.domains.trading_agent.personas_loader import (
    evaluate_hard_risk_gate,
    normalize_emotion_stage,
    normalize_index_regime,
)
from app.domains.trading_agent.pick_ranking import select_balanced_picks
from app.services.hotmoney_review_service import get_hotmoney_panoramic_review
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
        emotion_stage=mode,
        index_regime=index or "指数待确认",
        capital_tier=capital_tier,
        max_single_pos_pct=max_single_pos_pct,
    )
    reference = EMOTION_CAP_MAP.get(key)
    cap = min(gate["position_cap_pct"], reference) if known else 0
    return {
        **gate,
        "market_stage": label,
        "market_temp": score,
        "market_cap_pct": reference,
        "market_known": known,
        "trade_date": day,
        "zt_cnt": zt,
        "dt_cnt": dt,
        "break_rate": round(broken, 1) if broken is not None else None,
        "position_cap_pct": cap,
        "single_pos_cap_pct": min(gate["single_pos_cap_pct"], cap),
        "allow_new_buy": gate["allow_new_buy"] and cap > 0,
    }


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
    context: dict | None = None,
    camps: dict | None = None,
    settings: Settings | None = None,
    offline_only: bool = False,
    live_only: bool = False,
    on_llm_done=None,
    prepare_only=False,
    nomination=None,
) -> dict[str, Any]:
    """Execute full 4-stage hybrid funnel and persist `intel_agent_catalysts` + `intel_agent_picks`."""
    market_gate = (context or {}).get("gate") or get_current_market_gate(
        db, trade_date=trade_date, capital_tier=capital_tier
    )
    if offline_only:
        context = dict(context or {}, offline_only=True)
    cutoff = (context or {}).get("cutoff_cn")
    if isinstance(cutoff, str):
        cutoff = datetime.fromisoformat(cutoff)
    cutoff = observation_time(cutoff)
    slot = (context or {}).get("slot_kind")
    # In premarket runs the evidence day precedes the session that determines the live roster.
    live_only = live_only or trade_date == sessions.now_cn().date().isoformat()
    evidence_day = market_gate.get("trade_date") if slot == "PREMARKET_0845" else trade_date
    focus = query_focus(db, query)
    all_catalysts = build_structured_catalysts(
        db, run_id, trade_date, raw_items, focus=focus, cutoff_cn=cutoff,
        **({"max_catalysts": 2**31-1} if prepare_only else {}),
    )
    catalysts = all_catalysts[:8]
    veto = {
        symbol: ["个股直接负面催化"]
        for cat in all_catalysts if cat.get("direction") == "BEAR"
        for symbol in (cat.get("candidate_symbols") or ())
    }

    candidates = (
        build_market_candidates(
            db, evidence_day, catalysts, cutoff_cn=cutoff, live_only=live_only, **(nomination or {})
        )
        if evidence_day
        else []
    )
    pairs = match_candidates(candidates, catalysts, run_id=run_id, trade_date=trade_date, focus=focus)
    picks: list[dict[str, Any]] = []
    for ctx, cat in pairs:
        evaluated = _evaluate_candidate_quant(
            db,
            ctx["symbol"],
            cat,
            style_mode=style_mode,
            market_gate=market_gate,
            trade_date=evidence_day,
            market_ctx=ctx,
            cutoff_cn=cutoff,
        )
        if evaluated is not None:
            if prepare_only and ctx["symbol"] in veto:
                evaluated.update(_has_hard_veto=True, grade="AVOID", auto_sync_eligible=False)
            picks.append(evaluated)

    if offline_only and camps is None:
        camps = {}
    def collect_veto(rows):
        for r in rows:
            if r.get("_has_hard_veto") or r.get("has_hard_veto") or (r.get("quant_facts") or {}).get("has_hard_veto"):
                reasons = list(r.get("risk_counterpoints") or ())
                if ((r.get("quant_facts") or {}).get("crowd_score") or 0) >= 82:
                    reasons.insert(0, "交易拥挤度过高")
                old = veto.get(r["symbol"], [])
                veto[r["symbol"]] = list(dict.fromkeys(old + reasons)) or ["触发个股风险红线"]

    collect_veto(picks)
    picks = select_balanced_picks(
        picks,
        max_picks=max_picks,
        emotion_stage=market_gate["emotion_stage"],
    )
    # The existing pick_id primary key also makes a retry of the same run idempotent.
    for pick in picks:
        identity = f"{run_id}:{pick['symbol']}"
        pick["pick_id"] = f"pk_{uuid.uuid5(uuid.NAMESPACE_URL, identity).hex}"
    chosen = {p["catalyst_id"] for p in picks}
    market_buckets = {c["catalyst_id"]: c for ctx, c in pairs if not ctx["has_catalyst_resonance"]}
    catalysts.extend(c for key, c in market_buckets.items() if key in chosen)

    enrich_picks(db, picks, catalysts, evidence_day, camps, intraday=slot == "INTRADAY_ALERT")
    if slot == "INTRADAY_ALERT":
        from .fact_grounded_validator import uncertain

        sources = {r.item_id: r for r in raw_items}
        for p in picks:
            direct = next(
                (
                    c
                    for c in catalysts
                    if c["catalyst_id"] == p["catalyst_id"] and p["symbol"] in (c.get("candidate_symbols") or ())
                ),
                None,
            )
            if direct:
                ids = direct.get("evidence_item_ids") or []
                p["quant_facts"]["unconfirmed_event"] = bool(
                    direct.get("catalyst_scope") != "ENTITY"
                    or not ids
                    or any(k not in sources or uncertain(sources[k].title + sources[k].summary) for k in ids)
                )
    if prepare_only:
        collect_veto(picks)
        return dict(picks=picks, catalysts=catalysts, market_gate=market_gate, context=context, hard_veto=veto)
    report = {}
    llm_diag: dict[str, Any] = {}
    reset_last_llm_usage()
    try:
        params = inspect.signature(_optional_llm_refine_picks).parameters
        proof = {}
        if "frozen" in params and picks and raw_items:
            from .catalyst_subjects import directory
            from .fact_grounded_validator import evidence

            names = directory(db)[1]
            eligible = [
                r
                for r in raw_items
                if r.observed_utc and r.observed_utc.replace(tzinfo=r.observed_utc.tzinfo or UTC) <= cutoff
            ]
            proof["frozen"] = dict(names=names, events=evidence(eligible, names))
        accepts_diag = "diag" in params or any(p.kind == p.VAR_KEYWORD for p in params.values())
        engine_mode, resolved_tier, llm_title, llm_summary = await _optional_llm_refine_picks(
            db,
            picks,
            catalysts,
            market_gate,
            tier=model_tier,
            context=context,
            report=report,
            user_id=owner_user_id or None,
            settings=settings,
            **proof,
            **({"diag": llm_diag} if accepts_diag else {}),
        )
        p_tok, c_tok = pop_last_llm_usage()
    finally:
        reset_last_llm_usage()
    if llm_diag.get("attempted"):
        p_tok = int(llm_diag.get("prompt_tokens") or 0)
        c_tok = int(llm_diag.get("completion_tokens") or 0)
    model_name = (
        str(llm_diag.get("model_name") or "")
        if llm_diag.get("attempted")
        else (
            engine_mode[len("大模型证据链研判(") : -1]
            if engine_mode.startswith("大模型证据链研判(") and engine_mode.endswith(")")
            else ""
        )
    )
    if on_llm_done is not None:
        if not llm_diag and resolved_tier != "ENGINE_B":
            llm_diag.update(
                attempted=True,
                status_str="OK",
                engine_mode=engine_mode,
                model_name=model_name,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                latency_ms=None,
            )
        on_llm_done(llm_diag)

    for p in picks:
        if p["quant_facts"].get("unconfirmed_event"):
            p["conviction_summary"] = "相关消息尚未核实，仅观察盘面变化"
    persist_selections(db, run_id, trade_date, picks, catalysts)
    for p in picks:
        p.pop("_has_hard_veto", None)

    s_cnt = sum(1 for p in picks if p["grade"] == "S")
    a_cnt = sum(1 for p in picks if p["grade"] == "A")
    avoid_cnt = sum(1 for p in picks if p["grade"] == "AVOID")
    brief_title = llm_title or title_for(trade_date, market_gate, context, picks, catalysts)
    brief_summary = llm_summary or (
        f"市场阶段「{market_gate['emotion_stage']}」（{market_gate['index_regime']}，仓位硬顶 {market_gate['position_cap_pct']}%）。"
        f"共提炼 {len(catalysts)} 条主线催化，核验输出 S级 {s_cnt} 只、A级 {a_cnt} 只、排雷回避 {avoid_cnt} 只。"
    )

    return {
        "market_gate": market_gate,
        "report": report,
        "catalysts": [public_catalyst(c) for c in catalysts],
        "picks": picks,
        "engine_mode": engine_mode,
        "model_tier": resolved_tier,
        "model_name": model_name,
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
        "brief_title": brief_title,
        "brief_summary": brief_summary,
    }


def persist_selections(db, run_id, trade_date, picks, catalysts):
    # Persist catalysts & picks
    now = datetime.now(UTC).replace(tzinfo=None)
    td_obj = date.fromisoformat(trade_date[:10])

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


def apply_focus(picks, rows, focus_run_id):
    indexed = {r["symbol"]: r for r in rows}
    for p in picks:
        facts = p["quant_facts"]
        decision = indexed.get(p["symbol"])
        facts.update(focus_run_id=focus_run_id, original_grade=p["grade"], original_score=p["composite_score"])
        if not decision or not decision.get("ai_verdict"):
            facts["focus_review"] = "未参与联合裁决"
            continue
        code = decision["decision_code"]
        facts.update(focus_review="已参与联合裁决", focus_decision_code=code)
        if (
            decision["ai_verdict"] != "REJECT"
            or code not in ("WEAK_NOISE", "CATALYST_MISMATCH")
            or p["grade"] not in ("S", "A")
            or facts.get("has_hard_veto")
        ):
            continue
        reason = "个股催化证据不足" if code == "WEAK_NOISE" else "题材与个股催化不匹配"
        p.update(grade="B", auto_sync_eligible=False, conviction_summary=f"【B级 · 仅观察】{reason}，等待独立证据。")
        p["risk_counterpoints"].insert(0, reason)
        facts["four_elements"] = {
            **facts.get("four_elements", {}),
            "core_catalyst": reason,
            "structure_entry": "仅观察量价变化，等待重新核实",
            "fatal_counterpoint": "未核实独立催化前不参与",
        }
    order = {"S": 0, "A": 1, "B": 2, "AVOID": 3}
    picks.sort(key=lambda p: (order[p["grade"]], -p["composite_score"], p["symbol"]))


async def finish_frozen(db, prepared, rows, focus_run_id, *, settings, frozen, offline, before_call, on_receipt):
    from copy import deepcopy

    data = deepcopy(prepared)
    picks, gate, context = data["picks"], data["market_gate"], data["context"]
    apply_focus(picks, rows, focus_run_id)
    context["offline_only"] = offline
    report, diag = {}, {}
    engine, tier, title, summary = await _optional_llm_refine_picks(
        db,
        picks,
        data["catalysts"],
        gate,
        tier="brief",
        settings=settings,
        context=context,
        report=report,
        diag=diag,
        frozen=frozen,
        before_call=before_call,
    )
    if diag.get("attempted"):
        on_receipt(diag)
    for pick in picks:
        if pick["grade"] == "B" and pick["quant_facts"].get("original_grade") in ("S", "A"):
            orig = next(p for p in prepared["picks"] if p["symbol"] == pick["symbol"])
            restored = deepcopy(orig)
            apply_focus([restored], rows, focus_run_id)
            pick.update(restored)
        pick.pop("_has_hard_veto", None)
    title = title or title_for(context["trade_date"], gate, context, picks, data["catalysts"])
    counts = "、".join(f"{grade}级 {sum(p['grade'] == grade for p in picks)} 只" for grade in ("S", "A", "B"))
    data.update(
        report=report,
        engine_mode=engine,
        model_tier=tier,
        brief_title=title,
        brief_summary=summary or f"收盘核验，{counts}。",
    )
    return data
