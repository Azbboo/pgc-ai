"""Layer-2 Dual-Channel AI Scorer (`pro` Long + `risk` Cold-Blooded Risk) for 09:25 Call Auction."""

from __future__ import annotations

import asyncio
import json
import re
import statistics
import time
from typing import Any

from app.config import Settings, get_settings
from app.domains.copilot.metering import (
    record_background_llm_usage,
    should_degrade_llm_for_budget,
)
from app.domains.copilot.metering_policy import aggregate_usage_legs
from app.services.llm_config_service import resolve_llm_for_tier
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import clamp, safe_float

from .case_selector import retrieve_similar_cases as retrieve_similar_cases
from .llm_transport import AuctionLlmCircuitBreaker, LlmJsonCaller, valid_sample
from .tail_guard import TAIL_TRAJECTORY_FIELDS, anti_nuke_only
from .v6_scorer import qualify_v6_verdict

_FORBIDDEN_TECH_TEXT_RE = re.compile(
    r"(?:DuckDB|Redis|MeoZ|JSON|API|WebSocket|HTTP|403|fallback|proaiapi|VWAP|VBP|SOP|SEVERE_DUMP|MILD_FADE|TAIL_SURGE|TAIL_AMBUSH|DATA_MISSING|STEADY|"
    r"r09_anti_nuke|r08_weak_to_strong|r03_leader_relay|auction_hunter)",
    re.IGNORECASE,
)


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
    if candidate.get("scorer_version") == "v6" and candidate.get("open_bid_pct") is None:
        brief["auction_metrics"].pop("open_bid_pct")
    if candidate.get("tail_pattern") and candidate.get("tail_pattern") != "TAIL_AMBUSH":
        brief["tail_trajectory"] = {k: candidate.get(k) for k in TAIL_TRAJECTORY_FIELDS}
    return brief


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
    if seal_state == "gone" and (candidate.get("scorer_version") != "v6" or candidate.get("_frames")):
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
    return all(spec.get("is_observation_demoted") or spec.get("is_retired")
               for spec in (STRATEGY_BY_ID.get(sid, {}) for sid in ids))


_INTERNAL = re.compile(
    r"(?:a2_|auc6_)[a-z0-9_.-]*|auction_hunter|v6_steady|r08_weak_to_strong|r03_leader_relay|"
    r"r09_anti_nuke|竞价猎手(?:抢筹)?|hunter_score", re.IGNORECASE,
)


