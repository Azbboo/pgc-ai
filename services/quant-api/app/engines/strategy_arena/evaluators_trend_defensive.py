"""Defensive & Large-Cap Trend-Rotation Evaluators (`trend_core_dip_v2` & `consumer_dividend_rotation`)."""

from __future__ import annotations

from typing import Any

from app.engines.strategy_arena.as_of import on_date
from app.engines.strategy_arena.evaluators_trend import (
    _DEFENSIVE_SUPER_SECTORS,
    _POSITIVE_FORECASTS,
    _etf_inflow_for_super,
    _legacy_trend_levels,
    _make_trend_levels,
    _market_median_pct,
    _quality_bonus,
    _resolve_symbol_sector_info,
    is_trend_fundamental_mine,
)
from app.engines.strategy_arena.models import EvalContext, _compute_symbol_rolling_stats
from app.utils.math_safe import clamp, safe_float, safe_pct_change

from .board_scale import scale_params_for_symbol
from .chan_structure import build_strict_strokes, detect_fractals, merge_klines
from .exit_simulator import DEFENSIVE_ROTATION_PROFILE, TREND_CORE_PROFILE
from .selection import daily_evidence, effective_params, legacy_rules, quality_note


def eval_trend_core_dip_v2(ctx: EvalContext) -> list[dict[str, Any]]:
    """Strategy 14: 趋势中军·均线低吸 2.0 — large-cap QFQ bull trend shrinking pullback to MA10/MA20."""
    bundle = on_date(ctx.bundle, ctx.trade_date)
    params = effective_params(ctx, "trend_core_dip_v2")
    legacy = legacy_rules("trend_core_dip_v2", params)
    td = ctx.trade_date
    date_idx = ctx.date_idx
    min_amt = safe_float(params["min_amount_yi"])
    max_vm = safe_float(params["max_vol_mult"])

    val_today = bundle.valuation_by_date.get(td) or {}
    picks: list[dict[str, Any]] = []

    for bar in ctx.day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"]).upper()
        limits = params if legacy else scale_params_for_symbol(params, sym)
        if is_trend_fundamental_mine(bundle, sym):
            continue
        amt = safe_float(bar.get("amount_yi"))
        c = safe_float(bar.get("close"))
        pct = safe_float(bar.get("pct_chg"))
        if c <= 0 or not limits.get("min_pct", -6.5) < pct < limits.get("max_pct", 7.5):
            continue

        val = val_today.get(sym) or {}
        circ_mv = safe_float(val.get("circ_mv_yi"), 0.0)
        if legacy and circ_mv > 0:
            if circ_mv < params["min_circ_mv_yi"] and amt < min_amt * 1.4:
                continue
        elif amt < min_amt:
            continue
        ind = bundle.industry_map.get(sym, "A股")
        _super_code, sec_row = _resolve_symbol_sector_info(bundle, sym, td, ind)
        if str(sec_row.get("lifecycle_stage") or "").upper() == "CROWDED":
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        if st.get("bar_depth", 0) < 8:
            continue
        ma10 = safe_float(st["ma10"], c)
        ma20 = safe_float(st["ma20"], ma10)
        ma60 = safe_float(st["ma60"], ma20)
        if not (ma10 >= ma20 * params.get("min_ma10_ma20_ratio", 0.992) and ma20 >= ma60 * params.get("min_ma20_ma60_ratio", 0.982)):
            continue

        ma20_dev = round(safe_pct_change(c, ma20, 0.0), 2)
        ma10_dev = round(safe_pct_change(c, ma10, 0.0), 2)
        if not (limits.get("min_ma20_dev_pct", -2.5) <= ma20_dev <= limits["max_ma20_dev_pct"]):
            continue
        if ma10_dev > limits.get("max_ma10_dev_pct", 3.5):
            continue

        vm = safe_float(st["vol_mult_5d"], 1.0)
        if vm > max_vm:
            continue

        ret_20d = safe_float(st.get("ret_20d_pct"), safe_float(st.get("trend_5d_pct"), 0.0))
        if not params.get("min_ret_20d", 1.5) <= ret_20d <= limits.get("max_ret_20d", 42.0):
            continue

        evidence = daily_evidence(ctx, sym, bar, params, legacy=legacy)
        if evidence is None:
            continue
        mf_net = evidence["main_net_yi"] or 0.0
        fr = bundle.fundamental_risk_by_sym.get(sym) or {}
        roe = safe_float(fr.get("roe_pct"), 0.0)

        score = 62.0
        if params.get("require_healthy_pullback"):
            if not 0 < vm < 1 or c <= safe_float(bar.get("open")) or (evidence["main_net_yi"] is not None and mf_net <= 0):
                continue
            low = safe_float(bar.get("low"))
            if not any(0 < low <= ma * 1.012 and c >= ma for ma in (ma10, ma20)):
                continue
            merged = merge_klines([b for _, b in st["hist"]])
            strokes = build_strict_strokes(merged, detect_fractals(merged))
            bottom = next((s["low"] for s in reversed(strokes) if s["direction"] == "down"), None)
            if bottom and bottom <= low <= bottom * 1.035:
                evidence["stroke_support"] = bottom
                score += 5.0
        if -1.5 <= ma10_dev <= 1.5 or -1.5 <= ma20_dev <= 2.0:
            score += 12.0
        if vm <= 0.95:
            score += 8.0
        elif vm <= 1.15:
            score += 4.0
        if mf_net > 0:
            score += 5.0
        if roe >= 8.0:
            score += 4.0
        if str(sec_row.get("lifecycle_stage") or "").upper() in ("EMERGING", "FERMENTING"):
            score += 5.0
        score += _quality_bonus(evidence, params, close_bonus=6.0)
        score = round(clamp(score, 45.0, 96.0), 1)
        grade = "S" if score >= 82 else ("A" if score >= 70 else "B")
        sweet = (-1.5 <= ma20_dev <= 2.5) and (vm <= 1.05) and (ret_20d >= 4.0)

        picks.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": name,
                "industry": ind,
                "price": round(c, 2),
                "pct_chg": round(pct, 2),
                "amount_yi": round(amt, 2),
                "score": score,
                "grade": grade,
                "emotion_stage": ctx.stage_key,
                "emotion_temp": ctx.temp,
                "sector_zt_count": ctx.ind_zt_map.get(ind, 0),
                "strategy_track": "TREND_ROTATION",
                "signal_tag": f"趋势回踩 · 距{min(st['bar_depth'], 20)}日线 {ma20_dev:+.1f}%",
                "reason_brief": (f"近 {min(st['bar_depth'] - 1, 20)} 日涨跌 {ret_20d:+.1f}%，量比 {vm:.2f} 倍，"
                                 f"距 {min(st['bar_depth'], 20)} 日均价 {ma20:.2f} 元 {ma20_dev:+.1f}%。") + quality_note(evidence),
                "insufficient_history": st["bar_depth"] < 21,
                "quadrant": {"x": ma20_dev, "y": ret_20d, "size": round(amt, 2), "sweet": sweet},
                "factors": {
                    **evidence,
                    "ma10_dev_pct": ma10_dev,
                    "ma20_dev_pct": ma20_dev,
                    "ret_20d_pct": ret_20d,
                    "vol_mult": vm,
                    "circ_mv_yi": round(circ_mv, 1),
                    "roe_pct": round(roe, 1),
                },
                "levels": _legacy_trend_levels(c, ma10, ma20) if legacy else _make_trend_levels(c, ma10, ma20, TREND_CORE_PROFILE, ma5=st["ma5"]),
            }
        )
    return picks


