"""Layer-2 Dual-Channel AI Scorer (`pro` Long + `risk` Cold-Blooded Risk) for 09:25 Call Auction."""

from __future__ import annotations

import asyncio
import json
import re
import statistics
import time
from collections.abc import Awaitable, Callable
from typing import Any

import certifi
import httpx

from app.config import Settings, get_settings
from app.domains.copilot.metering import (
    extract_usage_from_response,
    record_background_llm_usage,
    should_degrade_llm_for_budget,
)
from app.services.llm_config_service import resolve_llm_for_tier
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import clamp, safe_float

from .case_selector import retrieve_similar_cases as retrieve_similar_cases
from .tail_guard import TAIL_TRAJECTORY_FIELDS, anti_nuke_only

_FORBIDDEN_TECH_TEXT_RE = re.compile(
    r"\b(?:DuckDB|Redis|MeoZ|JSON|API|WebSocket|SEVERE_DUMP|MILD_FADE|TAIL_SURGE|STEADY|"
    r"r09_anti_nuke|r08_weak_to_strong|r03_leader_relay|auction_hunter)\b",
    re.IGNORECASE,
)

LlmJsonCaller = Callable[[str, str, str, str, str, float], Awaitable[dict[str, Any] | None]]

_PRO_SYSTEM_PROMPT = (
    "你是A股超短线龙头战法主买决策专家。基于严格T-1及以前事实与09:25竞价数据，"
    "按六步思维链评估（身份->位置->节点分歧一致->量价->辨识度->历史相似案例），"
    "核心博弈观：竞价温和分歧换手(+1%~+5.5%)为良性、高位3板+一致加速(>8%)防兑现、一字买不到给低分。"
    '仅输出JSON对象：{"pro_score": 0到100整数, "thesis": "不超过80字纯股民中文做多逻辑"}。'
)

_RISK_SYSTEM_PROMPT = (
    "你是冷血A股龙头战法风控官。你的职责是识别『今日勉强封板但明日必然低开兑现』的接盘陷阱及四类硬伤："
    "身份硬伤(跟风杂毛/独狼)、位置硬伤(题材第4+被动跟涨)、节点硬伤(退潮接力/高潮加速)、"
    "个股硬伤(撤封gone/高位滞涨/异动红线/拉萨套壳接盘)。"
    "若触及一字买不到、ST、重大利空、10日异动红线DANGER、套壳或撤封消失等一票否决硬伤，设veto为true。"
    "尾段砸盘或09:24涨停封板尾段砸开（SEVERE_DUMP）属于硬风险，仅单独命中断板低开防核反抽"
    "（r09_anti_nuke）时豁免这项风险。"
    '仅输出JSON对象：{"k3_risk": 0到100整数, "veto": true或false, "risk_reason": "不超过60字纯股民中文风控拦截理由"}。'
)


def _derive_role_label(prev_boards: int, prev_broken: bool, ret_20d: float, prev_amt_yi: float) -> str:
    if prev_boards >= 3:
        return "情绪标杆"
    if prev_boards == 2:
        return "主线核心"
    if prev_boards == 1 or prev_broken:
        return "主线龙头候选"
    if prev_amt_yi >= 15.0 and ret_20d >= 12.0:
        return "趋势中军"
    if ret_20d <= -10.0:
        return "超跌反弹"
    return "独立逻辑"


def _derive_stage_label(emotion_stage: str, prev_boards: int) -> str:
    if emotion_stage == "unknown":
        return "情绪待核"
    if emotion_stage == "ebb":
        return "退潮"
    if emotion_stage == "climax" or prev_boards >= 3:
        return "高位博弈" if prev_boards >= 3 else "加速"
    if emotion_stage in ("ferment", "diverge"):
        return "发酵"
    return "启动"