def _v6_request(brief, tags, context, cases):
    from app.domains.auction.auction_projection import main_labels

    def select(source, fields):
        return {k: source[k] for k in fields.split() if k in source}

    stock = select(brief, "symbol name trade_date role_label prev_boards ret_10d circ_mv_yi peer_rank stage_label")
    groups = {
        "recognition_20d": "zt_count_20d max_board_20d",
        "theme_resonance": "sector_name sector_score prev_sector_zt",
        "prev_zt_quality_and_pos": "prev_boards prev_is_broken prev_first_time prev_open_times ret_5d ret_20d",
        "lhb_authenticity": "seat_profile net_yi",
        "anomaly_safety_distance": "risk_level dev_10d_pct room_to_trigger_pct",
        "auction_metrics": "open_bid_pct auc_pct_chg auc_vol_ratio auc_to_pre_vol_pct seal_state hunter_score",
        "tail_trajectory": " ".join(TAIL_TRAJECTORY_FIELDS),
    }
    for key, fields in groups.items():
        if isinstance(brief.get(key), dict):
            stock[key] = select(brief[key], fields)
    metrics = stock.get("auction_metrics", {})
    if "hunter_score" in metrics:
        metrics["auction_score"] = metrics.pop("hunter_score")
    history = [
        dict(select(case, "trade_date symbol record_type is_t0_zt is_big_meat t1_open_from_auc_pct "
                          "t1_high_from_auc_pct t1_close_from_auc_pct"), entry_strategy="竞价稳健主池")
        for case in cases
    ]
    payload = dict(stock_brief=stock, strategy_tags=main_labels(tags), similar_cases=history,
                   market_context=select(context, "trade_date emotion_stage emotion_score index_regime zt_cnt dt_cnt seal_rate"))
    return _INTERNAL.sub("竞价精选", json.dumps(payload, ensure_ascii=False))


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
    pro = risk = ("", "", None)
    if is_live_today:
        pro = resolve_llm_for_tier("pro", settings=cfg, db=db)
        risk = resolve_llm_for_tier("risk", settings=cfg, db=db)
    _, pro_model, pro_key = pro
    _, risk_model, risk_key = risk
    budget_degraded = False
    if is_live_today and llm_caller is None:
        budget_degraded, _ = should_degrade_llm_for_budget(
            db, plan_code="vip", is_background=True, settings=cfg
        )
    has_llm = is_live_today and (not budget_degraded) and bool(pro_key or risk_key or llm_caller is not None)
    fallback = resolve_llm_for_tier("fallback", settings=cfg, db=db) if has_llm else ("", "", None)
    transport = AuctionLlmCircuitBreaker(fallback, llm_caller)
    cal_map = calibration_map or {}
    emo_stage = str(market_ctx.get("emotion_stage") or "ferment")
    sample_n = max(1, min(5, int(samples)))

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
            user_prompt = (
                _v6_request(brief, prompt_payload["strategy_tags"], market_ctx, cases)
                if cand.get("scorer_version") == "v6" else json.dumps(prompt_payload, ensure_ascii=False)
            )

            routing = {"pro_model": pro_model, "risk_model": risk_model, "samples": sample_n}

            async def _run_pro():
                return await transport.request(
                    pro, _PRO_SYSTEM_PROMPT, user_prompt, 0.15, routing, "pro"
                )

            async def _run_risk():
                return await transport.request(
                    risk, _RISK_SYSTEM_PROMPT, user_prompt, 0.20, routing, "risk"
                )

            pro_res_list, risk_res_list = await asyncio.gather(
                asyncio.gather(*[_run_pro() for _ in range(sample_n)]),
                asyncio.gather(*[_run_risk() for _ in range(sample_n)]),
            )
            pro_res_list = [r for r in pro_res_list if valid_sample(r, "pro")]
            risk_res_list = [r for r in risk_res_list if valid_sample(r, "risk")]
            pro_samples = [
                round(clamp(safe_float(r.get("pro_score"), stat_pro), 0.0, 100.0), 1)
                for r in pro_res_list
            ]
            k3_samples = [
                round(clamp(safe_float(r.get("k3_risk"), stat_risk), 0.0, 100.0), 1)
                for r in risk_res_list
            ]
            veto_hits = [r.get("veto") is True or r.get("veto") == "true" for r in risk_res_list]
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
                # Leave missing model samples empty in the trace. Only the quant baseline
                # can supply the corresponding input to the composite score.
                routing["quant_channel"] = "risk" if pro_samples else "pro"
            else:
                engine_mode = "量化规则视图"
                pro_samples = [stat_pro]
                k3_samples = [stat_risk]
                veto_hits = [stat_veto]

            thesis = next((t for t in theses if not _FORBIDDEN_TECH_TEXT_RE.search(t)), stat_thesis)
            risk_reason = next((t for t in risk_txts if not _FORBIDDEN_TECH_TEXT_RE.search(t)), stat_risk_txt)
            if cand.get("scorer_version") == "v6":
                if _INTERNAL.search(thesis):
                    thesis = stat_thesis
                if _INTERNAL.search(risk_reason):
                    risk_reason = stat_risk_txt
            routing["mode"] = engine_mode

        pro_med = round(float(statistics.median(pro_samples or [stat_pro])), 1)
        k3_med = round(float(statistics.median(k3_samples or [stat_risk])), 1)
        dual_veto = any(veto_hits) or stat_veto or (not bool(cand.get("gate_passed", True)))

        v6 = cand.get("scorer_version") == "v6"
        if v6:
            dual_veto |= cand.get("gate_passed") is not True or (pro_med < 15 and k3_med >= 75)
            if engine_mode == "大模型单通道降级":
                # One live channel can veto, never lift the statistical probability.
                pro_med, k3_med = stat_pro, stat_risk
        ai_raw = round(0.5 * pro_med + 0.5 * (100.0 - k3_med), 1)
        if dual_veto:
            ai_raw = min(ai_raw, 15.0)
        band_adjust = round(_lookup_band_adjust(ai_raw, cal_map), 1)
        ai_prob = round(clamp(ai_raw + band_adjust, 0.0, 15.0 if dual_veto else 100.0), 1)

        core_thresh = 68.0 if emo_stage == "ebb" else 55.0
        if v6:
            verdict_tier = qualify_v6_verdict(dict(cand, pro_score=pro_med, k3_risk=k3_med,
                                                    dual_veto=dual_veto, dual_ai_prob=ai_prob))
        elif cand.get("is_locked_yizi"):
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

    try:
        results = await asyncio.gather(*(_score_one(c) for c in candidates))
    finally:
        await transport.aclose()
    if is_live_today:
        transport.diagnostics(results, pro, risk)
    for name, (prompt, completion) in aggregate_usage_legs(transport.usage).items():
        record_background_llm_usage(
            db,
            agent_role="auction_dual_scorer",
            engine_mode="大模型双通道",
            model_name=name,
            prompt_tokens=prompt,
            completion_tokens=completion,
            status_str="OK",
            latency_ms=int((time.perf_counter() - t0) * 1000),
            settings=cfg,
        )
    return results
