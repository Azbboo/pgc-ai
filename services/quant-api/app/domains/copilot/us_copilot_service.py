"""US AI Options Copilot Service (Structural Analysis + Strict OptionStrategyDraft Generation)."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.domains.audit.logger import write_audit_log
from app.domains.copilot.llm_gateway import call_openai_chat_metered, pop_last_llm_usage, reset_last_llm_usage
from app.domains.copilot.metering import finalize_ai_usage
from app.domains.copilot.us_drafts import priceable, reprice
from app.domains.copilot.us_drafts import quant_strategy_draft as _quant_strategy_draft_fallback
from app.domains.copilot.us_options_context import (
    build_us_options_context,
    format_us_analyze_prompt_context,
    format_us_draft_prompt_context,
    quote_label,
    volatility,
)
from app.domains.us_options.market_service import get_us_option_chain
from app.domains.us_options.schemas import OptionStrategyDraft
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.infra.redis_client import RedisRuntime
from app.services.agent_service import _resolve_llm_effective, _save_agent_pair
from app.services.llm_config_service import resolve_llm_route_chain
from app.services.llm_route import route_metadata
from app.storage.duckdb_client import DuckDBClient
from app.storage.us_duckdb_client import UsDuckDBClient
from app.utils.math_safe import safe_float

_FORBIDDEN_ASCII_RE = re.compile(
    r"\b(?:duckdb|redis|jwt|api|json|websocket|polygon|massive|opra)\b", re.IGNORECASE
)
_SYSTEM_US_OPTIONS_PROMPT = (
    "你是专业的中文美股期权量化交易副驾驶，精通 GEX 伽马结构、Zero Gamma 翻转位、Max Pain、IVR 波动率分位与期权组合风控。"
    "请全部使用中文交易员自然语言与通用期权简称（Call/Put、IV/IVR、Delta/Gamma/Theta/Vega、OI、GEX、0DTE、Max Pain、ITM/ATM/OTM），"
    "严禁出现任何底层技术词汇或供应商名称。保留资料日期和时效缺口。不得猜测报价或将快照增量写成逐笔成交。"
)
_BUDGET_RE = re.compile(
    r"(?:<=|不超过|最多|小于)\s*\$?\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:美元|USD|\$)", re.IGNORECASE
)


def _contains_forbidden_terms(text: str) -> bool:
    return bool(_FORBIDDEN_ASCII_RE.search(text) or ("工程" in text))


def _draft_has_forbidden_terms(candidate: OptionStrategyDraft) -> bool:
    texts = [
        candidate.draft_id,
        candidate.strategy_name,
        candidate.strategy_type,
        candidate.market_view,
        candidate.rationale,
        *candidate.risk_warnings,
    ]
    if any(_contains_forbidden_terms(t) for t in texts):
        return True
    return _contains_forbidden_terms(json.dumps(candidate.model_dump(), ensure_ascii=False))


def _validate_draft_legs(candidate: OptionStrategyDraft, sym: str) -> bool:
    if candidate.underlying.upper() != sym or candidate.underlying_symbol.upper() != sym:
        return False
    for lg in candidate.legs:
        parsed = parse_occ_symbol(lg.occ_symbol)
        if parsed is None or parsed[0] != sym or lg.underlying.upper() != sym:
            return False
        if lg.option_symbol:
            parsed_opt = parse_occ_symbol(lg.option_symbol)
            if parsed_opt is None or parsed_opt != parsed:
                return False
    return True


async def _call_llm_json(
    system_prompt: str,
    user_prompt: str,
    settings: Settings | None = None,
    *,
    db: DuckDBClient | None = None,
    usage_out: dict | None = None,
) -> str | None:
    """Call OpenAI-compatible Chat Completions endpoint cleanly; returns raw string or None."""
    chain = resolve_llm_route_chain("reasoning", settings=settings, db=db)
    base_url, model, api_key = chain[0]
    text, _p, _c = await call_openai_chat_metered(
        **route_metadata(chain[0]),
        usage_out=usage_out,
        base_url=base_url,
        model=model,
        api_key=api_key,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.3,
        timeout=28.0,
        fallback_routes=chain[1:],
    )
    return text


def _quant_analyze_fallback(ctx: dict[str, Any], question: str) -> str:
    sym = ctx["underlying"]
    spot = ctx.get("spot_price")
    pct = ctx.get("pct_chg")
    quote = f"{spot:.2f}" if spot else "待核"
    if pct is not None:
        quote += f"（{pct:+.2f}%）"
    missing = "，".join(ctx.get("structure_missing") or [])
    values = " · ".join(
        f"{label} {ctx[key]}"
        for label, key in [
            ("Call 墙", "call_wall"),
            ("Put 墙", "put_wall"),
            ("净敞口换向", "zero_gamma_flip"),
            ("Max Pain", "max_pain"),
            ("净 GEX", "total_net_gex"),
        ]
        if ctx.get(key) is not None
    )
    flow = ctx.get("recent_flow_30m") or []
    flow_note = "、".join(f"{e['option_symbol']} {e['evidence']} 约 ${e['notional_usd']:,.0f}" for e in flow)
    return (
        f"{sym} · {quote_label(ctx)} · 参考价 {quote}\n"
        f"IVR {volatility(ctx)}\n"
        f"结构样本 {ctx.get('structure_date') or '日期待核'} · {values or '暂无可用结构'}\n"
        + (f"资料缺口 · {missing}\n" if missing else "")
        + "按持仓估算的墙位无法确认实际买卖方向。\n"
        + f"近 30 分钟 · {flow_note or '未收到可核对的异动记录'}"
    )


def _extract_budget_usd(prompt: str, max_loss_usd: float | None) -> float | None:
    if max_loss_usd is not None and max_loss_usd > 0:
        return float(max_loss_usd)
    m = _BUDGET_RE.search(prompt)
    if m:
        raw = m.group(1) or m.group(2)
        val = safe_float(raw, -1.0)
        if val > 0:
            return val
    return None


async def run_us_copilot_analyze(
    db: DuckDBClient,
    user_id: str,
    underlying: str,
    question: str,
    *,
    settings: Settings | None = None,
    us_db: UsDuckDBClient | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Run grounded US options structural analysis with optional OpenAI-compatible LLM enhancement."""
    t0 = time.perf_counter()
    cfg = settings or get_settings()
    sym = str(underlying or "").strip().upper()
    try:
        ctx = build_us_options_context(underlying, db=db, us_db=us_db, settings=cfg, rt=rt)
        sym = ctx["underlying"]
        fallback = _quant_analyze_fallback(ctx, question)

        user_prompt = (
            f"当前标的上下文（仅作客观锚定）：\n"
            f"{format_us_analyze_prompt_context(ctx)}\n"
            f"用户提问：{question}\n"
            f"请输出结构清晰、简洁实战的中文期权结构分析（明确立场/执行区间/失效条件/GEX与隐波风险）："
        )
        reset_last_llm_usage()
        usage = {}
        llm_reply = await _call_llm_json(_SYSTEM_US_OPTIONS_PROMPT, user_prompt, cfg, db=db, usage_out=usage)
        if llm_reply and not _contains_forbidden_terms(llm_reply):
            analysis = llm_reply
            engine_mode = "大模型"
            p_tok, c_tok = pop_last_llm_usage(
                prompt_chars=len(_SYSTEM_US_OPTIONS_PROMPT) + len(user_prompt),
                completion_chars=len(llm_reply),
            )
        else:
            analysis = fallback
            engine_mode = "内置量化策略引擎"
            p_tok, c_tok = 0, 0

        if user_id and user_id != "user-demo-trader":
            _save_agent_pair(
                db, user_id, "us_options_copilot", sym, question, analysis, market="US", asset_class="OPTION"
            )
        latency_ms = int((time.perf_counter() - t0) * 1000)
        write_audit_log(
            db,
            category="user_action",
            action="us_copilot_analyze",
            actor_user_id=user_id or None,
            resource_type="us_copilot",
            resource_id="",
            latency_ms=latency_ms,
            detail={"engine": engine_mode},
        )
        llm_used = engine_mode == "大模型"
        model_name = (usage.get("model") or _resolve_llm_effective(cfg, db=db)[1]) if llm_used else ""
        finalize_ai_usage(
            db,
            agent_role="us_options_copilot",
            user_id=user_id or None,
            symbol=sym,
            llm_used=llm_used,
            model_name=model_name,
            engine_mode=engine_mode,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            status_str="OK",
            latency_ms=latency_ms,
            settings=cfg,
        )
        return {
            "agent": "美股期权结构副驾驶",
            "underlying": sym,
            "engine_mode": engine_mode,
            "is_delayed": bool(ctx.get("is_delayed", True)),
            "delay_minutes": int(ctx.get("delay_minutes", 15)),
            "analysis": analysis,
            "summary": analysis,
            "context": ctx,
        }
    except Exception:
        finalize_ai_usage(
            db,
            agent_role="us_options_copilot",
            user_id=user_id or None,
            symbol=sym,
            llm_used=False,
            engine_mode="内置量化策略引擎",
            status_str="ERROR",
            latency_ms=int((time.perf_counter() - t0) * 1000),
            settings=cfg,
        )
        raise


