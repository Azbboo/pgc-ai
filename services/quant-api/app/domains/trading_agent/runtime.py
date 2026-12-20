"""Shared A-share advisor. Request ownership and billing stay outside the model loop."""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.config import Settings
from app.domains.copilot.llm_gateway import ADVISOR_TOTAL_BUDGET_S
from app.domains.copilot.metering import (
    finalize_ai_usage,
    is_current_request_llm_allowed,
)
from app.domains.intel.baseline_seed import _latest_db_trade_date
from app.domains.market.chan_service import compact_chan, get_chan_overlay
from app.domains.trading_agent import advisor_actions
from app.domains.trading_agent.advisor_context import _get_or_create_session, _load_session_history_messages
from app.domains.trading_agent.advisor_screen import _has_stock_picking_intent, screen_for_chat
from app.domains.trading_agent.advisor_stream import _stream_llm_step as _stream_llm_step
from app.domains.trading_agent.advisor_v2_actions import action_cards, memory_prompt, verdict
from app.domains.trading_agent.advisor_v2_prompts import build_messages, classify_intent
from app.domains.trading_agent.advisor_v2_stream import Delivery, heartbeats, react
from app.domains.trading_agent.advisor_views import degraded_info, facts_snapshot
from app.domains.trading_agent.copilot_bridge import load_recent_agent_history
from app.domains.trading_agent.funnel_engine import get_current_market_gate
from app.domains.trading_agent.personas_loader import with_stock_limits
from app.domains.trading_agent.tool_readers_private import load_private_stock_context
from app.domains.trading_agent.tool_readers_structure import stock_structure
from app.domains.trading_agent.tool_registry import execute_tool_call, infer_symbol_from_text
from app.engines.strategy_arena.chan_overlay import analyze_chan_overlay
from app.services.llm_config_service import resolve_llm_route_chain, resolve_llm_route_plan
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _default_chan(db: DuckDBClient, symbol: str, dossier: dict[str, Any]) -> dict[str, Any]:
    # The screener dossier only has a short window. Prefer exactly the chart's history.
    try:
        overlay = get_chan_overlay(db, symbol, "day", "1y", "qfq")
    except Exception:
        # A failed optional chart read must not interrupt an already delivered reply.
        overlay = None
    if overlay and overlay.bar_count:
        return compact_chan(overlay.model_dump(), overlay.period, overlay.adjust_mode, overlay.adj_applied)
    return (dossier.get("structure") or {}).get("chan") or compact_chan(
        analyze_chan_overlay([]), "day", "qfq", False
    )


def _sse_pack(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str, allow_nan=False)}\n\n"