def build_8dim_stock_brief(
    db: DuckDBClient,
    candidate: dict[str, Any],
    *,
    trade_date: str,
    prev_ctx: dict[str, Any],
    lhb_ctx: dict[str, Any] | None = None,
    safety_ctx: dict[str, Any] | None = None,
    emotion_stage: str = "ferment",
) -> dict[str, Any]:
    """Build strictly zero-lookahead 8-dimensional stock brief at 09:25."""
    sym = str(candidate.get("symbol") or "").upper()
    prev_boards = int(prev_ctx.get("prev_boards") or 0)
    prev_broken = bool(prev_ctx.get("prev_is_broken"))
    prev_amt_yi = round(safe_float(prev_ctx.get("prev_amount_yi"), 0.0), 2)
    ret_5d = round(safe_float(prev_ctx.get("ret_5d"), 0.0), 2)
    ret_20d = round(safe_float(prev_ctx.get("ret_20d"), 0.0), 2)
    zt_20d = int(prev_ctx.get("zt_count_20d") or 0)
    max_b_20d = int(prev_ctx.get("max_board_20d") or prev_boards)

    lhb_prof = str((lhb_ctx or {}).get("seat_profile") or "近3日未上榜")
    lhb_net = round(safe_float((lhb_ctx or {}).get("net_yi"), 0.0), 2)
    anom_risk = str((safety_ctx or {}).get("risk_level") or "SAFE")
    dev_10d = round(safe_float((safety_ctx or {}).get("dev_10d_pct"), 0.0), 1)
    room_pct = round(safe_float((safety_ctx or {}).get("room_to_trigger_pct"), 100.0), 1)

    brief = {
        "symbol": sym,
        "name": str(candidate.get("name") or sym),
        "trade_date": trade_date,
        "role_label": _derive_role_label(prev_boards, prev_broken, ret_20d, prev_amt_yi)
        if prev_ctx
        else "资料待核",
        "prev_boards": prev_boards if prev_ctx else None,
        "ret_10d": prev_ctx.get("ret_10d") if prev_ctx.get("history_10d") else None,
        "circ_mv_yi": candidate.get("circ_mv_yi") if safe_float(candidate.get("circ_mv_yi")) > 0 else None,
        "peer_rank": int(candidate.get("peer_rank") or 99),
        "stage_label": _derive_stage_label(emotion_stage, prev_boards),
        "recognition_20d": {"zt_count_20d": zt_20d, "max_board_20d": max_b_20d},
        "theme_resonance": {
            "sector_name": str(candidate.get("sector_name") or ""),
            "sector_score": int(candidate.get("sector_score") or 10),
            "prev_sector_zt": int(prev_ctx.get("prev_sector_zt") or 0),
        },
        "prev_zt_quality_and_pos": {
            "prev_boards": prev_boards,
            "prev_is_broken": prev_broken,
            "prev_first_time": str(prev_ctx.get("prev_first_time") or ""),
            "prev_open_times": int(prev_ctx.get("prev_open_times") or 0),
            "ret_5d": ret_5d if prev_ctx.get("ret_5d") is not None else None,
            "ret_20d": ret_20d if prev_ctx.get("ret_20d") is not None else None,
        },
        "lhb_authenticity": {"seat_profile": lhb_prof, "net_yi": lhb_net},
        "anomaly_safety_distance": {
            "risk_level": anom_risk,
            "dev_10d_pct": dev_10d,
            "room_to_trigger_pct": room_pct,
        },
        "auction_metrics": {
            "open_bid_pct": round(safe_float(candidate.get("open_bid_pct")), 2),
            "auc_pct_chg": round(safe_float(candidate.get("auc_pct_chg"), 0.0), 2),
            "auc_vol_ratio": round(safe_float(candidate.get("auc_vol_ratio"), 0.0), 2),
            "auc_to_pre_vol_pct": round(safe_float(candidate.get("auc_to_pre_vol_pct"), 0.0), 2),
            "seal_state": str(candidate.get("seal_state") or "none"),
            "hunter_score": round(safe_float(candidate.get("hunter_score"), 0.0), 1),
        },
    }
    if candidate.get("tail_pattern"):
        brief["tail_trajectory"] = {k: candidate.get(k) for k in TAIL_TRAJECTORY_FIELDS}
    return brief


def _extract_json_dict(raw_text: str) -> dict[str, Any] | None:
    txt = str(raw_text or "").strip()
    if not txt:
        return None
    try:
        obj = json.loads(txt)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", txt)
    if m:
        try:
            obj = json.loads(m.group(0))
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None
    return None