def _strip_code_fence(raw: str) -> str:
    txt = raw.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-zA-Z]*\n?", "", txt)
        txt = re.sub(r"\n?```$", "", txt)
    return txt.strip()


async def run_us_copilot_strategy_draft(
    db: DuckDBClient,
    user_id: str,
    underlying: str,
    prompt: str,
    *,
    max_loss_usd: float | None = None,
    settings: Settings | None = None,
    us_db: UsDuckDBClient | None = None,
    rt: RedisRuntime | None = None,
) -> OptionStrategyDraft:
    """Generate a strict Pydantic `OptionStrategyDraft` with automatic fallback on malformed LLM output."""
    t0 = time.perf_counter()
    cfg = settings or get_settings()
    sym = str(underlying or "").strip().upper()
    try:
        ctx = build_us_options_context(underlying, db=db, us_db=us_db, settings=cfg, rt=rt)
        sym = ctx["underlying"]

        exps = ctx.get("expirations") or []
        target_exp = next(
            (e["expiration"] for e in exps if int(e.get("dte", 0)) >= 3),
            exps[0]["expiration"] if exps else None,
        )
        chain = get_us_option_chain(db, sym, expiration=target_exp, settings=cfg, rt=rt, us_db=us_db)
        if not (chain.get("calls") or []) and not (chain.get("puts") or []):
            raise HTTPException(
                status_code=503,
                detail="当前暂无可用美股期权链数据，无法生成策略草案，请先配置或刷新行情数据源",
            )
        chain = priceable(chain, sym)
        budget = _extract_budget_usd(prompt, max_loss_usd)

        draft: OptionStrategyDraft | None = None
        engine_mode = "内置量化策略引擎"

        draft_prompt = (
            f"请为 {sym}（合约快照参考价 {chain['spot_price']}，到期日 {chain['expiration']}）根据需求「{prompt}」"
            f"仅输出一个严格合法的 OptionStrategyDraft 结构对象（不要 Markdown 围栏），必填字段："
            f"draft_id, underlying, underlying_symbol, spot_price, strategy_name, strategy_type, market_view, "
            f"max_loss_usd, max_loss_estimate, max_profit_usd, breakevens, rationale, risk_warnings(字符串数组), "
            f"legs(至少1腿，含 occ_symbol, option_symbol, underlying, option_type(call/put), side(BUY/SELL), "
            f"strike, expiration, dte, quantity, contracts, entry_price, ref_price, iv)。\n"
            f"{format_us_draft_prompt_context(ctx, chain, budget)}"
        )
        reset_last_llm_usage()
        usage = {}
        raw_llm = await _call_llm_json(_SYSTEM_US_OPTIONS_PROMPT, draft_prompt, cfg, db=db, usage_out=usage)
        p_tok, c_tok = 0, 0
        if raw_llm:
            try:
                parsed = json.loads(_strip_code_fence(raw_llm))
                candidate = OptionStrategyDraft.model_validate(parsed)
                if _validate_draft_legs(candidate, sym) and not _draft_has_forbidden_terms(candidate):
                    draft = reprice(candidate, chain, budget)
                    if draft:
                        engine_mode = "大模型"
                    p_tok, c_tok = pop_last_llm_usage(
                        prompt_chars=len(_SYSTEM_US_OPTIONS_PROMPT) + len(draft_prompt),
                        completion_chars=len(raw_llm),
                    )
            except Exception:
                draft = None

        if draft is None:
            draft = _quant_strategy_draft_fallback(ctx, chain, prompt, budget, engine_mode)

        if user_id and user_id != "user-demo-trader":
            _save_agent_pair(
                db,
                user_id,
                "us_options_draft",
                sym,
                prompt,
                f"{draft.strategy_name}（{draft.strategy_type}）：{draft.rationale}",
                market="US",
                asset_class="OPTION",
            )
        latency_ms = int((time.perf_counter() - t0) * 1000)
        write_audit_log(
            db,
            category="user_action",
            action="us_copilot_strategy_draft",
            actor_user_id=user_id or None,
            resource_type="us_copilot",
            resource_id="",
            latency_ms=latency_ms,
            detail={"engine": engine_mode, "legs": len(draft.legs)},
        )
        llm_used = engine_mode == "大模型"
        model_name = (usage.get("model") or _resolve_llm_effective(cfg, db=db)[1]) if llm_used else ""
        finalize_ai_usage(
            db,
            agent_role="us_options_draft",
            user_id=user_id or None,
            symbol=sym,
            llm_used=llm_used,
            model_name=model_name,
            engine_mode=engine_mode,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            status_str="OK",
            latency_ms=latency_ms,
            settings=cfg,
        )
        return draft
    except Exception:
        finalize_ai_usage(
            db,
            agent_role="us_options_draft",
            user_id=user_id or None,
            symbol=sym,
            llm_used=False,
            engine_mode="内置量化策略引擎",
            status_str="ERROR",
            latency_ms=int((time.perf_counter() - t0) * 1000),
            settings=cfg,
        )
        raise
