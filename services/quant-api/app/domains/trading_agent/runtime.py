"""Native Lightweight ReAct Tool-Calling Runtime + True Token-Level SSE Streaming.

Implements ADR-005 Layer 1 (Hard Risk Gate) + Layer 2 (Native httpx Streaming ReAct Tool-Calling, max 6 steps)
+ Layer 3 (Conditional 5-Persona Debate & 4-Section Chinese Contract) + Engine B Progressive Fallback.
Streams structured SSE events: status | gate | tool_call | tool_result | persona_view | picks | delta | proposal | done.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any

import certifi
import httpx

from app.config import Settings
from app.domains.copilot.metering import (
    extract_usage_from_response,
    finalize_ai_usage,
    is_current_request_llm_allowed,
)
from app.domains.intel.baseline_seed import _latest_db_trade_date
from app.domains.trading_agent.collector_service import collect_multilayer_intel
from app.domains.trading_agent.funnel_engine import get_current_market_gate, run_hybrid_funnel
from app.domains.trading_agent.personas_loader import evaluate_hard_risk_gate
from app.domains.trading_agent.playbook_loader import format_playbooks_prompt_block
from app.domains.trading_agent.tool_registry import (
    TOOL_DISPLAY_LABELS,
    create_validated_proposal,
    execute_tool_call,
    get_openai_tool_schemas,
    humanize_arb_rule_id,
    infer_symbol_from_text,
)
from app.services.llm_config_service import resolve_llm_for_tier
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

MAX_REACT_STEPS = 6

_PICKING_INTENT_KEYWORDS = (
    "选股",
    "找票",
    "好票",
    "推荐",
    "哪些股",
    "哪些票",
    "什么票",
    "什么股",
    "核心股",
    "前排股",
    "标的",
    "深挖",
    "受益",
    "筛出",
    "筛选",
    "主线",
    "催化",
    "算力",
    "液冷",
    "光模块",
    "固态",
    "机器人",
    "芯片",
    "半导体",
    "华为",
    "低空",
    "消费电子",
    "医药",
    "大消费",
    "消费",
    "百货",
    "零售",
    "商超",
    "食品",
    "白酒",
    "餐饮",
    "旅游",
    "免税",
    "水产",
    "渔业",
    "红利",
    "高股息",
)


def _sse_pack(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _has_stock_picking_intent(message: str) -> bool:
    txt = (message or "").strip()
    return any(k in txt for k in _PICKING_INTENT_KEYWORDS)


def _format_gate_for_llm(market_gate: dict[str, Any]) -> dict[str, Any]:
    """Sanitize market_gate into pure Chinese keys/values so LLM never echoes internal ARB codes."""
    return {
        "情绪阶段": market_gate.get("emotion_stage", "混沌"),
        "指数环境": market_gate.get("index_regime", ""),
        "风控纪律": humanize_arb_rule_id(str(market_gate.get("arbitration_rule_id") or "")),
        "建议总仓上限": f"{market_gate.get('position_cap_pct', 30)}%",
        "单票仓位上限": f"{market_gate.get('single_pos_cap_pct', 25)}%",
        "允许新开买点": "是" if market_gate.get("allow_new_buy", True) else "否（防守控仓）",
        "操盘总基调": market_gate.get("arbitration_decision", ""),
        "硬性排雷警示": list(market_gate.get("hard_vetoes") or []),
    }


def _build_persona_debate_views(
    market_gate: dict[str, Any],
    stock_dossier: dict[str, Any] | None,
    *,
    deep_consult: bool = False,
) -> list[dict[str, Any]]:
    """Build grounded Dual-Perspective Hard-Core Debate Views (Attack vs Cold-Blooded Risk)."""
    stage = str(market_gate.get("emotion_stage") or "混沌")
    cap = int(market_gate.get("position_cap_pct") or 30)
    allow_buy = bool(market_gate.get("allow_new_buy", True))
    vetoes = list(market_gate.get("hard_vetoes") or [])

    if stock_dossier and not stock_dossier.get("error"):
        nm = str(stock_dossier.get("name") or "")
        code = str(stock_dossier.get("symbol") or "").split(".")[0]
        px = safe_float(stock_dossier.get("price"), 0.0)
        chg = safe_float(stock_dossier.get("pct_chg"), 0.0)
        ma5 = safe_float(stock_dossier.get("ma5"), px)
        ma10 = safe_float(stock_dossier.get("ma10"), px)
        ret10 = safe_float(stock_dossier.get("ret_10d"), 0.0)
        crowd = str(stock_dossier.get("crowd_label") or "常态关注")
        lhb = str(stock_dossier.get("lhb_profile") or "暂无最新龙虎榜")
        anom_risk = str(stock_dossier.get("anomaly_risk") or "SAFE")
        sym_lbl = f"{nm}({code})"
        auc = stock_dossier.get("auction_snapshot") or {}
        auc_txt = (
            f"，早盘竞价 {safe_float(auc.get('auc_pct_chg')):+.2f}% / 量比 {safe_float(auc.get('auc_vol_ratio')):.1f}倍"
            if auc
            else ""
        )
        bull_view = (
            f"{sym_lbl} 现价 {px:.2f}（{chg:+.2f}%）{auc_txt}。"
            + (
                f"若次日早盘温和承接并站稳 5 日线 {ma5:.2f} 上方，可控制总仓 {cap}% 内分批低吸博弈。"
                if allow_buy
                else f"当前「{stage}」周期仓位上限 {cap}%，仅作为核心主线承接观察样本，不重仓盲目出手。"
            )
        )
        bear_risk = (
            f"10日涨幅 {ret10:+.1f}% · 异动风险 {anom_risk} · 舆情「{crowd}」 · 龙虎榜「{lhb}」。"
            + (f"触发硬风控：{'；'.join(vetoes[:2])}。" if vetoes else f"一旦有效跌破 10 日线 {ma10:.2f} 或竞价高开超 6% 乏力，严禁接飞刀。")
        )
    else:
        bull_view = f"当前处于「{stage}」周期（总仓上限 {cap}%），" + (
            "聚焦主线核心前排与竞价 +1%~+4.5% 温和放量弱转强承接。"
            if allow_buy
            else "以防守控仓为主，仅观察高辨识度活口分歧承接，严禁追高。"
        )
        bear_risk = (
            f"警惕风险：{'；'.join(vetoes[:2])}"
            if vetoes
            else "防范后排无带动性杂毛冲高回落与高位一致高开砸盘，严格执行单票 <= 25% 与破位止损。"
        )

    views = [
        {
            "persona_id": "bull_attack",
            "display_name": "多头进攻视角（主线与赔率）",
            "archetype_label": "量化触发 · 温和承接",
            "stance": "聚焦试错" if allow_buy else "谨慎观察",
            "view": bull_view,
        },
        {
            "persona_id": "bear_defense",
            "display_name": "冷血风控视角（反方排雷与证伪）",
            "archetype_label": "异动红线 · 对手盘证伪",
            "stance": "坚决回避" if vetoes or not allow_buy else "严控止损",
            "view": bear_risk,
        },
    ]
    if deep_consult:
        views[0]["stance"] = "主线精选" if allow_buy else "防守控仓"
    return views


def _build_structured_verdict_card(
    market_gate: dict[str, Any],
    stock_dossier: dict[str, Any] | None,
    matched_picks: list[dict[str, Any]],
) -> dict[str, str]:
    """Return structured 4-element verdict card (`stance/trigger_zone/invalidation_rule/bear_risk`)."""
    allow_buy = bool(market_gate.get("allow_new_buy", True))
    vetoes = list(market_gate.get("hard_vetoes") or [])
    stage = str(market_gate.get("emotion_stage") or "混沌")

    if vetoes or not allow_buy:
        stance = "回避" if vetoes else "观望"
    elif stock_dossier and not stock_dossier.get("error"):
        px = safe_float(stock_dossier.get("price"), 0.0)
        ma10 = safe_float(stock_dossier.get("ma10"), px)
        stance = "做" if px >= ma10 > 0 else "观望"
    elif matched_picks:
        stance = "做" if matched_picks[0].get("grade") in ("S", "A") else "观望"
    else:
        stance = "观望"

    if stock_dossier and not stock_dossier.get("error"):
        px = safe_float(stock_dossier.get("price"), 0.0)
        ma5 = safe_float(stock_dossier.get("ma5"), px)
        ma10 = safe_float(stock_dossier.get("ma10"), px)
        lo = round(min(ma5, ma10) * 0.99, 2) if px > 0 else 0.0
        hi = round(max(ma5, px * 1.01), 2) if px > 0 else 0.0
        trigger_zone = f"低吸区间 {lo:.2f}~{hi:.2f} / 次日竞价 +1.0%~+4.5% 放量承接" if lo > 0 else "次日竞价温和放量承接确认"
        invalidation_rule = f"有效跌破 {round(ma10 * 0.97, 2):.2f} 或早盘高开>6%放量砸破分时均价线" if ma10 > 0 else "跌破分时均价线且30分钟无法收回"
        bear_risk = (
            "；".join(vetoes[:2])
            if vetoes
            else f"当前舆情「{stock_dossier.get('crowd_label') or '常态'}」，10日累计 {safe_float(stock_dossier.get('ret_10d')):+.1f}%，严防一致性兑现砸盘。"
        )
    elif matched_picks:
        p0 = matched_picks[0]
        trigger_zone = f"{p0.get('name', '')} 低吸区间 {safe_float(p0.get('strike_low')):.2f}~{safe_float(p0.get('strike_high')):.2f}"
        invalidation_rule = f"跌破止损线 {safe_float(p0.get('stop_price')):.2f} 无条件离场"
        bear_risk = str((p0.get("risk_counterpoints") or ["注意板块持续性与次日承接强度"])[0])
    else:
        trigger_zone = f"等待「{stage}」周期确认且主线核心温和放量转强"
        invalidation_rule = "主线前排炸板率飙升或跌破10日均线"
        bear_risk = "；".join(vetoes[:2]) if vetoes else "无板块带动度的孤立脉冲极易次日低开埋人"

    return {
        "stance": stance,
        "trigger_zone": trigger_zone,
        "invalidation_rule": invalidation_rule,
        "bear_risk": bear_risk,
    }


def _load_session_history_messages(
    db: DuckDBClient,
    *,
    session_id: str,
    user_id: str,
    limit: int = 6,
) -> list[dict[str, str]]:
    """Load recent completed multi-turn Q&A pairs for `session_id` to prevent amnesia."""
    if not session_id or not user_id:
        return []
    rows = db.fetchall_dicts(
        """
        SELECT query_text, brief_summary
        FROM agent_runs
        WHERE session_id = ? AND owner_user_id = ? AND status = 'COMPLETED'
          AND TRIM(COALESCE(query_text, '')) != '' AND TRIM(COALESCE(brief_summary, '')) != ''
        ORDER BY started_at DESC
        LIMIT ?
        """,
        [session_id, user_id, max(1, min(10, limit))],
    )
    msgs: list[dict[str, str]] = []
    for r in reversed(rows):
        q = str(r.get("query_text") or "").strip()[:400]
        a = str(r.get("brief_summary") or "").strip()[:900]
        if q and a:
            msgs.append({"role": "user", "content": q})
            msgs.append({"role": "assistant", "content": a})
    return msgs


def _build_engine_b_four_section_reply(
    *,
    message: str,
    market_gate: dict[str, Any],
    stock_dossier: dict[str, Any] | None,
    persona_views: list[dict[str, Any]],
    memories: list[dict[str, Any]],
    matched_picks: list[dict[str, Any]] | None = None,
) -> str:
    """100% deterministic pure-Chinese 4-section consultation reply (zero English ARB codes)."""
    stage = market_gate["emotion_stage"]
    idx_reg = market_gate["index_regime"]
    cap = market_gate["position_cap_pct"]
    rule_cn = humanize_arb_rule_id(str(market_gate.get("arbitration_rule_id") or ""))
    decision = market_gate["arbitration_decision"]
    conflict = market_gate["explicit_conflict_disclosure"]
    vetoes = market_gate.get("hard_vetoes") or []

    lines = [
        f"### 【天时定调】{stage} · {idx_reg}（建议总仓 ≤{cap}%）",
        f"- 当前执行 **{rule_cn}**：{decision}",
    ]
    if stock_dossier and not stock_dossier.get("error"):
        px = safe_float(stock_dossier.get("price"), 0.0)
        chg = safe_float(stock_dossier.get("pct_chg"), 0.0)
        ma5 = safe_float(stock_dossier.get("ma5"), px)
        ma10 = safe_float(stock_dossier.get("ma10"), px)
        lhb = str(stock_dossier.get("lhb_profile") or "暂无最新龙虎榜")
        crowd = str(stock_dossier.get("crowd_label") or "常态关注")
        code_short = str(stock_dossier.get("symbol") or "").split(".")[0]
        lines.append(
            f"- 标的盘面核验：**{stock_dossier.get('name')}（{code_short}）** 现价 **{px:.2f}**（{chg:+.2f}%），"
            f"5日线 {ma5:.2f} / 10日线 {ma10:.2f}，舆情「{crowd}」，龙虎榜「{lhb}」。"
        )

    lines.append("")
    lines.append("### 【主派研判】")
    if matched_picks:
        for pk in matched_picks[:3]:
            code_short = str(pk.get("symbol") or "").split(".")[0]
            grade_lbl = "S级重点" if pk.get("grade") == "S" else "A级关注" if pk.get("grade") == "A" else "观察"
            lines.append(
                f"- **{pk.get('name')}（{code_short} · {grade_lbl}）**：{pk.get('conviction_summary', '')} "
                f"参考低吸 **{safe_float(pk.get('strike_low')):.2f}~{safe_float(pk.get('strike_high')):.2f}**，"
                f"纪律止损 **{safe_float(pk.get('stop_price')):.2f}**。"
            )
    for pv in persona_views[:2]:
        lines.append(f"- **{pv['display_name']}**：{pv['view']}")
    if memories:
        m0 = memories[0]
        lines.append(f"- **历史复盘参考**：{m0.get('title', '')} — {m0.get('lesson_text', '')}")

    lines.append("")
    lines.append("### 【流派分歧】")
    lines.append(f"- {conflict or '进攻弹性与防守确定性存在博弈，优先以当日分时均价线承接与板块涨停活口为准。'}")

    lines.append("")
    lines.append("### 【风控红线】")
    if vetoes:
        for v in vetoes[:3]:
            lines.append(f"- **硬性风控警示**：{v}")
    else:
        lines.append(
            f"- 单票仓位不超过 **{market_gate.get('single_pos_cap_pct', 25)}%**，次日早盘竞价不及预期或收盘有效跌破10日线果断止损，绝不盲目补仓摊平。"
        )
    if "反核" in message and stage in ("退潮", "混沌"):
        lines.append("- **针对你的提问**：退潮与混沌期严禁水下反核抄底，先管住手等待主升共振信号。")

    return "\n".join(lines)


def _get_or_create_session(
    db: DuckDBClient,
    *,
    user_id: str,
    session_id: str | None,
    symbol: str,
    title: str,
    market: str = "CN_A",
) -> str:
    now = datetime.now(UTC).replace(tzinfo=None)
    if session_id:
        row = db.fetchone_dict(
            "SELECT session_id FROM agent_sessions WHERE session_id = ? AND user_id = ?",
            [session_id, user_id],
        )
        if row:
            db.execute("UPDATE agent_sessions SET last_message_at = ? WHERE session_id = ?", [now, session_id])
            return session_id
    sid = f"ses_{uuid.uuid4().hex[:12]}"
    if user_id:
        db.execute(
            """
            INSERT INTO agent_sessions (session_id, user_id, market, asset_class, symbol, title, active_personas_json, last_message_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [sid, user_id, market, "EQUITY", symbol, title[:100], "[]", now, now],
        )
    return sid


