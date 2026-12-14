"""Native Lightweight ReAct Tool-Calling Runtime + True Token-Level SSE Streaming.

Implements ADR-005 Layer 1 (Hard Risk Gate) + Layer 2 (Native httpx Streaming ReAct Tool-Calling, max 6 steps)
+ Layer 3 (Conditional 5-Persona Debate & 4-Section Chinese Contract) + Engine B Progressive Fallback.
Streams structured SSE events: status | gate | tool_call | tool_result | persona_view | picks | delta | proposal | done.
"""

from __future__ import annotations

import asyncio
import json
import ssl
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import certifi
import httpx

from app.config import Settings
from app.domains.copilot.metering import (
    finalize_ai_usage,
    is_current_request_llm_allowed,
)
from app.domains.intel.baseline_seed import _latest_db_trade_date
from app.domains.trading_agent import advisor_actions
from app.domains.trading_agent.advisor_context import _get_or_create_session, _load_session_history_messages
from app.domains.trading_agent.advisor_screen import _has_stock_picking_intent, screen_for_chat
from app.domains.trading_agent.advisor_stream import _stream_llm_step
from app.domains.trading_agent.advisor_views import (
    _build_engine_b_four_section_reply,
    _build_persona_debate_views,
    _build_structured_verdict_card,
    _format_gate_for_llm,
)
from app.domains.trading_agent.funnel_engine import get_current_market_gate
from app.domains.trading_agent.personas_loader import with_stock_limits
from app.domains.trading_agent.playbook_loader import format_playbooks_prompt_block
from app.domains.trading_agent.tool_registry import (
    TOOL_DISPLAY_LABELS,
    execute_tool_call,
    get_openai_tool_schemas,
    infer_symbol_from_text,
)
from app.services.llm_config_service import resolve_llm_for_tier
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

MAX_REACT_STEPS = 6


