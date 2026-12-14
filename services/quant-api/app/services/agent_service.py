"""Dual-Engine Stock Trading AI Agents Service (Sentinel / Stock Analyst / Daily Reviewer).

Engine A: Real OpenAI-compatible streaming LLM (DeepSeek / Qwen / Gemini / GPT / Ollama)
          grounded with live/cached K-line, MA, MACD, chip distribution, and sector data.
Engine B: Instant zero-latency built-in quant reasoning engine when LLM_API_KEY is unset
          or upstream fails — always outputs pure A-share trader Chinese with zero dev jargon.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from app.config import Settings
from app.domains.audit.logger import write_audit_log
from app.domains.copilot.llm_gateway import (
    call_openai_chat_metered,
    pop_last_llm_usage,
    reset_last_llm_usage,
    stream_openai_chat_metered,
)
from app.domains.copilot.metering import finalize_ai_usage, is_current_request_llm_allowed
from app.domains.market.pulse_fields import observed
from app.domains.trading_agent.copilot_bridge import (
    build_unified_daily_review_prompt,
    build_unified_sentinel_prompt,
    build_unified_stock_diagnosis,
    load_recent_agent_history,
)
from app.domains.trading_agent.stock_evidence import intel_evidence, price_evidence
from app.services.hotmoney_review_service import get_hotmoney_panoramic_review
from app.services.llm_config_service import (
    _resolve_llm_effective,
    _runtime_llm_cfg,
    _runtime_llm_lock,
    get_redacted_llm_status,
    load_persisted_llm_config,
    resolve_llm_route_chain,
    set_runtime_llm_config,
)
from app.services.market_data_service import get_universal_kline, normalize_symbol
from app.storage.duckdb_client import DuckDBClient

__all__ = [
    "_resolve_llm_effective",
    "_runtime_llm_cfg",
    "_runtime_llm_lock",
    "get_redacted_llm_status",
    "load_persisted_llm_config",
    "run_daily_reviewer",
    "run_sentinel_brief",
    "run_stock_analyst",
    "set_runtime_llm_config",
    "stream_stock_analyst",
]


def _build_stock_grounding_context(db: DuckDBClient, symbol: str) -> dict[str, Any]:
    kdata = get_universal_kline(db, symbol, period="day")
    quote = price_evidence(kdata)
    day = quote["as_of"]
    curated = kdata.get("curated") or {}
    if not day or str(curated.get("trade_date") or "")[:10] != day:
        curated = {}
    price, ma5, ma10, ma20 = [quote[k] for k in ("price", "ma5", "ma10", "ma20")]
    trend = "均线样本不足"
    if None not in (price, ma5, ma10, ma20):
        trend = "多头排列（趋势向上）" if price >= ma5 >= ma10 >= ma20 else (
            "低于十日线" if price < ma10 else "均线震荡整理"
        )
    intel: dict[str, Any] = {}
    if day:
        try:
            from app.services.intel_service import get_stock_intel_dossier

            intel = intel_evidence(get_stock_intel_dossier(db, kdata["symbol"], as_of=day), day)
        except Exception:
            pass
        try:
            from app.domains.trading_agent.service import get_stock_agent_verdict

            verdict = get_stock_agent_verdict(db, kdata["symbol"])
            pk = verdict.get("pick") or {}
            if verdict.get("has_verdict") and str(pk.get("trade_date") or "")[:10] == day:
                intel.update(agent_grade=pk.get("grade"), agent_summary=pk.get("conviction_summary"),
                             agent_risks=list(pk.get("risk_counterpoints") or [])[:2])
        except Exception:
            pass
    low = observed(curated.get("strike_low"), positive=True)
    high = observed(curated.get("strike_high"), positive=True)
    has_plan = bool(low and high and low <= high)
    return {
        **quote, "symbol": kdata["symbol"], "name": kdata["name"], "industry": kdata.get("industry"),
        "pctChg": quote["pct_chg"], "volMult": quote["vol_mult"], "ma_trend": trend,
        "has_plan": has_plan, "strike_low": low if has_plan else None, "strike_high": high if has_plan else None,
        "stop_price": observed(curated.get("stop_price"), positive=True) if has_plan else None,
        "target_price": observed(curated.get("target_price"), positive=True) if has_plan else None,
        "intel": intel,
    }


def _quant_diagnose_fallback(ctx: dict[str, Any], question: str) -> str:
    """Report only observed evidence. A price trend and its moving averages are not independent."""
    intel = ctx.get("intel") or {}
    lines = [f"### {ctx['name']}（{ctx['symbol']}）研究核验"]
    enough = ctx["observations"] >= 20 and all(ctx.get(k) for k in ("ma5", "ma10", "ma20"))
    if not ctx["quote_available"]:
        lines.append("- **资料缺口** 暂无带日期的有效日线，无法核验价格、均线或交易区间。")
    else:
        change = f"（{ctx['pctChg']:+.2f}%）" if ctx["pctChg"] is not None else ""
        lines.append(f"- **行情依据** {ctx['basis']}，参考价 {ctx['price']:.2f} 元{change}。")
        if enough:
            lines.append(
                f"- **走势** {ctx['ma_trend']}。5 日均线 {ctx['ma5']:.2f}，"
                f"10 日均线 {ctx['ma10']:.2f}，20 日均线 {ctx['ma20']:.2f}。"
            )
        else:
            lines.append("- **资料缺口** 日线不足 20 根，暂不判断中期趋势。")
        if ctx["peak_chip_price"] is not None:
            lines.append(f"- **筹码估算** 按历史成交估算的密集区约在 {ctx['peak_chip_price']:.2f} 元。")

    if intel.get("hot_rank"):
        lines.append(f"- **人气** 最近记录排名第 {intel['hot_rank']}。热度不能单独证明资金流入。")
    if intel.get("lhb_profile"):
        lines.append(f"- **龙虎榜** {intel['lhb_profile']}。{intel.get('lhb_note', '')}")
    if intel.get("anomaly_risk") in ("DANGER", "WATCH"):
        lines.append(f"- **监管异动** {intel.get('anomaly_note', '')}")
    if intel.get("top_catalyst"):
        lines.append(f"- **题材线索** {intel['top_catalyst']}。还需核对公告时间和实际影响。")
    if not intel.get("lhb_profile") and not intel.get("hot_rank"):
        lines.append("- **待核实** 目前缺少可交叉验证的龙虎榜和人气记录。")
    if any(word in question for word in ("反证", "判断", "反驳", "推翻", "核对")):
        lines.append("- **反方检查** 涨幅和均线都来自价格。若同业没有跟随或成交持续收缩，主线扩散的判断仍需验证。")
        if not intel.get("top_catalyst"):
            lines.append("- **证据缺口** 未查到可核验的事件依据，无法由行情判断上涨原因。")
    if ctx["quote_available"] and enough:
        if "止损" in question or "低吸" in question:
            lines.append("- **风险边界** 均线是历史参考值。需要结合你记录的失效条件和实际成本核对风险。")
        lines.append("- **复核项** 记录下一次收盘与二十日线的位置变化，再对照成交额、板块广度和原先判断。")
    return "\n".join(lines)


def _quant_sentinel_fallback(db: DuckDBClient, symbol: str | None, event_text: str) -> str:
    if not symbol:
        return f"【异动记录】{event_text}。尚未关联具体股票，暂不判断个股走势。"
    ctx = _build_stock_grounding_context(db, symbol)
    heading = f"【异动记录 · {ctx['name']}】{event_text}。"
    if not ctx["quote_available"]:
        return heading + "暂无带日期的行情，无法核对异动。"
    return heading + f"\n{ctx['basis']}，参考价 {ctx['price']:.2f} 元。请与异动发生时的行情分别核对。"


def _quant_daily_review_fallback(db: DuckDBClient, trade_date: str | None = None) -> str:
    """Instant veteran hot-money post-market review script grounded in real panoramic data."""
    panoramic = get_hotmoney_panoramic_review(db, trade_date=trade_date)
    script = panoramic.get("play_script") or {}
    text = str(script.get("full_review_text") or "").strip()
    if text:
        if "明日交易计划" not in text:
            return f"{text}\n\n七、明日交易计划执行要点：坚持先看竞价承接、只做前排核心回踩低吸，严控单笔止损。"
        return text
    return "【盘后复盘与明日交易计划】\n请先同步最新交易日行情后生成实战复盘计划。"


async def _call_openai_compat_llm(
    system_prompt: str,
    user_prompt: str,
    settings: Settings | None = None,
    *,
    db: DuckDBClient | None = None,
    history_messages: list[dict[str, str]] | None = None,
) -> str | None:
    """Call OpenAI-compatible Chat Completions endpoint cleanly; returns None on unavailability."""
    if not is_current_request_llm_allowed():
        return None
    chain = resolve_llm_route_chain("default", settings=settings, db=db)
    base_url, model, api_key = chain[0]
    messages = [
        {"role": "system", "content": system_prompt},
        *(history_messages or []),
        {"role": "user", "content": user_prompt},
    ]
    text, _p_tok, _c_tok = await call_openai_chat_metered(
        base_url=base_url,
        model=model,
        api_key=api_key,
        messages=messages,
        temperature=0.4,
        timeout=28.0,
        fallback_routes=chain[1:],
    )
    return text


async def _stream_openai_compat_llm(
    system_prompt: str,
    user_prompt: str,
    fallback_text: str,
    settings: Settings | None = None,
    *,
    db: DuckDBClient | None = None,
    history_messages: list[dict[str, str]] | None = None,
    stream_meta: dict[str, Any] | None = None,
) -> AsyncIterator[str]:
    """Stream tokens from OpenAI-compatible LLM, or stream chunked quant fallback seamlessly."""
    chain = resolve_llm_route_chain("default", settings=settings, db=db)
    base_url, model, api_key = chain[0]
    messages = [
        {"role": "system", "content": system_prompt},
        *(history_messages or []),
        {"role": "user", "content": user_prompt},
    ]
    usage_out: dict[str, Any] = {"prompt_tokens": 0, "completion_tokens": 0, "used_llm": False}
    async for delta in stream_openai_chat_metered(
        base_url=base_url,
        model=model,
        api_key=api_key,
        messages=messages,
        temperature=0.4,
        timeout=35.0,
        usage_out=usage_out,
        fallback_routes=chain[1:],
    ):
        yield delta

    if usage_out.get("used_llm"):
        if stream_meta is not None:
            stream_meta["engine"] = "大模型"
            stream_meta["model"] = str(usage_out.get("model") or model)
            stream_meta["prompt_tokens"] = int(usage_out.get("prompt_tokens") or 0)
            stream_meta["completion_tokens"] = int(usage_out.get("completion_tokens") or 0)
        return

    if stream_meta is not None:
        stream_meta["engine"] = "量化规则视图"
        stream_meta["reset"] = bool(usage_out.get("incomplete"))
        stream_meta["model"] = ""
        stream_meta["prompt_tokens"] = 0
        stream_meta["completion_tokens"] = 0
    step = 18
    for i in range(0, len(fallback_text), step):
        yield fallback_text[i : i + step]


SYSTEM_TRADER_PROMPT = (
    "你是 PGC-AI 实盘交易终端里的资深 A 股龙头战法与趋势投研助手。"
    "请严格使用纯股民中文表达（如均价线、筹码分布、5日线、量比、涨停封单、回踩低吸、止损位、主线前排、跟风后排），"
    "严禁出现任何程序开发、数据库或英文缩写（禁止出现 VWAP、VBP、SOP、DuckDB、API、JSON、JWT 等词）。"
    "结论直白犀利、有明确价位参考与风控止损，不写空话套话。"
)


def _record_agent_usage(
    db: DuckDBClient, user_id: str, role: str, symbol: str, engine: str, status: str, t0: float, settings: Settings | None,
    *, prompt_tokens: int = 0, completion_tokens: int = 0,
) -> None:
    llm_used = engine == "大模型"
    model_name = _resolve_llm_effective(settings, db=db)[1] if llm_used else ""
    finalize_ai_usage(
        db, agent_role=role, user_id=user_id or None, symbol=symbol, llm_used=llm_used,
        model_name=model_name, engine_mode=engine, prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens, status_str=status,
        latency_ms=int((time.perf_counter() - t0) * 1000), settings=settings,
    )


async def run_stock_analyst(db: DuckDBClient, user_id: str, symbol: str, question: str, settings: Settings | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    sym = normalize_symbol(symbol)
    try:
        ctx = _build_stock_grounding_context(db, sym)
        fallback = _quant_diagnose_fallback(ctx, question)
        history_msgs = load_recent_agent_history(db, user_id, "analyst", sym, limit=6)
        sys_prompt, user_prompt = build_unified_stock_diagnosis(db, user_id, ctx, question, base_system_prompt=SYSTEM_TRADER_PROMPT)
        reset_last_llm_usage()
        llm_reply = await _call_openai_compat_llm(sys_prompt, user_prompt, settings, db=db, history_messages=history_msgs)
        p_tok, c_tok = pop_last_llm_usage(prompt_chars=len(sys_prompt) + len(user_prompt), completion_chars=len(llm_reply)) if llm_reply else (0, 0)
        content = (f"行情依据 · {ctx['basis']}\n" + llm_reply) if llm_reply else fallback
        engine = "大模型" if llm_reply else "量化规则视图"
        _save_agent_pair(db, user_id, "analyst", sym, question, content)
        write_audit_log(db, category="user_action", action="ai_diagnose", actor_user_id=user_id or None, resource_type="stock", resource_id="", latency_ms=int((time.perf_counter() - t0) * 1000), detail={"engine": engine, "stream": False})
        _record_agent_usage(db, user_id, "analyst", sym, engine, "OK", t0, settings, prompt_tokens=p_tok, completion_tokens=c_tok)
        return {"agent": "个股诊股助手", "symbol": sym, "name": ctx["name"], "engine": engine, "content": content}
    except Exception:
        _record_agent_usage(db, user_id, "analyst", sym, "量化规则视图", "ERROR", t0, settings)
        raise


async def stream_stock_analyst(db: DuckDBClient, user_id: str, symbol: str, question: str, settings: Settings | None = None) -> AsyncIterator[str]:
    t0 = time.perf_counter()
    sym = normalize_symbol(symbol)
    stream_meta: dict[str, Any] = {"engine": "量化规则视图", "model": "", "prompt_tokens": 0, "completion_tokens": 0}
    status_val = "ERROR"
    try:
        ctx = _build_stock_grounding_context(db, sym)
        fallback = _quant_diagnose_fallback(ctx, question)
        history_msgs = load_recent_agent_history(db, user_id, "analyst", sym, limit=6)
        sys_prompt, user_prompt = build_unified_stock_diagnosis(db, user_id, ctx, question, base_system_prompt=SYSTEM_TRADER_PROMPT)
        source_line = f"数据范围 · {ctx['basis']}\n"
        full: list[str] = [source_line]
        yield f"data: {json.dumps({'delta': source_line}, ensure_ascii=False)}\n\n"
        async for chunk in _stream_openai_compat_llm(sys_prompt, user_prompt, fallback, settings, db=db, history_messages=history_msgs, stream_meta=stream_meta):
            if stream_meta.pop("reset", False):
                full = [source_line]
                yield f"data: {json.dumps({'replace': source_line}, ensure_ascii=False)}\n\n"
            full.append(chunk)
            yield f"data: {json.dumps({'delta': chunk}, ensure_ascii=False)}\n\n"
        _save_agent_pair(db, user_id, "analyst", sym, question, "".join(full))
        write_audit_log(db, category="user_action", action="ai_diagnose", actor_user_id=user_id or None, resource_type="stock", resource_id="", latency_ms=int((time.perf_counter() - t0) * 1000), detail={"engine": stream_meta["engine"], "stream": True})
        status_val = "OK"
        yield f"data: {json.dumps({'meta': {'engine_mode': stream_meta['engine']}}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"
    finally:
        _record_agent_usage(
            db, user_id, "analyst", sym, str(stream_meta["engine"]), status_val, t0, settings,
            prompt_tokens=int(stream_meta.get("prompt_tokens") or 0), completion_tokens=int(stream_meta.get("completion_tokens") or 0),
        )


async def run_sentinel_brief(db: DuckDBClient, user_id: str, symbol: str | None, event_text: str, settings: Settings | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    sym = normalize_symbol(symbol) if symbol else ""
    try:
        fallback = _quant_sentinel_fallback(db, sym or None, event_text)
        stock_ctx = _build_stock_grounding_context(db, sym) if sym else None
        sys_prompt, user_prompt = build_unified_sentinel_prompt(db, sym or None, event_text, stock_ctx, base_system_prompt=SYSTEM_TRADER_PROMPT)
        reset_last_llm_usage()
        llm_reply = await _call_openai_compat_llm(sys_prompt, user_prompt, settings, db=db)
        p_tok, c_tok = pop_last_llm_usage(prompt_chars=len(sys_prompt) + len(user_prompt), completion_chars=len(llm_reply)) if llm_reply else (0, 0)
        content = llm_reply or fallback
        engine = "大模型" if llm_reply else "量化规则视图"
        _save_agent_msg(db, user_id, "sentinel", sym, "assistant", content)
        write_audit_log(db, category="user_action", action="ai_sentinel", actor_user_id=user_id or None, resource_type="stock", resource_id="", latency_ms=int((time.perf_counter() - t0) * 1000), detail={"engine": engine})
        _record_agent_usage(db, user_id, "sentinel", sym, engine, "OK", t0, settings, prompt_tokens=p_tok, completion_tokens=c_tok)
        return {"agent": "盘中盯盘哨兵", "symbol": sym, "engine": engine, "content": content}
    except Exception:
        _record_agent_usage(db, user_id, "sentinel", sym, "量化规则视图", "ERROR", t0, settings)
        raise


async def run_daily_reviewer(db: DuckDBClient, user_id: str, trade_date: str | None = None, settings: Settings | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        fallback = _quant_daily_review_fallback(db, trade_date=trade_date)
        history_msgs = [] if trade_date else load_recent_agent_history(db, user_id, "reviewer", "", limit=4)
        sys_prompt, user_prompt = build_unified_daily_review_prompt(db, user_id, trade_date, base_system_prompt=SYSTEM_TRADER_PROMPT)
        reset_last_llm_usage()
        llm_reply = await _call_openai_compat_llm(sys_prompt, user_prompt, settings, db=db, history_messages=history_msgs)
        p_tok, c_tok = pop_last_llm_usage(prompt_chars=len(sys_prompt) + len(user_prompt), completion_chars=len(llm_reply)) if llm_reply else (0, 0)
        content = llm_reply or fallback
        engine = "大模型" if llm_reply else "量化规则视图"
        _save_agent_pair(db, user_id, "reviewer", "", f"生成 {trade_date or '当日'} 游资盘后复盘与明日剧本", content)
        write_audit_log(db, category="user_action", action="ai_daily_review", actor_user_id=user_id or None, resource_type="daily_review", resource_id=trade_date or "latest", latency_ms=int((time.perf_counter() - t0) * 1000), detail={"engine": engine})
        _record_agent_usage(db, user_id, "reviewer", "", engine, "OK", t0, settings, prompt_tokens=p_tok, completion_tokens=c_tok)
        return {"agent": "盘后复盘助理", "engine": engine, "content": content}
    except Exception:
        _record_agent_usage(db, user_id, "reviewer", "", "量化规则视图", "ERROR", t0, settings)
        raise


def _save_agent_msg(
    db: DuckDBClient,
    user_id: str,
    agent_role: str,
    symbol: str,
    role: str,
    content: str,
    *,
    market: str = "CN_A",
    asset_class: str = "EQUITY",
) -> None:
    if not user_id or user_id == "user-demo-trader":
        return
    db.execute(
        """
        INSERT INTO agent_messages (msg_id, user_id, market, asset_class, agent_role, symbol, role, content, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            f"msg-{uuid.uuid4().hex[:10]}",
            user_id,
            market,
            asset_class,
            agent_role,
            symbol,
            role,
            content,
            datetime.now(UTC).replace(tzinfo=None),
        ],
    )


def _save_agent_pair(
    db: DuckDBClient,
    user_id: str,
    agent_role: str,
    symbol: str,
    q: str,
    a: str,
    *,
    market: str = "CN_A",
    asset_class: str = "EQUITY",
) -> None:
    _save_agent_msg(db, user_id, agent_role, symbol, "user", q, market=market, asset_class=asset_class)
    _save_agent_msg(db, user_id, agent_role, symbol, "assistant", a, market=market, asset_class=asset_class)
