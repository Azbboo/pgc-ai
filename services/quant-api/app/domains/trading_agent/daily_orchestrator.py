"""Unified Full-Day 4-Node + Intraday Hard-Event Orchestrator (ADR-004 + ADR-005).

Coordinates:
- PREMARKET_0845: L1/L2 overnight overseas + announcements -> Atlas map + fast_model catalyst brief
- AUCTION_0926: 09:25 auction strength verification (R08 +1%~+4.5% confirm vs >=+6% over-consensus abort)
- INTRADAY_ALERT: Materiality-gated incremental check (zero LLM cost on noise) + hard-event sentinel w/ debounce
- POSTMARKET_1525: Zero-LLM deterministic T+1/T+3 ledger settlement & emotion snapshot
- POSTMARKET_1730: Full LHB + crowding + hybrid funnel (reasoning_model) + ledger + memories + S-grade silent auto-sync
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from app.config import Settings, get_settings
from app.domains.admin.settings_store import KEY_AGENT_POLICY, get_setting, set_setting
from app.domains.copilot.llm_gateway import reset_last_llm_usage
from app.domains.copilot.metering import record_background_llm_usage
from app.domains.cross_market.llm_theme_tagger import tag_breaking_news
from app.domains.cross_market.service import search_terms
from app.domains.intel.baseline_seed import _latest_db_trade_date, ensure_intel_baseline_if_empty
from app.domains.market import sessions
from app.domains.market.sessions import prior_session
from app.domains.review.panoramic.offline_fallback import _build_offline_panoramic
from app.domains.review.panoramic.service import get_hotmoney_panoramic_review
from app.domains.trading_agent import slot_effects
from app.domains.trading_agent.brief_records import _persist_daily_brief, _persist_scheduled_run
from app.domains.trading_agent.brief_synthesizer import (
    _build_dual_engine_sector_spotlight,
    render_brief,
    slot_context,
)
from app.domains.trading_agent.collector_service import (
    collect_multilayer_intel,
    slot_cutoff_cn,
    slot_deadline_cn,
)
from app.domains.trading_agent.fact_grounded_validator import uncertain
from app.domains.trading_agent.funnel_engine import get_current_market_gate, run_hybrid_funnel
from app.domains.trading_agent.funnel_synthesis import _optional_llm_refine_picks
from app.domains.trading_agent.ledger_memory_service import (
    enrich_postmarket_memories_with_llm,
    extract_episodic_memories_from_settled,
    record_decision_ledger_entry,
    settle_pending_ledger_entries,
)
from app.domains.trading_agent.opening import evaluate_auction_verdicts as evaluate_auction_verdicts
from app.domains.trading_agent.sync_service import sync_active_users_after_postmarket
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import INTRADAY_EVENTS_CHANNEL, agent_job_lock_key, agent_sentinel_debounce_key
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

logger = logging.getLogger("pgc_ai.daily_orchestrator")

DEFAULT_AGENT_POLICY: dict[str, Any] = {
    "max_daily_auto_picks": 5,
    "intraday_poll_minutes": 20,
    "enable_premarket": True,
    "enable_auction": True,
    "enable_intraday": True,
    "enable_postmarket": True,
}


def _record_brief_llm_usage(db: DuckDBClient, diag: dict[str, Any], *, settings: Settings | None = None) -> None:
    if not diag or not diag.get("attempted"):
        return
    status_str = str(diag.get("status_str") or "ERROR")
    if status_str not in ("OK", "ERROR", "RATE_LIMITED"):
        status_str = "ERROR"
    logger.info("daily_briefing http_status=%s provider_usage=%s content_accepted=%s reject_reason_codes=%s",
                *(diag.get(k) for k in ("http_status","provider_usage","content_accepted","reject_reason_codes")))
    if diag.get("usage_degraded"):
        logger.info("daily_briefing usage_degraded status=%s total_only=True", status_str)
    if diag.get("content_degraded"):
        logger.info("daily_briefing content_degraded status=%s attempts=%d", status_str, len(diag.get("attempts") or ()))
    try:
        recorded = record_background_llm_usage(
            db, agent_role="daily_briefing", engine_mode=str(diag.get("engine_mode") or "量化规则视图")[:32],
            model_name=str(diag.get("model_name") or ""),
            prompt_tokens=int(diag.get("prompt_tokens") or 0) if status_str == "OK" else 0,
            completion_tokens=int(diag.get("completion_tokens") or 0) if status_str == "OK" else 0,
            total_tokens=diag.get("total_tokens") if status_str == "OK" else 0,
            status_str=status_str, latency_ms=diag.get("latency_ms"), settings=settings, usage_legs=diag.get("usage_legs"),
        )
        diag["metering_status"] = "RECORDED" if recorded else "UNKNOWN"
    except Exception as exc:
        diag["metering_status"] = "UNKNOWN"
        logger.warning("Failed to record daily_briefing LLM usage safely: %s", type(exc).__name__)


def get_agent_policy(db: DuckDBClient) -> dict[str, Any]:
    raw = get_setting(db, KEY_AGENT_POLICY, None)
    merged = dict(DEFAULT_AGENT_POLICY)
    if isinstance(raw, dict):
        for k in DEFAULT_AGENT_POLICY:
            if k in raw and raw[k] is not None:
                merged[k] = raw[k]
    return merged


def set_agent_policy(
    db: DuckDBClient,
    updates: dict[str, Any],
    *,
    updated_by: str | None = None,
) -> dict[str, Any]:
    cur = get_agent_policy(db)
    for k in DEFAULT_AGENT_POLICY:
        if k in updates and updates[k] is not None:
            cur[k] = updates[k]
    cur["max_daily_auto_picks"] = max(1, min(10, int(cur["max_daily_auto_picks"])))
    cur["intraday_poll_minutes"] = max(5, min(60, int(cur["intraday_poll_minutes"])))
    set_setting(db, KEY_AGENT_POLICY, cur, updated_by=updated_by)
    return cur


def emit_intraday_sentinel_alert(
    symbol: str,
    event_kind: str,
    headline: str,
    detail: str,
    *,
    debounce_seconds: int = 900,
) -> bool:
    """Publish debounced intraday hard-event alert via Redis Pub/Sub (never spams)."""
    rt = get_redis_runtime()
    dkey = agent_sentinel_debounce_key(symbol, event_kind)
    if not rt.acquire_single_flight(dkey, ttl_seconds=float(debounce_seconds)):
        return False
    rt.publish_event(
        {
            "type": "agent_sentinel_alert",
            "symbol": symbol.upper(),
            "event_kind": event_kind,
            "headline": headline[:120],
            "detail": detail[:320],
            "ts": datetime.now(UTC).isoformat(),
        },
        channel=INTRADAY_EVENTS_CHANNEL,
    )
    return True


async def run_scheduled_slot(
    db: DuckDBClient,
    *,
    slot_kind: str,
    trade_date: str | None = None,
    style_mode: str = "short_mainline",
    offline_only: bool = False,
    settings: Settings | None = None,
    bypass_lock: bool = False,
) -> dict[str, Any]:
    """Execute one unified daily schedule slot with Redis Single-Flight protection."""
    today = str(sessions.now_cn().date())
    if slot_kind == "POSTMARKET_1730":
        from app.domains.review.panoramic.focus_ai_store import request_judge

        td_iso = trade_date or (today if hasattr(db, "oltp") else _latest_db_trade_date(db, settings))
        if hasattr(db, "oltp") or td_iso != today:
            return request_judge(db, td_iso, uuid.uuid4().hex, whole=True, offline=offline_only or td_iso < today)
    ensure_intel_baseline_if_empty(db)
    if slot_kind != "POSTMARKET_1730":
        td_iso = trade_date or _latest_db_trade_date(db, settings)
    live_only = not trade_date or td_iso == today
    rt = get_redis_runtime()
    lock_key = agent_job_lock_key(slot_kind, td_iso)

    if not bypass_lock and not rt.acquire_single_flight(lock_key, ttl_seconds=120.0):
        return {
            "skipped": True,
            "reason": "single_flight_locked",
            "slot_kind": slot_kind,
            "trade_date": td_iso,
        }

    t0 = time.perf_counter()
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    cutoff_cn = slot_cutoff_cn(td_iso, slot_kind)
    before_open = slot_kind in {"AUCTION_0926", "PREMARKET_0845"}
    gate_day = prior_session(td_iso) if before_open else td_iso
    market_gate = get_current_market_gate(db, trade_date=gate_day) if gate_day else {}
    if before_open and (not gate_day or market_gate.get("trade_date") != gate_day):
        market_gate = {
            "trade_date": gate_day,
            "allow_new_buy": False,
            "emotion_stage": "前市待核",
            "position_cap_pct": 0,
            "index_regime": "待核",
            "arbitration_decision": "缺少前一交易日资料，暂停确认",
        }

    try:
        if slot_kind == "POSTMARKET_1525":
            # Pure deterministic zero-LLM settlement wave
            settle_stats = settle_pending_ledger_entries(db)
            title = f"{td_iso} 收盘结算与情绪初评（{market_gate['emotion_stage']}）"
            summary_md = (
                f"### 【收盘确定性结算】\n"
                f"- 当日市场情绪初评：**{market_gate['emotion_stage']}**（{market_gate['index_regime']}，涨停 {market_gate.get('zt_cnt', 0)} / 跌停 {market_gate.get('dt_cnt', 0)}，仓位硬顶 {market_gate['position_cap_pct']}%）。\n"
                f"- 决策账本自动结算：核验 {settle_stats['checked']} 条，完成 T+1 结算 {settle_stats['settled_t1']} 条、T+3 结算 {settle_stats['settled_t3']} 条。\n"
                f"- 等待 17:15 龙虎榜与席位归档后生成终版复盘剧本与 S 级精选同步。"
            )
            brief_id = _persist_daily_brief(
                db,
                trade_date=td_iso,
                slot_kind=slot_kind,
                run_id=run_id,
                market_gate=market_gate,
                engine_mode="零大模型确定性结算",
                title=title,
                summary_md=summary_md,
                structured={"settlement": settle_stats, "gate": market_gate},
            )
            _persist_scheduled_run(
                db,
                run_id=run_id,
                trade_date=td_iso,
                run_kind="SCHEDULED_SETTLEMENT",
                style_mode=style_mode,
                engine_mode="零大模型确定性结算",
                model_tier="ENGINE_B",
                brief_title=title,
                brief_summary=summary_md[:600],
                market_gate=market_gate,
                steps=[
                    {
                        "step": "收盘账本与情绪结算",
                        "ok": True,
                        "detail": f"结算 {settle_stats['settled_t1'] + settle_stats['settled_t3']} 条",
                    }
                ],
                source_stats=settle_stats,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            return {
                "slot_kind": slot_kind,
                "run_id": run_id,
                "brief_id": brief_id,
                "settlement": settle_stats,
            }

        if slot_kind == "AUCTION_0926":
            auc_res = evaluate_auction_verdicts(
                db, run_id=run_id, trade_date=td_iso, market_gate=market_gate, cutoff_cn=cutoff_cn
            )
            source = {"frozen_0925_matrix": "开盘前留存", "previous_limit_pool": "前日封板股对照"}.get(
                auc_res["source"], "暂无可核验的撮合记录"
            )
            label = (
                source
                if auc_res["recorded"] or auc_res["source"] == "unavailable"
                else source + " · 事后复核"
            )
            title = f"{td_iso} 竞价核验 · {label}"
            summary_md = (
                f"前一交易日 {gate_day or '日期待核'} · {market_gate['emotion_stage']}\n"
                f"- 观察条件符合 **{len(auc_res['confirmed'])} 只**，出现风险标记 **{len(auc_res['aborted'])} 只**\n"
                f"- {market_gate['arbitration_decision']}"
            )
            context = slot_context(db, td_iso, slot_kind, market_gate, {}, {}, offline_only, auc_res,
                                   live_only=live_only, cutoff_cn=cutoff_cn)
            context["cutoff_cn"] = cutoff_cn.isoformat()
            report = {}
            llm_diag: dict[str, Any] = {}
            reset_last_llm_usage()
            try:
                engine, tier, headline, body = await _optional_llm_refine_picks(
                    db, [], [], market_gate, tier="brief", settings=settings, context=context, report=report, diag=llm_diag
                )
            finally:
                reset_last_llm_usage()
            _record_brief_llm_usage(db, llm_diag, settings=settings)
            title = headline or title
            summary_md, structured = render_brief(
                context,
                dict(report=report, picks=[], catalysts=[], market_gate=market_gate, brief_title=title, brief_summary=body or summary_md),
            )
            brief_id = _persist_daily_brief(
                db, trade_date=td_iso, slot_kind=slot_kind, run_id=run_id,
                market_gate=market_gate, engine_mode=engine, title=title, summary_md=summary_md, structured=structured,
            )
            _persist_scheduled_run(
                db, run_id=run_id, trade_date=td_iso, run_kind="SCHEDULED_AUCTION", style_mode=style_mode,
                engine_mode=engine, model_tier=tier, brief_title=title, brief_summary=summary_md[:600],
                market_gate=market_gate, steps=[{"step": "09:26竞价强度与一致陷阱核验", "ok": True}],
                source_stats={"confirmed": len(auc_res["confirmed"]), "aborted": len(auc_res["aborted"])},
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            return {"slot_kind": slot_kind, "run_id": run_id, "brief_id": brief_id, "auction": auc_res}

        # PREMARKET_0845 | INTRADAY_ALERT | POSTMARKET_1730 -> Multi-layer collect + Hybrid Funnel
        deadline = slot_deadline_cn(td_iso, slot_kind)
        live = not offline_only and sessions.now_cn() <= deadline
        use_web_search = False
        if live and slot_kind in ("PREMARKET_0845", "POSTMARKET_1730"):
            try:
                from app.connectors.research_sources.web_search import resolve_search_credentials

                creds = resolve_search_credentials(db, settings=settings)
                use_web_search = bool(
                    creds.get("enabled") and (creds.get("bocha_api_key") or creds.get("tavily_api_key"))
                )
            except Exception:
                use_web_search = False

        raw_items, source_stats = await collect_multilayer_intel(
            db,
            settings=settings,
            trade_date=td_iso,
            cutoff_cn=deadline,
            lhb_trade_date=gate_day if before_open else None,
            include_public_feeds=True,
            include_web_search=use_web_search,
            scheduled_search=use_web_search,
            include_archived_public=slot_kind in ("PREMARKET_0845", "POSTMARKET_1730"),
            query=search_terms(db, td_iso, gate_day, cutoff_cn, live_only=live_only) if use_web_search else "",
            include_personal_clips=False,  # Strict shared-run isolation: NEVER read private user clips
            offline_only=offline_only,
        )

        cutoff_cn = slot_cutoff_cn(td_iso, slot_kind)
        if live and slot_kind in ("PREMARKET_0845", "POSTMARKET_1730"):
            await tag_breaking_news(db, raw_items, settings=settings)

        # Intraday Materiality Gate: zero LLM calls if no high-signal catalyst passed gate!
        if slot_kind == "INTRADAY_ALERT":
            raw_items = [r for r in raw_items if r.materiality_passed]
        if slot_kind == "INTRADAY_ALERT" and (
            not raw_items or int(source_stats.get("materiality_passed") or 0) == 0
        ):
            return {
                "skipped": True,
                "reason": "intraday_materiality_gate_zero_llm",
                "slot_kind": slot_kind,
                "trade_date": td_iso,
                "source_stats": source_stats,
            }

        model_tier = "brief"
        evidence_day = gate_day if before_open else td_iso
        sector_spotlight = _build_dual_engine_sector_spotlight(db, evidence_day) if evidence_day else {}
        camps = {}
        if evidence_day and slot_kind in ("PREMARKET_0845", "POSTMARKET_1730"):
            try:
                if offline_only and get_settings().has_meoz_api_key():
                    review = _build_offline_panoramic(db, evidence_day)
                else:
                    review = get_hotmoney_panoramic_review(db, trade_date=evidence_day)
                section = review.get("capital_camps") or {}
                if review.get("trade_date") == evidence_day and section.get("data_date") in (
                    None,
                    evidence_day,
                ):
                    camps = section
            except Exception:
                pass
        context = slot_context(db, td_iso, slot_kind, market_gate, sector_spotlight, camps, offline_only,
                               live_only=live_only, cutoff_cn=cutoff_cn)
        context["cutoff_cn"] = cutoff_cn.isoformat()
        if slot_kind == "INTRADAY_ALERT":
            context["events"] = [r.title for r in raw_items[:6]]
        funnel = await run_hybrid_funnel(
            db,
            run_id=run_id,
            trade_date=td_iso,
            raw_items=raw_items,
            live_only=live_only,
            style_mode=style_mode,
            max_picks=8 if slot_kind == "POSTMARKET_1730" else 5,
            model_tier=model_tier,
            context=context,
            camps=camps,
            settings=settings,
            on_llm_done=lambda d: _record_brief_llm_usage(db, d, settings=settings),
        )

        picks = funnel["picks"]
        catalysts = funnel["catalysts"]
        gate = funnel["market_gate"]

        # Record S/A/AVOID decisions into immutable decision ledger for T+1/T+3 verification
        demo = (settings or get_settings()).allow_market_demo_seed()
        for p in picks:
            facts = p.get("quant_facts") or {}
            ref_price = round(safe_float(facts.get("price")), 2)
            if demo or ref_price <= 0 or p["grade"] not in ("S", "A", "AVOID"):
                continue
            if str(facts.get("price_source") or facts.get("source") or "").lower() in {"seed", "demo", "offline_seed"}:
                continue
            avoid = p["grade"] == "AVOID"
            record_decision_ledger_entry(
                db, run_id=run_id, pick_id=p["pick_id"], trade_date=td_iso,
                symbol=p["symbol"], name=p["name"],
                action_verdict="HARD_VETO" if avoid else "BUY_PLAN",
                primary_persona="catalyst_logic" if not avoid and style_mode == "event_lurk" else "emotion_cycle",
                arbitration_rule_id=p["arbitration_rule_id"], emotion_stage=gate["emotion_stage"],
                ref_price=ref_price, stop_price=safe_float(p.get("stop_price")),
            )

        run_kind_map = {
            "PREMARKET_0845": "SCHEDULED_PREMARKET",
            "INTRADAY_ALERT": "SCHEDULED_INTRADAY",
            "POSTMARKET_1730": "SCHEDULED_POSTMARKET",
        }
        latency_ms = int((time.perf_counter() - t0) * 1000)
        steps = [
            {"step": "多源情报采集与去重", "ok": True, "count": len(raw_items)},
            {"step": "主线催化提炼与产业全景映射", "ok": True, "count": len(catalysts)},
            {"step": "站内量价/龙虎榜/拥挤度硬核核验", "ok": True, "count": len(picks)},
            {"step": "证据链证伪与分级定级", "ok": True, "engine": funnel["engine_mode"]},
        ]

        _persist_scheduled_run(
            db,
            run_id=run_id,
            trade_date=td_iso,
            run_kind=run_kind_map.get(slot_kind, "SCHEDULED_POSTMARKET"),
            style_mode=style_mode,
            engine_mode=funnel["engine_mode"],
            model_tier=funnel["model_tier"],
            brief_title=funnel["brief_title"],
            brief_summary=funnel["brief_summary"],
            market_gate=gate,
            steps=steps,
            source_stats=source_stats,
            latency_ms=latency_ms,
        )

        brief_md, structured = render_brief(context, funnel)
        brief_id = _persist_daily_brief(
            db,
            trade_date=td_iso,
            slot_kind=slot_kind,
            run_id=run_id,
            market_gate=gate,
            engine_mode=funnel["engine_mode"],
            title=funnel["brief_title"],
            summary_md=brief_md,
            structured=structured,
        )

        sync_summary: dict[str, Any] = {}
        memory_summary: dict[str, Any] = {}
        if slot_kind == "POSTMARKET_1730":
            # Extract anti-drift episodic memories + execute S-grade silent auto-sync to active users
            memory_summary = extract_episodic_memories_from_settled(db)
            if not offline_only:
                enrich_res = await enrich_postmarket_memories_with_llm(db, settings=settings)
                memory_summary = {**memory_summary, **enrich_res}
            if slot_effects.current_close(db, td_iso):
                sync_summary = sync_active_users_after_postmarket(db, run_id=run_id, trade_date=td_iso)
            else:
                sync_summary = {"skipped": True, "reason": "not_current_close"}
        elif (
            slot_kind == "INTRADAY_ALERT"
            and picks
            and not offline_only
            and slot_effects.during_session(td_iso)
        ):
            top_p = picks[0]
            # Only reuse the resolved, persisted conclusion. Never interpolate raw model text.
            direct = next((c for c in catalysts if c["catalyst_id"] == top_p.get("catalyst_id")
                           and top_p["symbol"] in (c.get("candidate_symbols") or ())), None)
            alert_prefix = "盘中突发催化" if direct else "盘中异动观察"
            unsupported = top_p["quant_facts"].get("unconfirmed_event") or (
                direct and uncertain(str(direct.get("title")) + str(direct.get("summary")))
            )
            if unsupported:
                alert_prefix = "盘中异动观察"
            emit_intraday_sentinel_alert(
                top_p["symbol"],
                "CATALYST_ALERT",
                f"{alert_prefix} · {top_p['name']}" if unsupported else f"{alert_prefix} · {top_p['name']} ({top_p['grade']}级)",
                "相关消息尚未核实，仅观察盘面变化" if unsupported else top_p["conviction_summary"],
            )

        return {
            "slot_kind": slot_kind,
            "run_id": run_id,
            "brief_id": brief_id,
            "trade_date": td_iso,
            "engine_mode": funnel["engine_mode"],
            "catalysts_count": len(catalysts),
            "picks_count": len(picks),
            "sync_summary": sync_summary,
            "memory_summary": memory_summary,
        }
    finally:
        if not bypass_lock:
            rt.release_single_flight(lock_key)