async def _prepare(db, ctx, delivery):
    user_id, message, run_id = ctx["owner"], ctx["question"], ctx["run_id"]
    settings, symbol, session_id = ctx["settings"], ctx["symbol"], ctx["session_id"]
    market = ctx["market"]
    td_iso = await asyncio.to_thread(_latest_db_trade_date, db, settings)
    norm_sym = normalize_symbol(symbol) if symbol else infer_symbol_from_text(db, message)

    profile = (
        db.fetchone_dict("SELECT * FROM user_trading_profiles WHERE user_id = ?", [user_id])
        if user_id
        else None
    ) or {}
    capital_tier = str(profile.get("capital_tier") or "MID")
    max_single = safe_float(profile.get("max_single_pos_pct"), 25.0)
    style_mode = str(profile.get("preferred_style") or "short_mainline")

    # Layer 1: Deterministic Market + Stock Hard Risk Gate
    market_gate = await asyncio.to_thread(
        get_current_market_gate,
        db,
        trade_date=td_iso,
        capital_tier=capital_tier,
        max_single_pos_pct=max_single,
    )

    stock_dossier = {}
    tool_trace: list[dict[str, Any]] = []
    matched_picks: list[dict[str, Any]] = []
    picking_note = ""

    if norm_sym:
        yield (
            "status",
            {"phase": "tool", "label": f"正在调取 {norm_sym.split('.')[0]} 实时K线、筹码峰与龙虎榜..."},
        )
        await asyncio.sleep(0)
        res_d, _ = await asyncio.to_thread(
            execute_tool_call,
            db,
            tool_name="get_stock_full_dossier",
            arguments={"symbol": norm_sym},
            user_id=user_id,
            run_id=run_id,
            market_gate=market_gate,
        )
        stock_dossier = res_d
        ctx["chan_requested"] = ctx["lens"] == "trend_chan" or bool(
            re.search("缠论|中枢|背驰|分型|[一二三][买卖]", message)
        )
        if ctx["chan_requested"] and not (res_d.get("structure") or {}).get("chan") and td_iso:
            res_d["structure"] = await asyncio.to_thread(stock_structure, db, norm_sym, td_iso)
        observed_day = res_d.get("as_of")
        current = bool(observed_day and observed_day == td_iso and res_d.get("quote_available"))
        name = res_d.get("name") or norm_sym.split(".")[0]
        label = (
            f"{name} · {observed_day} 日线 {res_d.get('observations')} 根"
            if observed_day
            else f"{name} · 日线待补"
        )
        tool_trace.append({"tool": "get_stock_full_dossier", "label": label, "ok": current})
        if current:
            market_gate = with_stock_limits(
                market_gate,
                emotion_stage=market_gate["emotion_stage"],
                index_regime=market_gate["index_regime"],
                capital_tier=capital_tier,
                max_single_pos_pct=max_single,
                stock_ret_10d=res_d.get("ret_10d"),
                anomaly_risk=str(res_d.get("anomaly_risk") or ""),
                anomaly_room_pct=res_d.get("anomaly_room_pct"),
                crowd_score=res_d.get("crowd_score"),
                crowd_label=str(res_d.get("crowd_label") or ""),
                lhb_profile=str(res_d.get("lhb_profile") or ""),
                auction_open_pct=(res_d.get("auction_snapshot") or {}).get("auc_pct_chg"),
            )
        else:
            market_gate["allow_new_buy"] = False
            market_gate["hard_vetoes"] = [
                "缺少同日个股行情，暂停制定新计划",
                *(market_gate.get("hard_vetoes") or []),
            ]

        if (res_d.get("auction_snapshot") or {}).get("hard_block"):
            market_gate["allow_new_buy"] = False
            market_gate["hard_vetoes"] = ["竞价尾段砸盘，暂停开仓", *(market_gate.get("hard_vetoes") or [])]
        risk = res_d.get("risk_and_fundamentals") or {}
        if risk.get("is_suspended") or risk.get("is_st"):
            market_gate["allow_new_buy"] = False
            market_gate["hard_vetoes"] = ["停牌或特别处理，暂停开仓", *(market_gate.get("hard_vetoes") or [])]
    sid = _get_or_create_session(
        db,
        user_id=user_id,
        session_id=session_id if user_id else None,
        symbol=norm_sym,
        title=f"{norm_sym.split('.')[0] if norm_sym else '盘面'} · {message[:28]}",
        market=market,
    )

    ctx.update(
        gate=market_gate,
        symbol=norm_sym,
        stock=stock_dossier,
        session_id=sid,
        style=style_mode,
        day=td_iso,
        trace=tool_trace,
    )
    yield (
        "gate",
        {
            "run_id": run_id,
            "session_id": sid,
            "resolved_symbol": norm_sym,
            "gate": market_gate,
        },
    )
    for tr in tool_trace:
        yield ("tool_result", tr)
    await asyncio.sleep(0)

    # Unified Stock-Picking Funnel when user asks to mine themes / pick stocks without a locked single symbol
    if user_id and not norm_sym and _has_stock_picking_intent(message):
        yield ("status", {"phase": "tool", "label": "正在核对相关消息、成交和价格…"})
        await asyncio.sleep(0)
        result, prompt_tokens, completion_tokens = await screen_for_chat(
            db,
            run_id=run_id,
            user_id=user_id,
            td_iso=td_iso,
            message=message,
            style_mode=style_mode,
            capital_tier=capital_tier,
            settings=settings,
        )
        matched_picks = result["picks"]
        picking_note = result["note"]
        delivery.prompt_tokens += prompt_tokens
        delivery.completion_tokens += completion_tokens
        tr_pick = {
            "tool": "screen_catalyst_and_theme_picks",
            "label": picking_note,
            "ok": result["state"] != "unavailable",
        }
        tool_trace.append(tr_pick)
        yield ("tool_result", tr_pick)
        yield ("picks", result)
        await asyncio.sleep(0)

    # Retrieve Top-3 anti-drift episodic memories
    mem_res, _ = await asyncio.to_thread(
        execute_tool_call,
        db,
        tool_name="search_user_clips_and_memories",
        arguments={"emotion_stage": market_gate["emotion_stage"]},
        user_id=user_id,
        run_id=run_id,
        market_gate=market_gate,
    )
    memories = list(mem_res.get("memories") or [])
    tr_mem = {
        "tool": "search_user_clips_and_memories",
        "label": f"可参考的同阶段公开复盘 {len(memories)} 条",
        "ok": True,
    }
    tool_trace.append(tr_mem)
    yield ("tool_result", tr_mem)

    ctx["picks"] = matched_picks
    private = await asyncio.to_thread(load_private_stock_context, db, user_id, norm_sym)
    ctx["private"] = private
    ctx["badge"] = [
        key
        for key in ("actual", "paper", "plan", "risk_slots", "rules", "notes", "memories", "lessons")
        if private.get(key)
    ]
    yield "meta", {"private_context_loaded": ctx["badge"], "session_id": sid}
    if not is_current_request_llm_allowed():
        delivery.reason = "quota_budget"
        return
    tier = ctx["tier"]
    if ctx["model_profile_id"] and ctx["model_profile_id"] != "auto":
        plan = resolve_llm_route_plan(tier=tier, settings=settings, db=db, model_profile_id=ctx["model_profile_id"])
        delivery.requested_label = plan.requested_label
        delivery.requested_unavailable_reason = plan.requested_unavailable_reason
        routes = plan.routes
    else:
        routes = resolve_llm_route_chain(tier, settings=settings, db=db)
    chain = [route for route in routes if route[2]]
    if not chain:
        delivery.reason = "no_api_key"
        return
    history = _load_session_history_messages(db, session_id=sid, user_id=user_id, limit=6)
    if ctx["role"] == "analyst" and not session_id and user_id:
        history = load_recent_agent_history(db, user_id, "analyst", norm_sym, limit=6)
    ctx["previous_questions"] = [m.get("content") for m in history if m.get("role") == "user"]
    intent = classify_intent(message, norm_sym)
    if ctx["deep"] and intent == "short_followup":
        intent = "stock_diagnosis" if norm_sym else "market_or_picking"
    ctx["intent"] = intent
    messages = build_messages(
        message,
        ctx["lens"],
        intent,
        history,
        market_gate,
        stock_dossier,
        matched_picks,
        picking_note,
        private,
        memories,
    )
    async for event, value in react(
        db, messages, chain, delivery, deep=ctx["deep"], streaming=ctx["streaming"], ctx=ctx
    ):
        if event == "tool_result":
            tool_trace.append(value)
        yield event, value


