"""US AI Options Copilot Service (Structural Analysis + Strict OptionStrategyDraft Generation)."""

from __future__ import annotations

import json
import re
import time
import uuid
from datetime import date
from typing import Any

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.domains.audit.logger import write_audit_log
from app.domains.copilot.llm_gateway import call_openai_chat_metered, pop_last_llm_usage, reset_last_llm_usage
from app.domains.copilot.metering import finalize_ai_usage
from app.domains.copilot.us_options_context import (
    build_us_options_context,
    format_us_analyze_prompt_context,
    format_us_draft_prompt_context,
)
from app.domains.us_options.market_service import get_us_option_chain
from app.domains.us_options.schemas import OptionStrategyDraft, OptionStrategyLegDraft
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.engines.us_options.pricing_bsm import StrategyLegInput, simulate_strategy_payoff
from app.infra.redis_client import RedisRuntime
from app.services.agent_service import _resolve_llm_effective, _save_agent_pair
from app.services.llm_config_service import resolve_llm_route_chain
from app.storage.duckdb_client import DuckDBClient
from app.storage.us_duckdb_client import UsDuckDBClient
from app.utils.math_safe import safe_float

_FORBIDDEN_ASCII_RE = re.compile(r"\b(?:duckdb|redis|jwt|api|json|websocket|polygon|massive|opra)\b", re.IGNORECASE)
_SYSTEM_US_OPTIONS_PROMPT = (
    "你是专业的中文美股期权量化交易副驾驶，精通 GEX 伽马结构、Zero Gamma 翻转位、Max Pain、IVR 波动率分位与期权组合风控。"
    "请全部使用中文交易员自然语言与通用期权简称（Call/Put、IV/IVR、Delta/Gamma/Theta/Vega、OI、GEX、0DTE、Max Pain、ITM/ATM/OTM），"
    "严禁出现任何底层技术词汇或供应商名称。"
)
_BUDGET_RE = re.compile(r"(?:<=|不超过|最多|小于)\s*\$?\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:美元|USD|\$)", re.IGNORECASE)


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
) -> str | None:
    """Call OpenAI-compatible Chat Completions endpoint cleanly; returns raw string or None."""
    chain = resolve_llm_route_chain("reasoning", settings=settings, db=db)
    base_url, model, api_key = chain[0]
    text, _p, _c = await call_openai_chat_metered(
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
    spot = safe_float(ctx.get("spot_price"), 0.0)
    pct = safe_float(ctx.get("pct_chg"), 0.0)
    ivr = safe_float(ctx.get("ivr"), 50.0)
    cw = ctx.get("call_wall")
    pw = ctx.get("put_wall")
    zg = ctx.get("zero_gamma_flip")
    mp = ctx.get("max_pain")
    net_gex = safe_float(ctx.get("total_net_gex"), 0.0)
    regime = "正伽马压制波动（高抛低吸占优）" if net_gex >= 0 else "负伽马放大波动（顺势突破占优）"
    iv_view = "隐含波动率处于偏高位，卖方策略或垂直价差性价比更高" if ivr >= 60 else (
        "隐含波动率偏低，买方布局或日历价差更具赔率" if ivr <= 35 else "隐含波动率处于中性区间，优先采用定义风险的价差组合"
    )
    flow_list = ctx.get("recent_flow_30m") or []
    flow_note = (
        f"近30分钟监测到 {len(flow_list)} 笔大单异动，领衔合约 {flow_list[0]['option_symbol']}（名义权利金约 ${flow_list[0]['notional_usd']:,.0f}）。"
        if flow_list
        else "近30分钟暂未触发超大额期权异动扫单。"
    )
    delay_hint = "（当前为15分钟延迟快照参考）" if ctx.get("is_delayed") else "（实时盘口参考）"
    return (
        f"【{sym} 期权结构研判】{delay_hint}\n"
        f"1. 标的现价 {spot:.2f}（{pct:+.2f}%），252日 IVR 分位 {ivr:.1f}%：{iv_view}。\n"
        f"2. GEX 关键位：上方 Call Wall {cw if cw is not None else '--'}，下方 Put Wall {pw if pw is not None else '--'}，"
        f"Zero Gamma 翻转位 {zg if zg is not None else '--'}，Max Pain 痛点 {mp if mp is not None else '--'}。\n"
        f"3. 交易体制判断：净 GEX 为 {net_gex:,.0f}，当前属于{regime}。\n"
        f"4. 资金流向提示：{flow_note}\n"
        f"5. 针对提问「{question}」的策略建议：以 Put Wall 为防守参考、Call Wall 为阶段止盈目标，严控单笔最大亏损。"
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


def _build_leg_draft(c: dict[str, Any], side: str, qty: int, dte: int) -> OptionStrategyLegDraft:
    occ = str(c["occ_symbol"]).upper()
    mid = round(max(0.05, safe_float(c.get("mid") or c.get("last") or c.get("ask"), 1.0)), 2)
    iv = round(max(0.05, safe_float(c.get("implied_volatility") or c.get("iv"), 0.42)), 4)
    return OptionStrategyLegDraft(
        occ_symbol=occ,
        option_symbol=occ,
        underlying=str(c["underlying"]).upper(),
        option_type="put" if str(c["contract_type"]).lower() == "put" else "call",
        side="SELL" if side.upper() == "SELL" else "BUY",
        strike=safe_float(c["strike"], 1.0),
        expiration=str(c["expiration"]),
        dte=max(0, dte),
        quantity=max(1, qty),
        contracts=max(1, qty),
        entry_price=mid,
        ref_price=mid,
        iv=iv,
    )


def _quant_strategy_draft_fallback(
    ctx: dict[str, Any],
    chain: dict[str, Any],
    prompt: str,
    budget_usd: float | None,
    engine_mode: str,
) -> OptionStrategyDraft:
    sym = ctx["underlying"]
    spot = max(0.5, safe_float(chain.get("spot_price") or ctx.get("spot_price"), 100.0))
    exp = str(chain["expiration"])
    try:
        dte = max(1, (date.fromisoformat(exp) - date.today()).days)
    except ValueError:
        dte = 14

    calls = sorted(chain.get("calls", []), key=lambda x: safe_float(x["strike"], 0.0))
    puts = sorted(chain.get("puts", []), key=lambda x: safe_float(x["strike"], 0.0))
    low_p = prompt.lower()

    is_neutral = any(k in low_p for k in ("中性", "震荡", "铁鹰", "iron condor", "straddle", "跨式", "波动率"))
    is_bearish = any(k in low_p for k in ("看跌", "看空", "做空", "bear", "put", "回调", "下跌"))

    legs: list[OptionStrategyLegDraft] = []
    strategy_type = "BULL_CALL_SPREAD"
    strategy_name = f"{sym} 牛市看涨垂直价差"
    market_view = "温和看涨"

    if is_neutral and len(calls) >= 2 and len(puts) >= 2:
        strategy_type = "IRON_CONDOR"
        strategy_name = f"{sym} 铁鹰中性震荡组合"
        market_view = "区间震荡收租"
        otm_calls = [c for c in calls if safe_float(c["strike"], 0.0) >= spot]
        otm_puts = [p for p in puts if safe_float(p["strike"], 0.0) <= spot]
        sc = otm_calls[0] if len(otm_calls) >= 2 else calls[-2]
        lc = otm_calls[1] if len(otm_calls) >= 2 else calls[-1]
        sp = otm_puts[-1] if len(otm_puts) >= 2 else puts[1]
        lp = otm_puts[-2] if len(otm_puts) >= 2 else puts[0]
        legs = [
            _build_leg_draft(sp, "SELL", 1, dte),
            _build_leg_draft(lp, "BUY", 1, dte),
            _build_leg_draft(sc, "SELL", 1, dte),
            _build_leg_draft(lc, "BUY", 1, dte),
        ]
    elif is_bearish and len(puts) >= 2:
        strategy_type = "BEAR_PUT_SPREAD"
        strategy_name = f"{sym} 熊市看跌垂直价差"
        market_view = "温和看跌"
        atm_idx = min(range(len(puts)), key=lambda i: abs(safe_float(puts[i]["strike"], 0.0) - spot))
        long_idx = min(len(puts) - 1, max(1, atm_idx))
        short_idx = max(0, long_idx - 1)
        legs = [
            _build_leg_draft(puts[long_idx], "BUY", 1, dte),
            _build_leg_draft(puts[short_idx], "SELL", 1, dte),
        ]
    elif is_bearish and len(puts) == 1:
        strategy_type = "LONG_PUT"
        strategy_name = f"{sym} 买入看跌期权"
        market_view = "温和看跌"
        legs = [_build_leg_draft(puts[0], "BUY", 1, dte)]
    elif len(calls) >= 2:
        # Select affordable call vertical spread respecting tight risk budget if specified
        best_pair: tuple[dict[str, Any], dict[str, Any], float] | None = None
        for i in range(len(calls) - 1):
            lc, sc = calls[i], calls[i + 1]
            if safe_float(lc["strike"]) < spot * 0.96:
                continue
            debit = max(0.05, safe_float(lc.get("mid") or lc.get("last"), 1.0) - safe_float(sc.get("mid") or sc.get("last"), 0.5)) * 100.0
            if budget_usd is not None and debit <= budget_usd:
                best_pair = (lc, sc, debit)
                break
            if best_pair is None or debit < best_pair[2]:
                best_pair = (lc, sc, debit)
        if best_pair is None:
            best_pair = (calls[0], calls[-1], 100.0)
        legs = [
            _build_leg_draft(best_pair[0], "BUY", 1, dte),
            _build_leg_draft(best_pair[1], "SELL", 1, dte),
        ]
    elif calls:
        strategy_type = "LONG_CALL"
        strategy_name = f"{sym} 买入看涨期权"
        legs = [_build_leg_draft(calls[len(calls) // 2], "BUY", 1, dte)]
    elif puts:
        strategy_type = "LONG_PUT" if is_bearish else "SHORT_PUT"
        strategy_name = f"{sym} 买入看跌期权" if is_bearish else f"{sym} 卖出看跌期权"
        market_view = "温和看跌" if is_bearish else "温和看涨"
        legs = [_build_leg_draft(puts[len(puts) // 2], "BUY" if is_bearish else "SELL", 1, dte)]

    if not legs:
        raise HTTPException(
            status_code=503,
            detail="当前暂无可用美股期权链数据，无法生成策略草案，请先配置或刷新行情数据源",
        )

    grid = [round(spot * (0.75 + 0.025 * i), 2) for i in range(21)]
    sim = simulate_strategy_payoff(
        [
            StrategyLegInput(
                option_type=lg.option_type,
                side=lg.side,
                strike=lg.strike,
                contracts=lg.contracts,
                entry_price=lg.entry_price,
                iv=lg.iv,
                dte=float(lg.dte),
                option_symbol=lg.occ_symbol,
            )
            for lg in legs
        ],
        grid,
        spot_current=spot,
    )
    raw_max_loss = abs(safe_float(sim.max_loss if sim.max_loss is not None else sim.grid_max_loss, 100.0))
    max_loss_est = round(raw_max_loss, 2)
    max_profit_est = round(safe_float(sim.max_profit, sim.grid_max_profit), 2) if sim.max_profit is not None else round(safe_float(sim.grid_max_profit, 0.0), 2)

    return OptionStrategyDraft(
        draft_id=f"draft-{uuid.uuid4().hex[:10]}",
        underlying=sym,
        underlying_symbol=sym,
        spot_price=spot,
        strategy_name=strategy_name,
        strategy_type=strategy_type,
        market_view=market_view,
        max_loss_usd=max_loss_est,
        max_loss_estimate=max_loss_est,
        max_profit_usd=max_profit_est,
        breakevens=[round(safe_float(b, spot), 2) for b in sim.breakevens],
        rationale=(
            f"基于 {sym} 现价 {spot:.2f}、Call Wall {ctx.get('call_wall') or '--'} / "
            f"Put Wall {ctx.get('put_wall') or '--'} 与 252日 IVR {ctx.get('ivr', 50):.1f}% 构建定义风险期权组合。"
        ),
        risk_warnings=[
            "期权存在时间价值衰减（Theta）与隐含波动率回落风险，建议在盈亏沙盘验证不同情景后再记录跟踪。",
            "本策略草案仅供模拟推演与研究记录，不构成实盘下单指令。",
        ],
        legs=legs,
        is_delayed=bool(ctx.get("is_delayed", True)),
        delay_minutes=int(ctx.get("delay_minutes", 15)),
        engine_mode=engine_mode,
    )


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
        llm_reply = await _call_llm_json(_SYSTEM_US_OPTIONS_PROMPT, user_prompt, cfg, db=db)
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

        _save_agent_pair(db, user_id, "us_options_copilot", sym, question, analysis, market="US", asset_class="OPTION")
        latency_ms = int((time.perf_counter() - t0) * 1000)
        write_audit_log(db, category="user_action", action="us_copilot_analyze", actor_user_id=user_id or None, resource_type="us_copilot", resource_id=sym, latency_ms=latency_ms, detail={"engine": engine_mode})
        llm_used = engine_mode == "大模型"
        model_name = _resolve_llm_effective(cfg, db=db)[1] if llm_used else ""
        finalize_ai_usage(
            db, agent_role="us_options_copilot", user_id=user_id or None, symbol=sym,
            llm_used=llm_used, model_name=model_name, engine_mode=engine_mode,
            prompt_tokens=p_tok, completion_tokens=c_tok, status_str="OK", latency_ms=latency_ms, settings=cfg,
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
            db, agent_role="us_options_copilot", user_id=user_id or None, symbol=sym,
            llm_used=False, engine_mode="内置量化策略引擎", status_str="ERROR",
            latency_ms=int((time.perf_counter() - t0) * 1000), settings=cfg,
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
        target_exp = next((e["expiration"] for e in exps if int(e.get("dte", 0)) >= 3), exps[0]["expiration"] if exps else None)
        chain = get_us_option_chain(db, sym, expiration=target_exp, settings=cfg, rt=rt, us_db=us_db)
        if not (chain.get("calls") or []) and not (chain.get("puts") or []):
            raise HTTPException(
                status_code=503,
                detail="当前暂无可用美股期权链数据，无法生成策略草案，请先配置或刷新行情数据源",
            )
        budget = _extract_budget_usd(prompt, max_loss_usd)

        draft: OptionStrategyDraft | None = None
        engine_mode = "内置量化策略引擎"

        draft_prompt = (
            f"请为 {sym}（现价 {ctx['spot_price']}，到期日 {chain['expiration']}）根据需求「{prompt}」"
            f"仅输出一个严格合法的 OptionStrategyDraft 结构对象（不要 Markdown 围栏），必填字段："
            f"draft_id, underlying, underlying_symbol, spot_price, strategy_name, strategy_type, market_view, "
            f"max_loss_usd, max_loss_estimate, max_profit_usd, breakevens, rationale, risk_warnings(字符串数组), "
            f"legs(至少1腿，含 occ_symbol, option_symbol, underlying, option_type(call/put), side(BUY/SELL), "
            f"strike, expiration, dte, quantity, contracts, entry_price, ref_price, iv)。\n"
            f"{format_us_draft_prompt_context(ctx, chain, budget)}"
        )
        reset_last_llm_usage()
        raw_llm = await _call_llm_json(_SYSTEM_US_OPTIONS_PROMPT, draft_prompt, cfg, db=db)
        p_tok, c_tok = 0, 0
        if raw_llm:
            try:
                parsed = json.loads(_strip_code_fence(raw_llm))
                candidate = OptionStrategyDraft.model_validate(parsed)
                if _validate_draft_legs(candidate, sym) and not _draft_has_forbidden_terms(candidate):
                    draft = candidate.model_copy(update={"engine_mode": "大模型"})
                    engine_mode = "大模型"
                    p_tok, c_tok = pop_last_llm_usage(
                        prompt_chars=len(_SYSTEM_US_OPTIONS_PROMPT) + len(draft_prompt),
                        completion_chars=len(raw_llm),
                    )
            except Exception:
                draft = None

        if draft is None:
            draft = _quant_strategy_draft_fallback(ctx, chain, prompt, budget, engine_mode)

        _save_agent_pair(db, user_id, "us_options_draft", sym, prompt, f"{draft.strategy_name}（{draft.strategy_type}）：{draft.rationale}", market="US", asset_class="OPTION")
        latency_ms = int((time.perf_counter() - t0) * 1000)
        write_audit_log(db, category="user_action", action="us_copilot_strategy_draft", actor_user_id=user_id or None, resource_type="us_copilot", resource_id=sym, latency_ms=latency_ms, detail={"engine": engine_mode, "strategy_type": draft.strategy_type, "legs": len(draft.legs)})
        llm_used = engine_mode == "大模型"
        model_name = _resolve_llm_effective(cfg, db=db)[1] if llm_used else ""
        finalize_ai_usage(
            db, agent_role="us_options_draft", user_id=user_id or None, symbol=sym,
            llm_used=llm_used, model_name=model_name, engine_mode=engine_mode,
            prompt_tokens=p_tok, completion_tokens=c_tok, status_str="OK", latency_ms=latency_ms, settings=cfg,
        )
        return draft
    except Exception:
        finalize_ai_usage(
            db, agent_role="us_options_draft", user_id=user_id or None, symbol=sym,
            llm_used=False, engine_mode="内置量化策略引擎", status_str="ERROR",
            latency_ms=int((time.perf_counter() - t0) * 1000), settings=cfg,
        )
        raise