def eval_consumer_dividend_rotation(ctx: EvalContext) -> list[dict[str, Any]]:
    """Strategy 15: 消费红利·景气防御轮动 — consumer/dividend counter-trend RS + value/yield/forecast anchor."""
    bundle = on_date(ctx.bundle, ctx.trade_date)
    params = effective_params(ctx, "consumer_dividend_rotation")
    legacy = legacy_rules("consumer_dividend_rotation", params)
    td = ctx.trade_date
    date_idx = ctx.date_idx
    min_amt = safe_float(params["min_amount_yi"])
    min_rs_1d = safe_float(params["min_rs_1d"])
    min_dv_ratio = safe_float(params["min_dv_ratio"])
    max_pe_ttm = safe_float(params["max_pe_ttm"])

    med_pct = _market_median_pct(ctx.day_bars)
    sectors = {"SUPER_CONSUMER", "SUPER_DIVIDEND", "SUPER_PHARMA", "SUPER_CYCLICAL"} if legacy else _DEFENSIVE_SUPER_SECTORS
    if "max_market_med_pct" in params and med_pct > params["max_market_med_pct"]:
        return []
    val_today = bundle.valuation_by_date.get(td) or {}
    picks: list[dict[str, Any]] = []

    for bar in ctx.day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"]).upper()
        limits = params if legacy else scale_params_for_symbol(params, sym)
        if is_trend_fundamental_mine(bundle, sym):
            continue
        amt = safe_float(bar.get("amount_yi"))
        c = safe_float(bar.get("close"))
        pct = safe_float(bar.get("pct_chg"))
        if amt < min_amt or c <= 0 or not limits.get("min_pct", -1.5) <= pct <= limits.get("max_pct", pct):
            continue

        ind = bundle.industry_map.get(sym, "A股")
        super_code, sec_row = _resolve_symbol_sector_info(bundle, sym, td, ind)
        if super_code not in sectors:
            continue
        sec_stage = str(sec_row.get("lifecycle_stage") or "NEUTRAL").upper()
        if sec_stage == "CROWDED":
            continue

        rs_1d = round(pct - med_pct, 2)
        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        if st.get("bar_depth", 0) < 4:
            continue
        ma10 = safe_float(st["ma10"], c)
        ma20 = safe_float(st["ma20"], ma10)
        tr5 = safe_float(st["trend_5d_pct"], 0.0)
        vm = safe_float(st["vol_mult_5d"], 1.0)
        if legacy:
            if c < ma10 * 0.982 or (rs_1d < min_rs_1d and tr5 < 3.0):
                continue
        elif c < ma20 or ma20 < st["ma60"] * params.get("min_ma20_ma60_ratio", 0.0):
            continue
        elif rs_1d < min_rs_1d or vm > params.get("max_vol_mult", vm):
            continue

        val = val_today.get(sym) or {}
        dv = safe_float(val.get("dv_ratio"), 0.0)
        pe = safe_float(val.get("pe_ttm"), 0.0)
        fr = bundle.fundamental_risk_by_sym.get(sym) or {}
        roe = safe_float(fr.get("roe_pct"), 0.0)
        ft = str(fr.get("forecast_type") or "").strip()
        if legacy and not (dv >= min_dv_ratio or 0 < pe <= max_pe_ttm or roe >= 8.0
                           or ft in _POSITIVE_FORECASTS or sec_stage in ("EMERGING", "FERMENTING")):
            continue

        evidence = daily_evidence(ctx, sym, bar, params, legacy=legacy)
        if evidence is None:
            continue
        mf_net = evidence["main_net_yi"] or 0.0
        etf_5d = safe_float(sec_row.get("etf_net_5d_yi"), _etf_inflow_for_super(bundle, date_idx, super_code))
        sec_name = str(sec_row.get("sector_name") or ("大消费" if super_code == "SUPER_CONSUMER" else "红利防御"))

        score = 60.0
        if sec_stage in ("EMERGING", "FERMENTING"):
            score += 10.0
        if med_pct < 0 and pct > 0:
            score += 8.0
        score += min(10.0, max(0.0, rs_1d * 1.6))
        if dv >= min_dv_ratio or (legacy and dv >= 3.0):
            score += 6.0 if dv >= 3.0 else 3.5
        if not legacy and 0 < pe <= max_pe_ttm:
            score += 3.0
        if not legacy and roe >= 8:
            score += 3.0
        if ft in _POSITIVE_FORECASTS or (legacy and roe >= 10.0):
            score += 4.0
        if mf_net > 0.1 or etf_5d > 0.3:
            score += 5.0
        score = round(clamp(score, 45.0, 97.0), 1)
        grade = "S" if score >= 82 else ("A" if score >= 70 else "B")
        sweet = (rs_1d >= 1.5) and (vm >= 1.1) and (sec_stage in ("EMERGING", "FERMENTING") or dv >= 2.5)
        anchor_note = f"股息率 {dv:.1f}%" if dv >= min_dv_ratio else (f"市盈率 {pe:.1f}倍" if 0 < pe <= max_pe_ttm else f"{sec_name}共振")

        picks.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": name,
                "industry": ind,
                "price": round(c, 2),
                "pct_chg": round(pct, 2),
                "amount_yi": round(amt, 2),
                "score": score,
                "grade": grade,
                "emotion_stage": ctx.stage_key,
                "emotion_temp": ctx.temp,
                "sector_zt_count": ctx.ind_zt_map.get(ind, 0),
                "strategy_track": "TREND_ROTATION",
                "signal_tag": f"{sec_name}轮动 · 逆势超额{rs_1d:+.1f}%",
                "reason_brief": f"隶属「{sec_name}」（{anchor_note}），当日相对全市场超额 {rs_1d:+.1f}%、近5日 {tr5:+.1f}%，站稳{10 if legacy else 20}日线承接良好，契合高低切换防御轮动。" + quality_note(evidence),
                "quadrant": {"x": rs_1d, "y": tr5, "size": round(amt, 2), "sweet": sweet},
                "factors": {
                    **evidence,
                    "super_sector": super_code,
                    "sector_name": sec_name,
                    **({} if legacy else {"market_median_pct": med_pct}),
                    "rs_1d_pct": rs_1d,
                    "trend_5d_pct": tr5,
                    "dv_ratio": round(dv, 2),
                    "pe_ttm": round(pe, 1),
                    "vol_mult": vm,
                    "etf_net_5d_yi": round(etf_5d, 2),
                },
                "levels": _legacy_trend_levels(c, ma10, ma20) if legacy else _make_trend_levels(c, ma10, ma20, DEFENSIVE_ROTATION_PROFILE, ma5=st["ma5"]),
            }
        )
    return picks
