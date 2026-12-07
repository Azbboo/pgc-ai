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

import certifi
import httpx

from app.config import Settings
from app.domains.admin.ai_usage_service import record_ai_usage_event
from app.domains.audit.logger import write_audit_log
from app.services.hotmoney_review_service import get_hotmoney_panoramic_review
from app.services.llm_config_service import (
    _resolve_llm_effective,
    _runtime_llm_cfg,
    _runtime_llm_lock,
    get_redacted_llm_status,
    load_persisted_llm_config,
    set_runtime_llm_config,
)
from app.services.market_data_service import get_universal_kline, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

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
    q = kdata["quote"]
    curated = kdata.get("curated") or {}
    chip_bins = kdata.get("chip_bins") or []
    peak_chip = max(chip_bins, key=lambda b: b["weight"])["price"] if chip_bins else q["price"]

    ma_trend = "多头排列（趋势向上）" if (q["price"] >= q["ma5"] >= q["ma10"] >= q["ma20"]) else (
        "跌破10日均线（弱势破位）" if q["price"] < q["ma10"] else "均线震荡整理"
    )
    macd_state = "水上金叉放红（动能偏强）" if (q["dif"] >= q["dea"] and q["macd"] > 0) else (
        "死叉走弱（动能偏空）" if q["dif"] < q["dea"] else "零轴附近粘合"
    )
    pb_checks = []
    if curated.get("pb_checks_json"):
        raw = curated["pb_checks_json"]
        pb_checks = json.loads(raw) if isinstance(raw, str) else raw

    # v5.0: Ground AI Copilot with real LHB seats, popularity crowding, anomaly redline & catalysts
    intel_ctx: dict[str, Any] = {}
    try:
        from app.services.intel_service import get_stock_intel_dossier

        dossier = get_stock_intel_dossier(db, kdata["symbol"])
        lhb_latest = (dossier.get("lhb") or {}).get("latest") or {}
        anom = dossier.get("anomaly") or {}
        crowd = dossier.get("crowding") or {}
        pop = dossier.get("popularity") or {}
        cats = dossier.get("catalysts") or []
        clips = dossier.get("related_clips") or []
        intel_ctx = {
            "hot_rank": pop.get("best_rank"),
            "crowd_label": str(crowd.get("signal_label") or "常态关注"),
            "crowd_score": int(crowd.get("crowd_score") or 0),
            "crowd_verdict": str(crowd.get("verdict_text") or ""),
            "lhb_profile": str(lhb_latest.get("seat_profile") or ""),
            "lhb_net_yi": safe_float(lhb_latest.get("net_yi"), 0.0) if lhb_latest else None,
            "lhb_note": str(lhb_latest.get("profile_note") or ""),
            "anomaly_risk": str(anom.get("risk_level") or "SAFE"),
            "anomaly_room": safe_float(anom.get("room_to_trigger_pct"), 100.0),
            "anomaly_note": str(anom.get("forecast_note") or ""),
            "top_catalyst": str(cats[0]["title"]) if cats else "",
            "clip_count": len(clips),
        }
        try:
            from app.domains.trading_agent.service import get_stock_agent_verdict

            av = get_stock_agent_verdict(db, kdata["symbol"])
            if av.get("has_verdict") and av.get("pick"):
                pk = av["pick"]
                intel_ctx["agent_grade"] = str(pk.get("grade") or "")
                intel_ctx["agent_summary"] = str(pk.get("conviction_summary") or "")
                intel_ctx["agent_risks"] = list(pk.get("risk_counterpoints") or [])[:2]
        except Exception:
            pass
    except Exception:
        intel_ctx = {}

    return {
        "symbol": kdata["symbol"],
        "name": kdata["name"],
        "industry": kdata["industry"],
        "price": q["price"],
        "pctChg": q["pctChg"],
        "volMult": q["volMult"],
        "ma5": q["ma5"],
        "ma10": q["ma10"],
        "ma20": q["ma20"],
        "ma60": q["ma60"],
        "ma_trend": ma_trend,
        "dif": q["dif"],
        "dea": q["dea"],
        "macd": q["macd"],
        "macd_state": macd_state,
        "peak_chip_price": peak_chip,
        "pool_role": curated.get("pool_role", "NORMAL"),
        "drv_tag": curated.get("drv_tag", ""),
        "strike_low": safe_float(curated.get("strike_low"), round(q["ma5"] * 0.985, 2)),
        "strike_high": safe_float(curated.get("strike_high"), round(q["ma5"] * 1.01, 2)),
        "stop_price": safe_float(curated.get("stop_price"), round(q["ma10"] * 0.96, 2)),
        "target_price": safe_float(curated.get("target_price"), round(q["price"] * 1.15, 2)),
        "pb_checks": pb_checks,
        "why_pick": str(curated.get("why_pick") or ""),
        "play_note": str(curated.get("play_note") or ""),
        "fund_pct": int(curated.get("fund_pct") or 60),
        "pos_pct": int(curated.get("pos_pct") or 40),
        "meta_pct": int(curated.get("meta_pct") or 0),
        "intel": intel_ctx,
    }