async def stream_trading_advisor_chat(
    db: DuckDBClient,
    *,
    user_id: str,
    message: str,
    session_id: str | None = None,
    symbol: str | None = None,
    market: str = "CN_A",
    deep_consult: bool = False,
    lens: str = "balanced",
    settings: Settings | None = None,
    role: str = "trading_advisor",
    streaming: bool = True,
    model_profile_id: str | None = None,
) -> AsyncIterator[str]:
    t0 = time.perf_counter()
    user_id = "" if not user_id or user_id == "user-demo-trader" else user_id
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    delivery = Delivery()
    ctx = dict(
        owner=user_id,
        question=message,
        session_id=session_id,
        symbol=symbol,
        market=market,
        run_id=run_id,
        settings=settings,
        role=role,
        streaming=streaming,
        model_profile_id=model_profile_id,
        lens=lens,
        deep=deep_consult,
        gate={},
        stock={},
        trace=[],
        tier="reasoning" if deep_consult else ("default" if role == "analyst" else "fast"),
    )
    yield _sse_pack("status", {"phase": "init", "label": "正在核对市场阶段和个人限制…"})
    async for kind, value in heartbeats(_prepare(db, ctx, delivery), t0, ADVISOR_TOTAL_BUDGET_S):
        if kind == "failure":
            delivery.reason = value
            delivery.reply = ""
            continue
        yield _sse_pack(kind, value)
        if kind == "tool_result":
            yield _sse_pack("tool_step", value)

    norm_sym = ctx.get("symbol") or ""
    market_gate, stock_dossier = ctx["gate"], ctx["stock"]
    tool_trace, matched_picks = ctx["trace"], ctx.get("picks", [])
    sid, style_mode = ctx["session_id"] or "", ctx.get("style", "short_mainline")
    td_iso = ctx.get("day") or ""
    llm_used = bool(delivery.reply and not delivery.reason)
    engine_mode = ("大模型" if role == "analyst" else "大模型交易参谋") if llm_used else "服务降级"
    metadata = delivery.metadata() if llm_used else Delivery().metadata()
    if llm_used:
        yield _sse_pack("meta", {**metadata, "private_context_loaded": ctx.get("badge", []),
                                "session_id": sid, "engine_mode": engine_mode})
    model_tier_used = ctx["tier"].upper() if llm_used else "ENGINE_B"
    replaced = not llm_used and delivery.emitted
    degraded = None
    cards = []
    memory = None
    verdict_card = None
    if not llm_used:
        if replaced:
            yield _sse_pack("reset", {"label": "回答中断，已清除未完成片段。"})
        degraded = degraded_info(
            delivery.reason or "provider_error", facts_snapshot(market_gate, stock_dossier)
        )
        yield _sse_pack("degraded", degraded)
    else:
        if stock_dossier and db.fetch_scalar("SELECT 1 FROM stock_directory WHERE symbol=?", [norm_sym]):
            cards = action_cards(delivery.block, stock_dossier, market_gate)
        for card in cards:
            yield _sse_pack("action_card", card)
        if user_id:
            memory = memory_prompt(delivery.block, message)
            if memory:
                yield _sse_pack("memory_prompt", memory)
        if deep_consult or ctx["intent"] != "short_followup":
            verdict_card = verdict(delivery.block, market_gate)

    chart = {}
    chan = ctx.get("chan_tool")
    if norm_sym and not chan and ctx.get("chan_requested"):
        chan = await asyncio.to_thread(_default_chan, db, norm_sym, stock_dossier)
    if norm_sym and chan and "anchors" in chan:
        chart = dict(
            chart_anchors=chan["anchors"][:4],
            chan_meta=dict(symbol=norm_sym, period=chan["period"], adjust_mode=chan["adjust_mode"],
                           adj_applied=chan["adj_applied"], summary_cn=chan["overlay_summary_cn"]),
        )
        yield _sse_pack("chart_anchors", chart)

    proposals_created = []
    final_reply = delivery.reply or degraded["reason_cn"]
    if role == "trading_advisor" and sid:
        proposed, action_note = advisor_actions.prepare(
            db, user_id, run_id, message, norm_sym, stock_dossier, market_gate
        )
        if proposed:
            proposals_created.append(proposed)
            yield _sse_pack("proposal", proposed)
        if action_note:
            entry = dict(tool="member_action", label=action_note, ok=proposed is not None)
            tool_trace.append(entry)
            yield _sse_pack("tool_result", entry)

    latency_ms = int((time.perf_counter() - t0) * 1000)
    now = datetime.now(UTC).replace(tzinfo=None)
    try:
        td_obj = date.fromisoformat(td_iso[:10])
    except ValueError:
        td_obj = now.date()
    if user_id and sid:
        db.execute(
            """
            INSERT OR REPLACE INTO agent_runs (
                run_id, session_id, owner_user_id, market, trade_date, run_kind, style_mode,
                symbol, query_text, status, engine_mode, model_tier, brief_title, brief_summary,
                gate_snapshot_json, steps_json, tool_trace_json, personas_debate_json,
                source_stats_json, latency_ms, started_at, finished_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                run_id,
                sid,
                user_id,
                market,
                td_obj,
                "USER_CHAT",
                style_mode,
                norm_sym,
                message[:480],
                "COMPLETED",
                engine_mode,
                model_tier_used,
                f"参谋会诊 · {norm_sym.split('.')[0] if norm_sym else '主线盘面'}",
                final_reply[:1900],
                json.dumps(market_gate, ensure_ascii=False),
                "[]",
                json.dumps(tool_trace, ensure_ascii=False),
                json.dumps(delivery.views, ensure_ascii=False),
                json.dumps(
                    {
                        **metadata,
                        "thought": delivery.thought,
                        "sources": delivery.sources,
                        "lens": lens,
                        "deep_consult": deep_consult,
                    },
                    ensure_ascii=False,
                ),
                latency_ms,
                now - timedelta(milliseconds=latency_ms),
                now,
            ],
        )

    finalize_ai_usage(
        db,
        agent_role=role,
        user_id=user_id or None,
        symbol=norm_sym,
        llm_used=llm_used,
        model_name=delivery.model if llm_used else "",
        usage_legs=delivery.usage_legs if llm_used else None,
        engine_mode=engine_mode,
        prompt_tokens=delivery.prompt_tokens if llm_used else 0,
        completion_tokens=delivery.completion_tokens if llm_used else 0,
        status_str="OK",
        latency_ms=latency_ms,
        settings=settings,
    )
    yield _sse_pack(
        "done",
        dict(
            run_id=run_id,
            session_id=sid,
            resolved_symbol=norm_sym,
            name=stock_dossier.get("name"),
            engine_mode=engine_mode,
            model_tier=model_tier_used,
            latency_ms=latency_ms,
            proposals=proposals_created,
            picks=matched_picks,
            verdict_card=verdict_card,
            allow_new_buy=bool(market_gate.get("allow_new_buy") and not market_gate.get("hard_vetoes")),
            reply=final_reply,
            replaced=replaced,
            llm_used=llm_used,
            lens=lens,
            deep_consult=deep_consult,
            private_context_loaded=ctx.get("badge", []),
            sources=delivery.sources,
            thought=delivery.thought if llm_used else "",
            tool_steps=tool_trace,
            debate_views=delivery.views if llm_used else [],
            action_cards=cards,
            memory_prompt=memory,
            truncated=delivery.truncated,
            degraded=bool(degraded),
            degraded_info=degraded,
            **chart,
            **metadata,
        ),
    )