def _sse_pack(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def stream_trading_advisor_chat(
    db: DuckDBClient,
    *,
    user_id: str,
    message: str,
    session_id: str | None = None,
    symbol: str | None = None,
    market: str = "CN_A",
    deep_consult: bool = False,
    settings: Settings | None = None,
) -> AsyncIterator[str]:
    """Stream Layer 1 + Layer 2 (True Streaming ReAct) + Layer 3 (Personas) Trading Consultation over SSE."""
    t0 = time.perf_counter()
    run_id = f"run_{uuid.uuid4().hex[:12]}"

    # Flush SSE headers immediately so browser displays live progress without waiting
    yield _sse_pack("status", {"phase": "init", "label": "正在核对市场阶段和个人限制…"})
    await asyncio.sleep(0)

    td_iso = _latest_db_trade_date(db, settings)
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
    market_gate = get_current_market_gate(
        db,
        trade_date=td_iso,
        capital_tier=capital_tier,
        max_single_pos_pct=max_single,
    )

    stock_dossier: dict[str, Any] | None = None
    tool_trace: list[dict[str, Any]] = []
    proposals_created: list[dict[str, Any]] = []
    matched_picks: list[dict[str, Any]] = []
    picking_note = ""
    total_prompt_tokens = 0
    total_completion_tokens = 0

    if norm_sym:
        yield _sse_pack(
            "status",
            {"phase": "dossier", "label": f"正在调取 {norm_sym.split('.')[0]} 实时K线、筹码峰与龙虎榜..."},
        )
        await asyncio.sleep(0)
        res_d, _ = execute_tool_call(
            db,
            tool_name="get_stock_full_dossier",
            arguments={"symbol": norm_sym},
            user_id=user_id,
            run_id=run_id,
            market_gate=market_gate,
        )
        stock_dossier = res_d
        observed_day = res_d.get("as_of")
        current = bool(observed_day and observed_day == td_iso and res_d.get("quote_available"))
        name = res_d.get("name") or norm_sym.split(".")[0]
        label = f"{name} · {observed_day} 日线 {res_d.get('observations')} 根" if observed_day else f"{name} · 日线待补"
        tool_trace.append({"tool": "get_stock_full_dossier", "label": label, "ok": current})
        if current:
            market_gate = with_stock_limits(
                market_gate, emotion_stage=market_gate["emotion_stage"],
                index_regime=market_gate["index_regime"], capital_tier=capital_tier,
                max_single_pos_pct=max_single, stock_ret_10d=res_d.get("ret_10d"),
                anomaly_risk=str(res_d.get("anomaly_risk") or ""),
                anomaly_room_pct=res_d.get("anomaly_room_pct"), crowd_score=res_d.get("crowd_score"),
                crowd_label=str(res_d.get("crowd_label") or ""), lhb_profile=str(res_d.get("lhb_profile") or ""),
                auction_open_pct=(res_d.get("auction_snapshot") or {}).get("auc_pct_chg"),
            )
        else:
            market_gate["allow_new_buy"] = False
            market_gate["hard_vetoes"] = [
                "缺少同日个股行情，暂停制定新计划", *(market_gate.get("hard_vetoes") or []),
            ]

    sid = _get_or_create_session(
        db,
        user_id=user_id,
        session_id=session_id,
        symbol=norm_sym,
        title=f"{norm_sym.split('.')[0] if norm_sym else '盘面'} · {message[:28]}",
        market=market,
    )

    yield _sse_pack(
        "gate",
        {
            "run_id": run_id,
            "session_id": sid,
            "resolved_symbol": norm_sym,
            "gate": market_gate,
        },
    )
    for tr in tool_trace:
        yield _sse_pack("tool_result", tr)
    await asyncio.sleep(0)

    # Unified Stock-Picking Funnel when user asks to mine themes / pick stocks without a locked single symbol
    if not norm_sym and _has_stock_picking_intent(message):
        yield _sse_pack("status", {"phase": "picking", "label": "正在核对相关消息、成交和价格…"})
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
        total_prompt_tokens += prompt_tokens
        total_completion_tokens += completion_tokens
        tr_pick = {
            "tool": "screen_catalyst_and_theme_picks",
            "label": picking_note,
            "ok": result["state"] != "unavailable",
        }
        tool_trace.append(tr_pick)
        yield _sse_pack("tool_result", tr_pick)
        yield _sse_pack("picks", result)
        await asyncio.sleep(0)

    # Retrieve Top-3 anti-drift episodic memories
    mem_res, _ = execute_tool_call(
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
    yield _sse_pack("tool_result", tr_mem)

    # Layer 3 conditional multi-persona consultation
    need_debate = (
        deep_consult
        or bool(market_gate.get("hard_vetoes"))
        or any(k in message for k in ("会诊", "买点", "计划", "分歧", "反核", "接力", "低吸", "选股", "好票"))
    )
    persona_views = _build_persona_debate_views(market_gate, stock_dossier, deep_consult=need_debate)
    for pv in persona_views:
        yield _sse_pack("persona_view", pv)
    await asyncio.sleep(0)

    # Layer 2: True Token-by-Token Streaming OpenAI-compatible ReAct Loop (with Quant Rule View progressive fallback)
    tier = "reasoning" if need_debate else "fast"
    base_url, model, api_key = resolve_llm_for_tier(tier, settings=settings, db=db)
    final_reply = ""
    streamed_any_delta = False
    engine_mode = "量化规则视图"
    model_tier_used = "ENGINE_B"

    if api_key and is_current_request_llm_allowed():
        yield _sse_pack("status", {"phase": "llm", "label": "参谋正在实时推演并输出会诊结论..."})
        await asyncio.sleep(0)
        clean_gate = _format_gate_for_llm(market_gate)
        playbook_block = format_playbooks_prompt_block(str(market_gate.get("emotion_stage") or ""), "stock")
        picks_brief = [
            {
                "代码": p["symbol"],
                "名称": p["name"],
                "分级": p["grade"],
                "逻辑": p["conviction_summary"],
                "低吸区间": f"{p['strike_low']}~{p['strike_high']}",
                "止损位": p["stop_price"],
                "目标位": p["target_price"],
            }
            for p in matched_picks[:4]
        ]
        system_prompt = (
            "你是 A 股投研助手。区分事实、支持理由、反方检查和证据缺口。标明行情日期，未提供的数据不推测。"
            "你只能核对资料，不得声称已创建、批准、修改任何计划或提醒。是否生成待确认建议由系统核对用户原话。"
            "必须严格遵守当前盘面仓位上限与排雷警示，绝对不可编造股票代码或虚假价格。"
            "全程使用地道纯股民中文（如5日线、分时均价线、筹码密集峰、缩量回踩、弱转强、封单承接），"
            "严禁出现任何英文研发代号、规则编号或技术缩写词。\n"
            f"{playbook_block}\n"
            "回复必须清晰包含四个小节标题：### 【天时定调】、### 【主派研判】、### 【流派分歧】、### 【风控红线】。\n"
            f"当前风控快照：{json.dumps(clean_gate, ensure_ascii=False)}\n"
            f"历史复盘前车之鉴（仅供参考，不得突破硬风控上限）：{json.dumps(memories[:3], ensure_ascii=False)}"
        )
        user_ctx_parts = [
            f"锁定个股数据：{json.dumps(stock_dossier, ensure_ascii=False)}"
            if stock_dossier
            else "当前未单独锁定单只个股",
        ]
        if picks_brief:
            user_ctx_parts.append(f"站内已核验候选股池：{json.dumps(picks_brief, ensure_ascii=False)}")
        elif picking_note:
            user_ctx_parts.append(f"筛选结果：{picking_note} 不得补写候选标的或价格。")
        user_ctx_parts.append(f"用户提问：{message}")

        history_msgs = _load_session_history_messages(db, session_id=sid, user_id=user_id, limit=6)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            *history_msgs,
            {"role": "user", "content": "\n".join(user_ctx_parts)},
        ]
        tools = [schema for schema in get_openai_tool_schemas(market)
                 if schema["function"]["name"] in advisor_actions.READERS]
        url = f"{base_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

        try:
            async with httpx.AsyncClient(timeout=38.0, verify=ssl.create_default_context(cafile=certifi.where())) as client:
                for _step in range(MAX_REACT_STEPS):
                    step_payload: dict[str, Any] = {
                        "model": model,
                        "temperature": 0.3,
                        "messages": messages,
                    }
                    if tools:
                        step_payload["tools"] = tools
                        step_payload["tool_choice"] = "auto"

                    step_content = ""
                    step_tcs: list[dict[str, Any]] = []
                    step_http_err = False

                    async for ev in _stream_llm_step(client, url=url, headers=headers, payload=step_payload):
                        if ev["kind"] == "http_error":
                            step_http_err = True
                            break
                        if ev["kind"] == "reasoning_active":
                            yield _sse_pack(
                                "status",
                                {"phase": "reasoning", "label": "正在深度推演多空预期差与风控边界..."},
                            )
                        elif ev["kind"] == "delta":
                            streamed_any_delta = True
                            yield _sse_pack("delta", {"text": ev["text"]})
                        elif ev["kind"] == "step_complete":
                            step_content = ev["content"]
                            step_tcs = ev["tool_calls"]
                            total_prompt_tokens += int(ev.get("prompt_tokens") or 0)
                            total_completion_tokens += int(ev.get("completion_tokens") or 0)

                    # Fallback if upstream model endpoint rejects `tools` + `stream` together
                    if step_http_err and tools and _step == 0 and not streamed_any_delta:
                        tools = []
                        continue
                    if step_http_err:
                        break

                    if not step_tcs:
                        final_reply = step_content.strip()
                        if final_reply:
                            engine_mode = "大模型交易参谋"
                            model_tier_used = tier.upper()
                        break

                    messages.append(
                        {
                            "role": "assistant",
                            "content": step_content or None,
                            "tool_calls": step_tcs[:3],
                        }
                    )
                    for tc in step_tcs[:3]:
                        fn = tc.get("function") or {}
                        tname = str(fn.get("name") or "")
                        try:
                            targs = json.loads(fn.get("arguments") or "{}")
                        except Exception:
                            targs = {}
                        if tname not in advisor_actions.READERS:
                            tres = {"error": "对话仅能查阅资料，无法代替用户创建或确认操作"}
                        else:
                            cn_label = TOOL_DISPLAY_LABELS[tname]
                            yield _sse_pack("status", {"phase": "tool", "label": f"正在{cn_label}…"})
                            yield _sse_pack("tool_call", {"tool": tname, "label": cn_label})
                            tres, _ = execute_tool_call(
                                db,
                                tool_name=tname,
                                arguments=targs if isinstance(targs, dict) else {},
                                user_id=user_id,
                                run_id=run_id,
                                market_gate=market_gate,
                            )
                            ok = "error" not in tres and not tres.get("blocked")
                            tr_item = {"tool": tname, "label": cn_label if ok else f"{cn_label}未完成", "ok": ok}
                            tool_trace.append(tr_item)
                            yield _sse_pack("tool_result", tr_item)
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": str(tc.get("id") or f"tc_{uuid.uuid4().hex[:8]}"),
                                "content": json.dumps(tres, ensure_ascii=False)[:1800],
                            }
                        )
                    await asyncio.sleep(0)
        except Exception:
            if not streamed_any_delta:
                final_reply = ""

    # A model tool call cannot provide consent. Reparse the original member request only.
    proposed, action_note = advisor_actions.prepare(
        db, user_id, run_id, message, norm_sym, stock_dossier, market_gate,
    )
    if proposed:
        proposals_created.append(proposed)
        yield _sse_pack("proposal", proposed)
    if action_note:
        entry = {"tool": "member_action", "label": action_note, "ok": proposed is not None}
        tool_trace.append(entry)
        yield _sse_pack("tool_result", entry)

    # A partial model answer or interim tool commentary cannot be delivered as a rules report.
    replaced = not final_reply and streamed_any_delta
    if not final_reply:
        if replaced:
            yield _sse_pack("reset", {"label": "模型解读未完成，改用规则核验。"})
        final_reply = _build_engine_b_four_section_reply(
            message=message,
            market_gate=market_gate,
            stock_dossier=stock_dossier,
            persona_views=persona_views,
            memories=memories,
            matched_picks=matched_picks,
            picking_note=picking_note,
        )
        chunk_size = 24
        for i in range(0, len(final_reply), chunk_size):
            yield _sse_pack("delta", {"text": final_reply[i : i + chunk_size]})
            await asyncio.sleep(0.01)

    if action_note:
        note_text = "\n\n**行动核对** " + action_note
        final_reply += note_text
        yield _sse_pack("delta", {"text": note_text})

    latency_ms = int((time.perf_counter() - t0) * 1000)
    now = datetime.now(UTC).replace(tzinfo=None)
    try:
        td_obj = date.fromisoformat(td_iso[:10])
    except ValueError:
        td_obj = now.date()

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
            json.dumps(persona_views, ensure_ascii=False),
            "{}",
            latency_ms,
            now - timedelta(milliseconds=latency_ms),
            now,
        ],
    )
    llm_used = model_tier_used != "ENGINE_B"
    finalize_ai_usage(
        db,
        agent_role="trading_advisor",
        user_id=user_id or None,
        symbol=norm_sym,
        llm_used=llm_used,
        model_name=model if llm_used else "engine_b",
        engine_mode=engine_mode,
        prompt_tokens=total_prompt_tokens if llm_used else 0,
        completion_tokens=total_completion_tokens if llm_used else 0,
        status_str="OK",
        latency_ms=latency_ms,
        settings=settings,
    )

    verdict_card = _build_structured_verdict_card(market_gate, stock_dossier, matched_picks)
    yield _sse_pack(
        "done",
        {
            "run_id": run_id,
            "session_id": sid,
            "resolved_symbol": norm_sym,
            "engine_mode": engine_mode,
            "model_tier": model_tier_used,
            "latency_ms": latency_ms,
            "proposals": proposals_created,
            "picks": matched_picks,
            "verdict_card": verdict_card,
            "reply": final_reply,
            "replaced": replaced,
        },
    )