def _format_intel_prompt_block(ctx: dict[str, Any]) -> str:
    intel = ctx.get("intel") or {}
    if not intel:
        return ""
    parts: list[str] = []
    if intel.get("hot_rank"):
        parts.append(f"全网人气第{intel['hot_rank']}名（{intel.get('crowd_label', '')}，拥挤度{intel.get('crowd_score', 0)}分）")
    else:
        parts.append(f"舆情定性：{intel.get('crowd_label', '常态关注')}")
    if intel.get("lhb_profile"):
        parts.append(f"龙虎榜：{intel['lhb_profile']}（净额 {safe_float(intel.get('lhb_net_yi')):+.2f}亿，{intel.get('lhb_note', '')}）")
    if intel.get("anomaly_risk") in ("DANGER", "WATCH"):
        parts.append(f"监管异动：{intel.get('anomaly_note', '')}")
    if intel.get("top_catalyst"):
        parts.append(f"核心催化：{intel['top_catalyst']}")
    if intel.get("clip_count"):
        parts.append(f"已有 {intel['clip_count']} 篇社区/大V复盘剪藏提及该股")
    if intel.get("agent_summary"):
        parts.append(f"最新情报研判（{intel.get('agent_grade', '')}级）：{intel['agent_summary']}")
    return "；".join(parts)


def _quant_diagnose_fallback(ctx: dict[str, Any], question: str) -> str:
    """Instant pure-trader Chinese stock diagnosis grounded in real numbers + LHB/crowding intel."""
    role = ctx["pool_role"]
    intel = ctx.get("intel") or {}
    passed = sum(1 for c in ctx["pb_checks"] if c.get("ok"))
    lines = [
        f"### {ctx['name']}（{ctx['symbol']}）实时诊股结论",
        f"- **盘面量价**：现价 **{ctx['price']:.2f}**（{ctx['pctChg']:+.2f}%），量比 **{ctx['volMult']:.2f}倍**；均线呈「{ctx['ma_trend']}」（5日线 {ctx['ma5']:.2f} / 10日线 {ctx['ma10']:.2f} / 20日线 {ctx['ma20']:.2f}）。",
        f"- **动能与筹码**：MACD 状态「{ctx['macd_state']}」，近阶段筹码最密集峰位于 **{ctx['peak_chip_price']:.2f}** 元附近。",
    ]

    if intel:
        rk_txt = f"人气第 **{intel['hot_rank']}** 名，" if intel.get("hot_rank") else ""
        lines.append(
            f"- **人气与拥挤度**：{rk_txt}定性「**{intel.get('crowd_label', '常态关注')}**」— {intel.get('crowd_verdict', '')}"
        )
        if intel.get("lhb_profile"):
            lines.append(
                f"- **游资龙虎榜**：**{intel['lhb_profile']}**（净额 {safe_float(intel.get('lhb_net_yi')):+.2f} 亿），{intel.get('lhb_note', '')}"
            )
        if intel.get("anomaly_risk") in ("DANGER", "WATCH"):
            lines.append(f"- **监管异动提醒**：{intel.get('anomaly_note', '')}")
        if intel.get("top_catalyst"):
            lines.append(f"- **题材催化**：{intel['top_catalyst']}")

    if role in ("WATCH_META", "REJECT"):
        lines.append(
            f"- **风险提示**：该股属于**{'题材退潮/玄学炒作反例' if role == 'WATCH_META' else '板块后排跟风标的'}**（玄学情绪占比 {ctx['meta_pct']}%），严禁把破位阴跌或午后补涨当作低吸机会！"
        )
        lines.append(f"- **应对建议**：{ctx['play_note'] or '坚决回避，不抄底、不追高，把仓位留给主线前排真核。'}")
    else:
        check_hint = f"回踩买点体检 **{passed}/4 项达标**" if ctx["pb_checks"] else "处于常规跟踪观察池"
        lines.append(
            f"- **买卖点参考**：{check_hint}。建议关注 **{ctx['strike_low']:.2f} ~ {ctx['strike_high']:.2f}** 附近缩量分歧低吸机会，纪律止损参考 **{ctx['stop_price']:.2f}**，波段目标看 **{ctx['target_price']:.2f}**。"
        )
        if ctx["why_pick"]:
            lines.append(f"- **核心逻辑**：{ctx['why_pick']}")
        if "追" in question or "高" in question:
            lines.append("- **针对你的提问**：切忌在情绪高潮或盘中拉升 +5% 以上追高，等回踩分时均价线或 5 日线缩量承接再动手，盈亏比优势才在自己这边。")
        elif "止损" in question:
            lines.append(f"- **止损纪律**：收盘有效跌破 10 日线或预设止损价 {ctx['stop_price']:.2f} 即无条件减仓离场，防止小亏拖成深套。")
        else:
            lines.append("- **操盘提醒**：盯紧所属板块当日涨停活口数量与分时均价线承接，线上顺势持有、线下不盲目补仓。")

    return "\n".join(lines)


