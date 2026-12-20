"""A-share diagnosis, intraday analysis and review adapters."""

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
)
from app.domains.copilot.metering import finalize_ai_usage, is_current_request_llm_allowed
from app.domains.market.pulse_fields import observed
from app.domains.trading_agent.advisor_v2_prompts import BASE
from app.domains.trading_agent.advisor_views import degraded_info, facts_snapshot
from app.domains.trading_agent.copilot_bridge import (
    build_unified_daily_review_prompt,
    build_unified_sentinel_prompt,
    load_recent_agent_history,
)
from app.domains.trading_agent.stock_evidence import intel_evidence, price_evidence
from app.services.llm_config_service import (
    _resolve_llm_effective,
    _runtime_llm_cfg,
    _runtime_llm_lock,
    get_redacted_llm_status,
    load_persisted_llm_config,
    resolve_llm_route_chain,
    set_runtime_llm_config,
)
from app.services.llm_route import route_metadata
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
        trend = (
            "多头排列（趋势向上）"
            if price >= ma5 >= ma10 >= ma20
            else ("低于十日线" if price < ma10 else "均线震荡整理")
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
                intel.update(
                    agent_grade=pk.get("grade"),
                    agent_summary=pk.get("conviction_summary"),
                    agent_risks=list(pk.get("risk_counterpoints") or [])[:2],
                )
        except Exception:
            pass
    low = observed(curated.get("strike_low"), positive=True)
    high = observed(curated.get("strike_high"), positive=True)
    has_plan = bool(low and high and low <= high)
    return {
        **quote,
        "symbol": kdata["symbol"],
        "name": kdata["name"],
        "industry": kdata.get("industry"),
        "pctChg": quote["pct_chg"],
        "volMult": quote["vol_mult"],
        "ma_trend": trend,
        "has_plan": has_plan,
        "strike_low": low if has_plan else None,
        "strike_high": high if has_plan else None,
        "stop_price": observed(curated.get("stop_price"), positive=True) if has_plan else None,
        "target_price": observed(curated.get("target_price"), positive=True) if has_plan else None,
        "intel": intel,
    }


def _quant_sentinel_fallback(db: DuckDBClient, symbol: str | None, event_text: str) -> str:
    if not symbol:
        return f"【异动记录】{event_text}。尚未关联具体股票，暂不判断个股走势。"
    ctx = _build_stock_grounding_context(db, symbol)
    heading = f"【异动记录 · {ctx['name']}】{event_text}。"
    if not ctx["quote_available"]:
        return heading + "暂无带日期的行情，无法核对异动。"
    return heading + f"\n{ctx['basis']}，参考价 {ctx['price']:.2f} 元。请与异动发生时的行情分别核对。"


async def _call_openai_compat_llm(
    system_prompt: str,
    user_prompt: str,
    settings: Settings | None = None,
    *,
    db: DuckDBClient | None = None,
    history_messages: list[dict[str, str]] | None = None,
    usage_out: dict | None = None,
    tier: str = "default",
) -> str | None:
    """Call OpenAI-compatible Chat Completions endpoint cleanly; returns None on unavailability."""
    if not is_current_request_llm_allowed():
        if usage_out is not None:
            usage_out.update(reason_code="quota_budget")
        return None
    chain = resolve_llm_route_chain(tier, settings=settings, db=db)
    if not chain:
        if usage_out is not None:
            usage_out.update(reason_code="no_api_key")
        return None
    base_url, model, api_key = chain[0]
    messages = [
        {"role": "system", "content": system_prompt},
        *(history_messages or []),
        {"role": "user", "content": user_prompt},
    ]
    text, _p_tok, _c_tok = await call_openai_chat_metered(
        **route_metadata(chain[0]),
        base_url=base_url,
        model=model,
        api_key=api_key,
        messages=messages,
        temperature=0.4,
        usage_out=usage_out,
        fallback_routes=chain[1:],
    )
    return text


SYSTEM_TRADER_PROMPT = BASE


def _record_agent_usage(
    db: DuckDBClient,
    user_id: str,
    role: str,
    symbol: str,
    engine: str,
    status: str,
    t0: float,
    settings: Settings | None,
    *,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    model_name: str = "",
) -> None:
    llm_used = engine == "大模型"
    model_name = model_name or (_resolve_llm_effective(settings, db=db)[1] if llm_used else "")
    finalize_ai_usage(
        db,
        agent_role=role,
        user_id=user_id or None,
        symbol=symbol,
        llm_used=llm_used,
        model_name=model_name,
        engine_mode=engine,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        status_str=status,
        latency_ms=int((time.perf_counter() - t0) * 1000),
        settings=settings,
    )


async def _diagnosis(db, user_id, symbol, question, settings, streaming, **options):
    from app.domains.trading_agent.runtime import stream_trading_advisor_chat

    async for frame in stream_trading_advisor_chat(
        db,
        user_id=user_id,
        symbol=symbol,
        message=question,
        role="analyst",
        streaming=streaming,
        settings=settings,
        **options,
    ):
        header, raw = frame.split("\ndata: ", 1)
        kind = header.removeprefix("event: ")
        data = json.loads(raw)
        if kind == "done":
            _save_agent_pair(db, user_id, "analyst", data["resolved_symbol"], question, data["reply"])
            write_audit_log(
                db,
                category="user_action",
                action="ai_diagnose",
                actor_user_id=user_id or None,
                resource_type="stock",
                resource_id="",
                latency_ms=data["latency_ms"],
                detail={"engine": data["engine_mode"], "stream": streaming},
            )
            yield {"done": data}
            yield {
                "meta": {
                    **{k: data[k] for k in ("model_used", "profile_id", "model_label", "fallback_used",
                        "fallback_from_label", "fallback_reason_cn", "fallback_notice") if k in data},
                    "engine_mode": data["engine_mode"],
                    "session_id": data["session_id"],
                    "private_context_loaded": data["private_context_loaded"],
                }
            }
        elif kind == "delta":
            yield {"delta": data["text"]}
        elif kind == "reset":
            yield {"replace": ""}
        elif kind not in ("tool_result", "tool_call"):
            yield {kind: data}


async def run_stock_analyst(
    db: DuckDBClient, user_id: str, symbol: str, question: str, settings: Settings | None = None, **options
) -> dict[str, Any]:
    async for event in _diagnosis(db, user_id, symbol, question, settings, False, **options):
        if done := event.get("done"):
            reason = done.get("degraded_info") or {}
            return {
                **done,
                **reason,
                "agent": "个股诊股助手",
                "symbol": done["resolved_symbol"],
                "engine": "大模型" if done["llm_used"] else "量化规则视图",
                "content": done["reply"],
                "degraded_reason": reason.get("reason_cn"),
            }
    raise RuntimeError("没有收到完成标记")


async def stream_stock_analyst(
    db: DuckDBClient, user_id: str, symbol: str, question: str, settings: Settings | None = None, **options
) -> AsyncIterator[str]:
    async for event in _diagnosis(db, user_id, symbol, question, settings, True, **options):
        yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
    yield "data: [DONE]\n\n"


async def _brief(db, owner, role, symbol, question, system, prompt, settings, history=None):
    t0 = time.perf_counter()
    facts = json.loads(prompt.rsplit("\n", 1)[-1])
    usage = {}
    reset_last_llm_usage()
    text = await _call_openai_compat_llm(
        system, prompt, settings, db=db, history_messages=history, usage_out=usage,
        **({"tier": "brief"} if role == "reviewer" else {}),
    )
    p, c = (
        pop_last_llm_usage(prompt_chars=len(system) + len(prompt), completion_chars=len(text))
        if text
        else (0, 0)
    )
    snapshot = facts_snapshot(
        {"trade_date": facts.get("trade_date"), **(facts.get("emotion") or facts)}, facts.get("stock")
    )
    info = {} if text else degraded_info(usage.get("reason_code") or "provider_error", snapshot)
    engine = "大模型" if text else "服务降级"
    content = text or info["reason_cn"]
    if role == "sentinel":
        _save_agent_msg(db, owner, role, symbol, "assistant", content)
    else:
        _save_agent_pair(db, owner, role, symbol, question, content)
    write_audit_log(
        db,
        category="user_action",
        action="ai_sentinel" if role == "sentinel" else "ai_daily_review",
        actor_user_id=owner or None,
        resource_type="stock" if role == "sentinel" else "daily_review",
        resource_id="",
        latency_ms=int((time.perf_counter() - t0) * 1000),
        detail={"engine": engine},
    )
    _record_agent_usage(
        db,
        owner,
        role,
        symbol,
        engine,
        "OK",
        t0,
        settings,
        prompt_tokens=p,
        completion_tokens=c,
        model_name=usage.get("model", ""),
    )
    return {
        "agent": "盘中盯盘哨兵" if role == "sentinel" else "盘后复盘助理",
        "symbol": symbol,
        "engine": "大模型" if text else "量化规则视图",
        "engine_mode": engine,
        "content": content,
        "truncated": usage.get("truncated", False),
        "degraded": not text,
        "degraded_reason": info.get("reason_cn"),
        "llm_used": bool(text),
        **info,
        **({
            "model_used": usage.get("model", ""),
            "profile_id": usage.get("profile_id", ""),
            "model_label": usage.get("model_label", ""),
            "fallback_used": usage.get("fallback_used", False),
            "fallback_from_label": usage.get("fallback_from_label", ""),
            "fallback_reason_cn": usage.get("fallback_reason_cn", ""),
            "fallback_notice": usage.get("fallback_notice", ""),
        } if text else {}),
    }


async def run_sentinel_brief(
    db: DuckDBClient, user_id: str, symbol: str | None, event_text: str, settings: Settings | None = None
) -> dict[str, Any]:
    sym = normalize_symbol(symbol) if symbol else ""
    stock = _build_stock_grounding_context(db, sym) if sym else None
    system, prompt = build_unified_sentinel_prompt(
        db, sym or None, event_text, stock, base_system_prompt=BASE
    )
    return await _brief(db, user_id, "sentinel", sym, event_text, system, prompt, settings)


async def run_daily_reviewer(
    db: DuckDBClient, user_id: str, trade_date: str | None = None, settings: Settings | None = None
) -> dict[str, Any]:
    history = [] if trade_date else load_recent_agent_history(db, user_id, "reviewer", "", limit=4)
    system, prompt = build_unified_daily_review_prompt(db, user_id, trade_date, base_system_prompt=BASE)
    return await _brief(
        db,
        user_id,
        "reviewer",
        "",
        f"生成 {trade_date or '当日'} 盘后复盘与明日剧本",
        system,
        prompt,
        settings,
        history,
    )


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