async def _default_openai_json_caller(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    *,
    usage_acc: list[tuple[int, int]] | None = None,
) -> dict[str, Any] | None:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "max_tokens": 260,
    }
    try:
        async with httpx.AsyncClient(verify=certifi.where(), timeout=18.0) as client:
            resp = await client.post(f"{base_url.rstrip('/')}/chat/completions", headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
            content = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
            if usage_acc is not None:
                p_t, c_t, _ = extract_usage_from_response(
                    data,
                    prompt_chars=len(system_prompt) + len(user_prompt),
                    completion_chars=len(content),
                )
                usage_acc.append((p_t, c_t))
            return _extract_json_dict(content)
    except Exception:
        return None


def _quant_stat_fallback(
    candidate: dict[str, Any],
    brief: dict[str, Any],
    *,
    emotion_stage: str,
) -> tuple[float, float, bool, str, str]:
    """Deterministic statistical fallback (`量化规则视图`, never pretending to be LLM)."""
    h_score = safe_float(candidate.get("hunter_score"), 65.0)
    auc_pct = safe_float(candidate.get("auc_pct_chg"), 0.0)
    sec_sc = safe_float(candidate.get("sector_score"), 10.0)
    seal_state = str(candidate.get("seal_state") or "none")
    gate_passed = bool(candidate.get("gate_passed", True))
    anom_risk = str((brief.get("anomaly_safety_distance") or {}).get("risk_level") or "SAFE")
    lhb_prof = str((brief.get("lhb_authenticity") or {}).get("seat_profile") or "")

    pro = clamp(h_score * 0.68 + (sec_sc - 10.0) * 1.4, 15.0, 92.0)
    if 1.5 <= auc_pct <= 5.0:
        pro = min(94.0, pro + 6.0)

    risk = 22.0
    reasons: list[str] = []
    if auc_pct >= 8.0 or candidate.get("chg_risk_flag"):
        risk += 32.0
        reasons.append("高开过度一致易兑现")
    if seal_state == "gone":
        risk += 35.0
        reasons.append("9:25封单撤单消失")
    if emotion_stage == "unknown":
        reasons.append("前一交易日情绪待核")
    if emotion_stage == "ebb":
        risk += 28.0
        reasons.append("退潮期接力胜率偏低")
    if anom_risk == "DANGER":
        risk = max(risk, 90.0)
        reasons.append("逼近10日异动红线")
    if "拉萨" in lhb_prof or "套壳" in lhb_prof:
        risk = max(risk, 86.0)
        reasons.append("席位接盘风险" if _FORBIDDEN_TECH_TEXT_RE.search(lhb_prof) else lhb_prof)
    if candidate.get("tail_hard_block"):
        risk = max(risk + 35.0, 82.0)
        reasons.append(candidate.get("tail_warning") or "尾段砸盘警示")
    elif candidate.get("tail_pattern") == "MILD_FADE" and not anti_nuke_only(candidate):
        risk += 12.0
        reasons.append("竞价尾段回落")
    elif candidate.get("tail_pattern") == "TAIL_SURGE":
        pro = min(94.0, pro + 4.0)

    veto = (not gate_passed) or anom_risk == "DANGER" or bool(candidate.get("is_locked_yizi"))
    pro = round(pro, 1)
    risk = round(clamp(risk, 5.0, 98.0), 1)
    thesis = f"量化打分{h_score:.0f}，所属方向强度{int(sec_sc)}，竞价{auc_pct:+.2f}%。"
    risk_txt = "；".join(reasons) if reasons else "留意开盘承接与所属方向持续性"
    return pro, risk, veto, thesis, risk_txt


def _lookup_band_adjust(ai_raw: float, calibration_map: dict[str, float]) -> float:
    if ai_raw < 40:
        key = "0_40"
    elif ai_raw < 50:
        key = "40_50"
    elif ai_raw < 60:
        key = "50_60"
    elif ai_raw < 70:
        key = "60_70"
    elif ai_raw < 80:
        key = "70_80"
    else:
        key = "80_100"
    return safe_float(calibration_map.get(key), 0.0)


def observation_only(cand: dict[str, Any]) -> bool:
    from app.engines.strategy_arena.models import STRATEGY_BY_ID

    tags = cand.get("matched_strategies") or cand.get("strategy_tags") or [cand.get("strategy_id")]
    ids = (tag.get("strategy_id") if isinstance(tag, dict) else tag for tag in tags)
    return all(STRATEGY_BY_ID.get(sid, {}).get("is_observation_demoted") for sid in ids)


async def score_candidates_dual_async(
    db: DuckDBClient,
    candidates: list[dict[str, Any]],
    *,
    trade_date: str,
    market_ctx: dict[str, Any],
    calibration_map: dict[str, float] | None = None,
    samples: int = 3,
    is_live_today: bool = True,
    settings: Settings | None = None,
    llm_caller: LlmJsonCaller | None = None,
) -> list[dict[str, Any]]:
    """Run dual-channel (`pro` + `risk`) 3-sample median scoring with chunking & offline fallback."""
    if not candidates:
        return []
    t0 = time.perf_counter()
    cfg = settings or get_settings()
    pro_url = pro_model = risk_url = risk_model = ""
    pro_key = risk_key = None
    if is_live_today:
        pro_url, pro_model, pro_key = resolve_llm_for_tier("pro", settings=cfg, db=db)
        risk_url, risk_model, risk_key = resolve_llm_for_tier("risk", settings=cfg, db=db)
    budget_degraded = False
    if is_live_today and llm_caller is None:
        budget_degraded, _ = should_degrade_llm_for_budget(
            db, plan_code="vip", is_background=True, settings=cfg
        )
    has_llm = is_live_today and (not budget_degraded) and bool(pro_key or risk_key or llm_caller is not None)
    usage_acc: list[tuple[int, int]] = []

    async def _invoke_llm(u: str, k: str, m: str, sp: str, up: str, temp: float) -> dict[str, Any] | None:
        if llm_caller is not None:
            return await llm_caller(u, k, m, sp, up, temp)
        return await _default_openai_json_caller(u, k, m, sp, up, temp, usage_acc=usage_acc)

    cal_map = calibration_map or {}
    emo_stage = str(market_ctx.get("emotion_stage") or "ferment")
    sample_n = max(1, min(5, int(samples)))
    sem = asyncio.Semaphore(12)

    async def _score_one(cand: dict[str, Any]) -> dict[str, Any]:
        brief = cand.get("brief") or {}
        cases = cand.get("similar_cases") or []
        stat_pro, stat_risk, stat_veto, stat_thesis, stat_risk_txt = _quant_stat_fallback(
            cand,
            brief,
            emotion_stage=emo_stage,
        )

        # Skip LLM on locked one-word bellwethers or when offline
        if not has_llm or cand.get("is_locked_yizi"):
            pro_samples = [stat_pro]
            k3_samples = [stat_risk]
            veto_hits = [stat_veto]
            engine_mode = "量化规则视图"
            thesis = stat_thesis
            risk_reason = stat_risk_txt
            routing = {"mode": "quant_rule_view"}
        else:
            prompt_payload = {
                "stock_brief": brief,
                "strategy_tags": cand.get("strategy_tags") or [cand.get("strategy_id")],
                "market_context": {
                    k: v for k, v in market_ctx.items() if (is_live_today or k != "premarket_news")
                },
                "similar_cases": cases,
            }
            user_prompt = json.dumps(prompt_payload, ensure_ascii=False)

            async def _run_pro() -> dict[str, Any] | None:
                if not (pro_key or llm_caller):
                    return None
                async with sem:
                    return await _invoke_llm(
                        pro_url, pro_key or "", pro_model, _PRO_SYSTEM_PROMPT, user_prompt, 0.15
                    )

            async def _run_risk() -> dict[str, Any] | None:
                if not (risk_key or llm_caller):
                    return None
                async with sem:
                    return await _invoke_llm(
                        risk_url, risk_key or "", risk_model, _RISK_SYSTEM_PROMPT, user_prompt, 0.20
                    )

            pro_res_list, risk_res_list = await asyncio.gather(
                asyncio.gather(*[_run_pro() for _ in range(sample_n)]),
                asyncio.gather(*[_run_risk() for _ in range(sample_n)]),
            )
            pro_samples = [
                round(clamp(safe_float(r.get("pro_score"), stat_pro), 0.0, 100.0), 1)
                for r in pro_res_list
                if isinstance(r, dict) and r.get("pro_score") is not None
            ]
            k3_samples = [
                round(clamp(safe_float(r.get("k3_risk"), stat_risk), 0.0, 100.0), 1)
                for r in risk_res_list
                if isinstance(r, dict) and r.get("k3_risk") is not None
            ]
            veto_hits = [bool(r.get("veto")) for r in risk_res_list if isinstance(r, dict)]
            theses = [
                str(r.get("thesis") or "").strip()
                for r in pro_res_list
                if isinstance(r, dict) and r.get("thesis")
            ]
            risk_txts = [
                str(r.get("risk_reason") or "").strip()
                for r in risk_res_list
                if isinstance(r, dict) and r.get("risk_reason")
            ]

            if pro_samples and k3_samples:
                engine_mode = "大模型双通道"
            elif pro_samples or k3_samples:
                engine_mode = "大模型单通道降级"
                if not pro_samples:
                    pro_samples = [round(100.0 - statistics.median(k3_samples), 1)]
                if not k3_samples:
                    k3_samples = [round(100.0 - statistics.median(pro_samples), 1)]
            else:
                engine_mode = "量化规则视图"
                pro_samples = [stat_pro]
                k3_samples = [stat_risk]
                veto_hits = [stat_veto]

            thesis = next((t for t in theses if not _FORBIDDEN_TECH_TEXT_RE.search(t)), stat_thesis)
            risk_reason = next((t for t in risk_txts if not _FORBIDDEN_TECH_TEXT_RE.search(t)), stat_risk_txt)
            routing = {
                "mode": engine_mode,
                "pro_model": pro_model,
                "risk_model": risk_model,
                "samples": sample_n,
            }

        pro_med = round(float(statistics.median(pro_samples)), 1)
        k3_med = round(float(statistics.median(k3_samples)), 1)
        dual_veto = any(veto_hits) or stat_veto or (not bool(cand.get("gate_passed", True)))

        ai_raw = round(0.5 * pro_med + 0.5 * (100.0 - k3_med), 1)
        if dual_veto:
            ai_raw = min(ai_raw, 15.0)
        band_adjust = round(_lookup_band_adjust(ai_raw, cal_map), 1)
        ai_prob = round(clamp(ai_raw + band_adjust, 0.0, 15.0 if dual_veto else 100.0), 1)

        core_thresh = 68.0 if emo_stage == "ebb" else 55.0
        if cand.get("is_locked_yizi"):
            verdict_tier = "LOCKED_LIMIT"
        elif cand.get("tail_hard_block"):
            warning = cand.get("tail_warning") or "尾段砸盘警示"
            reasons = list(dict.fromkeys([*(cand.get("veto_reasons") or []), warning]))
            cand = {**cand, "hunter_grade": "B", "veto_reasons": reasons}
            verdict_tier = "HIGH_RISK" if dual_veto or k3_med >= 75.0 else "WATCH"
        elif (pro_med < 15.0 and k3_med >= 75.0) or dual_veto:
            verdict_tier = "HIGH_RISK"
        elif ai_prob >= core_thresh and emo_stage != "unknown" and not observation_only(cand):
            verdict_tier = "CORE_MEAT"
        else:
            verdict_tier = "WATCH"

        return {
            **cand,
            "pro_score": pro_med,
            "k3_risk": k3_med,
            "dual_veto": dual_veto,
            "dual_ai_raw": ai_raw,
            "band_adjust": band_adjust,
            "dual_ai_prob": ai_prob,
            "verdict_tier": verdict_tier,
            "engine_mode": engine_mode,
            "pro_thesis": thesis[:120],
            "risk_reason": risk_reason[:120],
            "trace_payload": {
                "trade_date": trade_date,
                "symbol": cand["symbol"],
                "briefs_json": brief,
                "market_ctx_json": market_ctx,
                "fewshot_ids_json": [c.get("outcome_id") for c in cases if c.get("outcome_id")],
                "pro_samples_json": pro_samples,
                "k3_samples_json": k3_samples,
                "pro_median": pro_med,
                "k3_median": k3_med,
                "band_adjust": band_adjust,
                "ai_raw": ai_raw,
                "ai_prob": ai_prob,
                "model_routing_json": routing,
            },
        }

    # Chunk in batches of 4 to avoid burst overload
    results: list[dict[str, Any]] = []
    for idx in range(0, len(candidates), 4):
        chunk = candidates[idx : idx + 4]
        chunk_res = await asyncio.gather(*[_score_one(c) for c in chunk])
        results.extend(chunk_res)
    if usage_acc:
        record_background_llm_usage(
            db,
            agent_role="auction_dual_scorer",
            engine_mode="大模型双通道",
            model_name=pro_model or risk_model,
            prompt_tokens=sum(p for p, _ in usage_acc),
            completion_tokens=sum(c for _, c in usage_acc),
            status_str="OK",
            latency_ms=int((time.perf_counter() - t0) * 1000),
            settings=cfg,
        )
    return results