async def _stream_llm_step(
    client: httpx.AsyncClient,
    *,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
) -> AsyncIterator[dict[str, Any]]:
    """Consume one OpenAI-compatible streaming Chat Completions step, yielding live deltas & assembled tool_calls."""
    tool_calls_acc: dict[int, dict[str, str]] = {}
    content_parts: list[str] = []
    emitted_reasoning_hint = False
    raw_usage: dict[str, Any] | None = None
    prompt_chars = sum(len(str(m.get("content") or "")) for m in (payload.get("messages") or []))

    for include_usage in (True, False):
        req_payload = {**payload, "stream": True}
        if include_usage:
            req_payload["stream_options"] = {"include_usage": True}

        retry_no_opts = False
        async with client.stream("POST", url, headers=headers, json=req_payload) as resp:
            if resp.status_code == 400 and include_usage:
                retry_no_opts = True
            elif resp.status_code != 200:
                yield {"kind": "http_error", "status_code": resp.status_code}
                return
            else:
                async for raw_line in resp.aiter_lines():
                    line = raw_line.strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        if data_str == "[DONE]":
                            break
                        continue
                    try:
                        chunk = json.loads(data_str)
                    except Exception:
                        continue

                    if isinstance(chunk.get("usage"), dict):
                        raw_usage = chunk["usage"]

                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}

                    reasoning_piece = delta.get("reasoning_content")
                    if reasoning_piece and not emitted_reasoning_hint and not content_parts:
                        emitted_reasoning_hint = True
                        yield {"kind": "reasoning_active"}

                    content_piece = delta.get("content")
                    if content_piece:
                        txt = str(content_piece)
                        content_parts.append(txt)
                        yield {"kind": "delta", "text": txt}

                    tc_deltas = delta.get("tool_calls") or []
                    for tc in tc_deltas:
                        idx = int(tc.get("index") or 0)
                        entry = tool_calls_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                        if tc.get("id"):
                            entry["id"] = str(tc["id"])
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            entry["name"] += str(fn["name"])
                        if fn.get("arguments"):
                            entry["arguments"] += str(fn["arguments"])
        if retry_no_opts:
            continue
        break

    assembled_tcs = [
        {
            "id": v["id"] or f"tc_{uuid.uuid4().hex[:8]}",
            "type": "function",
            "function": {"name": v["name"], "arguments": v["arguments"] or "{}"},
        }
        for _, v in sorted(tool_calls_acc.items())
        if v["name"]
    ]
    comp_text = "".join(content_parts)
    p_tok, c_tok, _ = extract_usage_from_response(
        {"usage": raw_usage} if raw_usage else None,
        prompt_chars=prompt_chars,
        completion_chars=len(comp_text) + sum(len(t["function"]["arguments"]) for t in assembled_tcs),
    )
    yield {
        "kind": "step_complete",
        "content": comp_text,
        "tool_calls": assembled_tcs,
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
    }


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
    yield _sse_pack("status", {"phase": "init", "label": "正在校验今日盘面水温与仓位风控线..."})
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
    matched_catalysts: list[dict[str, Any]] = []
    total_prompt_tokens = 0
    total_completion_tokens = 0

    if norm_sym:
        yield _sse_pack("status", {"phase": "dossier", "label": f"正在调取 {norm_sym.split('.')[0]} 实时K线、筹码峰与龙虎榜..."})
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
        nm_disp = f"{res_d.get('name', '')}({norm_sym.split('.')[0]})" if "error" not in res_d else norm_sym
        tr_dossier = {
            "tool": "get_stock_full_dossier",
            "label": f"已核验 {nm_disp} 量价均线、龙虎榜与拥挤度",
            "ok": "error" not in res_d,
        }
        tool_trace.append(tr_dossier)
        if "error" not in res_d:
            market_gate = evaluate_hard_risk_gate(
                emotion_stage=market_gate["emotion_stage"],
                index_regime=market_gate["index_regime"],
                capital_tier=capital_tier,
                max_single_pos_pct=max_single,
                anomaly_risk=str(res_d.get("anomaly_risk") or "SAFE"),
                anomaly_room_pct=safe_float(res_d.get("anomaly_room_pct"), 100.0),
                crowd_score=int(res_d.get("crowd_score") or 0),
                crowd_label=str(res_d.get("crowd_label") or ""),
                lhb_profile=str(res_d.get("lhb_profile") or ""),
                zt_cnt=int(market_gate.get("zt_cnt") or 0),
                dt_cnt=int(market_gate.get("dt_cnt") or 0),
                break_rate=safe_float(market_gate.get("break_rate"), 0.0),
            )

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
        yield _sse_pack("status", {"phase": "picking", "label": "正在扫描多源催化并执行全市场量价风控选股..."})
        await asyncio.sleep(0)
        try:
            raw_items, _ = await collect_multilayer_intel(
                db,
                settings=settings,
                trade_date=td_iso,
                query=message,
                owner_user_id=user_id,
                include_public_feeds=True,
                include_web_search=False,
                include_personal_clips=False,
                offline_only=True,
            )
            funnel = await run_hybrid_funnel(
                db,
                run_id=run_id,
                trade_date=td_iso,
                raw_items=raw_items,
                style_mode=style_mode,
                query=message,
                capital_tier=capital_tier,
                max_picks=4,
                model_tier="fast",
                owner_user_id=user_id,
                settings=settings,
            )
            matched_catalysts = list(funnel.get("catalysts") or [])
            matched_picks = list(funnel.get("picks") or [])
            total_prompt_tokens += int(funnel.get("prompt_tokens") or 0)
            total_completion_tokens += int(funnel.get("completion_tokens") or 0)
            tr_pick = {
                "tool": "screen_catalyst_and_theme_picks",
                "label": f"已从站内催化与量价漏斗筛出 {len(matched_picks)} 只核心候选股",
                "ok": True,
            }
            tool_trace.append(tr_pick)
            yield _sse_pack("tool_result", tr_pick)
            if matched_picks:
                yield _sse_pack("picks", {"catalysts": matched_catalysts, "picks": matched_picks})
                await asyncio.sleep(0)
        except Exception:
            pass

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
        "label": f"已比对 {len(memories)} 条历史同周期复盘教训",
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
            "你是 PGC-AI 实盘交易作战室的资深 A 股交易参谋（双视角硬核结构化范式：多头进攻赔率 × 冷血风控排雷）。"
            "必须严格遵守当前盘面仓位上限与排雷警示，绝对不可编造股票代码或虚假价格。"
            "全程使用地道纯股民中文（如5日线、分时均价线、筹码密集峰、缩量回踩、弱转强、封单承接），"
            "严禁出现任何英文研发代号、规则编号或技术缩写词。\n"
            f"{playbook_block}\n"
            "回复必须清晰包含四个小节标题：### 【天时定调】、### 【主派研判】、### 【流派分歧】、### 【风控红线】。\n"
            f"当前风控快照：{json.dumps(clean_gate, ensure_ascii=False)}\n"
            f"历史复盘前车之鉴（仅供参考，不得突破硬风控上限）：{json.dumps(memories[:3], ensure_ascii=False)}"
        )
        user_ctx_parts = [
            f"锁定个股数据：{json.dumps(stock_dossier, ensure_ascii=False)}" if stock_dossier else "当前未单独锁定单只个股",
        ]
        if picks_brief:
            user_ctx_parts.append(f"站内已核验候选股池：{json.dumps(picks_brief, ensure_ascii=False)}")
        user_ctx_parts.append(f"用户提问：{message}")

        history_msgs = _load_session_history_messages(db, session_id=sid, user_id=user_id, limit=6)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            *history_msgs,
            {"role": "user", "content": "\n".join(user_ctx_parts)},
        ]
        tools = get_openai_tool_schemas(market)
        url = f"{base_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

        try:
            async with httpx.AsyncClient(timeout=38.0, verify=certifi.where()) as client:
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
                            engine_mode = f"大模型交易参谋({model})"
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
                        cn_label = TOOL_DISPLAY_LABELS.get(tname, "核验盘面关联数据")
                        yield _sse_pack("status", {"phase": "tool", "label": f"正在{cn_label}..."})
                        yield _sse_pack("tool_call", {"tool": tname, "label": cn_label, "args": targs})
                        tres, created_prop = execute_tool_call(
                            db,
                            tool_name=tname,
                            arguments=targs if isinstance(targs, dict) else {},
                            user_id=user_id,
                            run_id=run_id,
                            market_gate=market_gate,
                        )
                        tr_item = {"tool": tname, "label": f"已完成：{cn_label}", "ok": "error" not in tres}
                        tool_trace.append(tr_item)
                        yield _sse_pack("tool_result", tr_item)
                        if created_prop:
                            proposals_created.append(created_prop)
                            yield _sse_pack("proposal", created_prop)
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

    # Deterministic Proposal Synthesis if user explicitly asked for plan/alert on a valid symbol and none created yet
    target_prop_sym = norm_sym or (str(matched_picks[0]["symbol"]) if matched_picks else "")
    if target_prop_sym and user_id and not proposals_created:
        if any(k in message for k in ("计划", "低吸", "加入", "提案", "买点")):
            prop = create_validated_proposal(
                db,
                run_id=run_id,
                user_id=user_id,
                proposal_type="BATTLE_PLAN_UPSERT",
                symbol=target_prop_sym,
                title=f"明日作战计划提案 · {target_prop_sym.split('.')[0]}",
                rationale=f"结合「{market_gate['emotion_stage']}」仓位纪律与均线支撑生成，单票上限 {market_gate['single_pos_cap_pct']}%。",
                payload={"symbol": target_prop_sym, "planned_pct": min(15, int(market_gate["single_pos_cap_pct"]))},
                market_gate=market_gate,
            )
            if not prop.get("blocked"):
                proposals_created.append(prop)
                yield _sse_pack("proposal", prop)
        if any(k in message for k in ("盯盘", "预警", "止损", "提醒")):
            prop = create_validated_proposal(
                db,
                run_id=run_id,
                user_id=user_id,
                proposal_type="MONITOR_RULE_CREATE",
                symbol=target_prop_sym,
                title=f"纪律止损预警提案 · {target_prop_sym.split('.')[0]}",
                rationale="跌破关键均线止损防线自动预警。",
                payload={
                    "symbol": target_prop_sym,
                    "rule_type": "STOP_LOSS",
                    "threshold": (
                        safe_float((stock_dossier or {}).get("ma10"), 0.0) * 0.96
                        if safe_float((stock_dossier or {}).get("ma10"), 0.0) > 0
                        else safe_float(matched_picks[0].get("stop_price") if matched_picks else 0.0, 9.6)
                    ),
                },
                market_gate=market_gate,
            )
            if not prop.get("blocked"):
                proposals_created.append(prop)
                yield _sse_pack("proposal", prop)

    # Engine B progressive streaming fallback when LLM is not configured or returned empty without streaming
    if not final_reply and not streamed_any_delta:
        final_reply = _build_engine_b_four_section_reply(
            message=message,
            market_gate=market_gate,
            stock_dossier=stock_dossier,
            persona_views=persona_views,
            memories=memories,
            matched_picks=matched_picks,
        )
        chunk_size = 24
        for i in range(0, len(final_reply), chunk_size):
            yield _sse_pack("delta", {"text": final_reply[i : i + chunk_size]})
            await asyncio.sleep(0.01)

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
            now,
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
        },
    )