def _quant_sentinel_fallback(db: DuckDBClient, symbol: str | None, event_text: str) -> str:
    if symbol:
        ctx = _build_stock_grounding_context(db, symbol)
        is_risk = ctx["pool_role"] in ("WATCH_META", "REJECT")
        if is_risk:
            return (
                f"【盯盘哨兵预警 · {ctx['name']}】触发信号：{event_text}。\n"
                f"1. 当前处于退潮或后排弱势结构（现价 {ctx['price']:.2f}，{ctx['ma_trend']}），承接极弱；\n"
                f"2. 严禁盲目接飞刀抄底，先看主线前排核心资金回流方向；\n"
                f"3. 若仍持有，反弹无力反抽均价线即应果断控险减仓。"
            )
        return (
            f"【盯盘哨兵研判 · {ctx['name']}】触发信号：{event_text}。\n"
            f"1. 现价 {ctx['price']:.2f}（{ctx['pctChg']:+.2f}%），量比 {ctx['volMult']:.2f}倍，均线呈「{ctx['ma_trend']}」；\n"
            f"2. 重点观察分时均价线与 {ctx['strike_low']:.2f}~{ctx['strike_high']:.2f} 附近资金承接是否放量转强；\n"
            f"3. 严格执行预设止损 {ctx['stop_price']:.2f}，不追高、不临时改纪律。"
        )
    return (
        f"【盘中盯盘哨兵】{event_text}\n"
        "1. 资金正围绕硬科技与主线容量核心抱团，留意板块 5 分钟涨速与早盘封单强度；\n"
        "2. 跷跷板效应下前期玄学退潮股容易遭遇资金抽血急杀，切勿逆势抄底；\n"
        "3. 14:00 后普涨高潮期拒绝追买后排补涨首板，耐心等核心缩量回踩。"
    )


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
) -> str | None:
    """Call OpenAI-compatible Chat Completions endpoint cleanly; returns None on unavailability."""
    base_url, model, api_key = _resolve_llm_effective(settings)
    if not api_key:
        return None
    url = f"{base_url}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "temperature": 0.4,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=28.0, verify=certifi.where()) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                return None
            data = resp.json()
            choices = data.get("choices") or []
            if choices:
                return str(choices[0].get("message", {}).get("content") or "").strip() or None
    except Exception:
        return None
    return None


async def _stream_openai_compat_llm(
    system_prompt: str,
    user_prompt: str,
    fallback_text: str,
    settings: Settings | None = None,
    *,
    stream_meta: dict[str, Any] | None = None,
) -> AsyncIterator[str]:
    """Stream tokens from OpenAI-compatible LLM, or stream chunked quant fallback seamlessly."""
    base_url, model, api_key = _resolve_llm_effective(settings)
    if api_key:
        url = f"{base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        payload = {
            "model": model,
            "stream": True,
            "temperature": 0.4,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        try:
            yielded = False
            async with httpx.AsyncClient(timeout=35.0, verify=certifi.where()) as client:
                async with client.stream("POST", url, headers=headers, json=payload) as resp:
                    if resp.status_code == 200:
                        async for line in resp.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            chunk = line[5:].strip()
                            if chunk == "[DONE]":
                                break
                            try:
                                obj = json.loads(chunk)
                                delta = obj.get("choices", [{}])[0].get("delta", {}).get("content")
                                if delta:
                                    yielded = True
                                    yield str(delta)
                            except Exception:
                                continue
            if yielded:
                if stream_meta is not None:
                    stream_meta["engine"] = "大模型"
                    stream_meta["model"] = model
                return
        except Exception:
            pass

    if stream_meta is not None:
        stream_meta["engine"] = "量化引擎"
        stream_meta["model"] = ""
    # Seamless quant-engine fallback chunked streaming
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
    db: DuckDBClient, user_id: str, role: str, symbol: str, engine: str, status: str, t0: float, settings: Settings | None
) -> None:
    model_name = _resolve_llm_effective(settings, db=db)[1] if engine == "大模型" else ""
    record_ai_usage_event(db, user_id=user_id or None, agent_role=role, symbol=symbol, engine_mode=engine, model_name=model_name, status=status, latency_ms=int((time.perf_counter() - t0) * 1000))


async def run_stock_analyst(db: DuckDBClient, user_id: str, symbol: str, question: str, settings: Settings | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    sym = normalize_symbol(symbol)
    try:
        ctx = _build_stock_grounding_context(db, sym)
        fallback = _quant_diagnose_fallback(ctx, question)
        intel_block = _format_intel_prompt_block(ctx)
        user_prompt = (
            f"当前查看股票：{ctx['name']}（{ctx['symbol']}，板块：{ctx['industry']}）。\n"
            f"最新数据：现价 {ctx['price']}，涨跌幅 {ctx['pctChg']}%，量比 {ctx['volMult']}倍，"
            f"均线 MA5={ctx['ma5']} / MA10={ctx['ma10']} / MA20={ctx['ma20']} / MA60={ctx['ma60']}（{ctx['ma_trend']}），"
            f"MACD({ctx['macd_state']})，筹码峰 {ctx['peak_chip_price']}，参考低吸带 {ctx['strike_low']}~{ctx['strike_high']}，止损 {ctx['stop_price']}。\n"
            + (f"游资与舆情情报：{intel_block}\n" if intel_block else "")
            + f"用户提问：{question}"
        )
        llm_reply = await _call_openai_compat_llm(SYSTEM_TRADER_PROMPT, user_prompt, settings)
        content = llm_reply or fallback
        engine = "大模型" if llm_reply else "量化引擎"
        _save_agent_pair(db, user_id, "analyst", sym, question, content)
        write_audit_log(db, category="user_action", action="ai_diagnose", actor_user_id=user_id or None, resource_type="stock", resource_id=sym, latency_ms=int((time.perf_counter() - t0) * 1000), detail={"engine": engine, "stream": False})
        _record_agent_usage(db, user_id, "analyst", sym, engine, "OK", t0, settings)
        return {"agent": "个股诊股助手", "symbol": sym, "name": ctx["name"], "engine": engine, "content": content}
    except Exception:
        _record_agent_usage(db, user_id, "analyst", sym, "量化引擎", "ERROR", t0, settings)
        raise


async def stream_stock_analyst(db: DuckDBClient, user_id: str, symbol: str, question: str, settings: Settings | None = None) -> AsyncIterator[str]:
    t0 = time.perf_counter()
    sym = normalize_symbol(symbol)
    stream_meta: dict[str, Any] = {"engine": "量化引擎", "model": ""}
    status_val = "ERROR"
    try:
        ctx = _build_stock_grounding_context(db, sym)
        fallback = _quant_diagnose_fallback(ctx, question)
        intel_block = _format_intel_prompt_block(ctx)
        user_prompt = (
            f"股票：{ctx['name']}({ctx['symbol']})，板块：{ctx['industry']}，现价 {ctx['price']}({ctx['pctChg']:+.2f}%)，"
            f"量比 {ctx['volMult']}倍，MA5={ctx['ma5']}/MA10={ctx['ma10']}/MA20={ctx['ma20']}（{ctx['ma_trend']}），"
            f"MACD：{ctx['macd_state']}，筹码密集峰：{ctx['peak_chip_price']}，低吸带：{ctx['strike_low']}~{ctx['strike_high']}，止损：{ctx['stop_price']}。\n"
            + (f"游资与舆情情报：{intel_block}\n" if intel_block else "")
            + f"问题：{question}"
        )
        full: list[str] = []
        async for chunk in _stream_openai_compat_llm(SYSTEM_TRADER_PROMPT, user_prompt, fallback, settings, stream_meta=stream_meta):
            full.append(chunk)
            yield f"data: {json.dumps({'delta': chunk}, ensure_ascii=False)}\n\n"
        _save_agent_pair(db, user_id, "analyst", sym, question, "".join(full))
        write_audit_log(db, category="user_action", action="ai_diagnose", actor_user_id=user_id or None, resource_type="stock", resource_id=sym, latency_ms=int((time.perf_counter() - t0) * 1000), detail={"engine": stream_meta["engine"], "stream": True})
        status_val = "OK"
        yield "data: [DONE]\n\n"
    finally:
        _record_agent_usage(db, user_id, "analyst", sym, str(stream_meta["engine"]), status_val, t0, settings)


async def run_sentinel_brief(db: DuckDBClient, user_id: str, symbol: str | None, event_text: str, settings: Settings | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    sym = normalize_symbol(symbol) if symbol else ""
    try:
        fallback = _quant_sentinel_fallback(db, sym or None, event_text)
        user_prompt = f"盘中触发监控异动：{event_text}（标的：{sym or '全市场'}）。请用不超过 3 句话给出实盘定性与应对动作。"
        llm_reply = await _call_openai_compat_llm(SYSTEM_TRADER_PROMPT, user_prompt, settings)
        content = llm_reply or fallback
        engine = "大模型" if llm_reply else "量化引擎"
        _save_agent_msg(db, user_id, "sentinel", sym, "assistant", content)
        write_audit_log(db, category="user_action", action="ai_sentinel", actor_user_id=user_id or None, resource_type="stock", resource_id=sym, latency_ms=int((time.perf_counter() - t0) * 1000), detail={"engine": engine})
        _record_agent_usage(db, user_id, "sentinel", sym, engine, "OK", t0, settings)
        return {"agent": "盘中盯盘哨兵", "symbol": sym, "engine": engine, "content": content}
    except Exception:
        _record_agent_usage(db, user_id, "sentinel", sym, "量化引擎", "ERROR", t0, settings)
        raise


async def run_daily_reviewer(db: DuckDBClient, user_id: str, trade_date: str | None = None, settings: Settings | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        fallback = _quant_daily_review_fallback(db, trade_date=trade_date)
        user_prompt = (
            "请你以实战派一线游资（类似陈小群、炒股养家的盘后复盘帖口吻：犀利克制、不讲官话、直击情绪预期差、先手后手与承接），"
            "基于以下当日真实盘面数据，润色并输出一份可直接照着实盘操作的《盘后复盘与明日博弈剧本》，保留具体标的与锚定观察点：\n"
            f"{fallback}"
        )
        llm_reply = await _call_openai_compat_llm(SYSTEM_TRADER_PROMPT, user_prompt, settings)
        content = llm_reply or fallback
        engine = "大模型" if llm_reply else "游资量化引擎"
        _save_agent_pair(db, user_id, "reviewer", "", f"生成 {trade_date or '当日'} 游资盘后复盘与明日剧本", content)
        write_audit_log(db, category="user_action", action="ai_daily_review", actor_user_id=user_id or None, resource_type="daily_review", resource_id=trade_date or "latest", latency_ms=int((time.perf_counter() - t0) * 1000), detail={"engine": engine})
        _record_agent_usage(db, user_id, "reviewer", "", engine, "OK", t0, settings)
        return {"agent": "盘后复盘助理", "engine": engine, "content": content}
    except Exception:
        _record_agent_usage(db, user_id, "reviewer", "", "游资量化引擎", "ERROR", t0, settings)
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
    if not user_id:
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
