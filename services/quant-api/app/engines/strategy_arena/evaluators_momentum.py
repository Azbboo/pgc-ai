"""Mainline dip, weak-to-strong & hotmoney resonance strategy evaluators."""

from __future__ import annotations

import math
from typing import Any

from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.strategy_arena.models import (
    EvalContext,
    _compute_symbol_rolling_stats,
    _make_trade_levels,
)
from app.utils.math_safe import clamp, safe_float, safe_pct_change

from .board_scale import daily_limits
from .evaluators_rebound_flow import eval_broken_board_rebound as eval_broken_board_rebound
from .evaluators_rebound_flow import eval_hotmoney_resonance as eval_hotmoney_resonance
from .evaluators_trend import _make_trend_levels, _resolve_symbol_sector_info, is_trend_fundamental_mine
from .exit_simulator import TREND_CORE_PROFILE
from .selection import daily_evidence, effective_params, legacy_rules, quality_note, theme_assists
from .stock_dna import is_bar_broken_board, limit_up_threshold


def eval_mainline_leader_dip(ctx: EvalContext) -> list[dict[str, Any]]:
    bundle = ctx.bundle
    params = effective_params(ctx, "mainline_leader_dip")
    legacy = legacy_rules("mainline_leader_dip", params)
    limits_for = daily_limits(params)
    date_idx = ctx.date_idx
    day_bars = ctx.day_bars
    stage_key = ctx.stage_key
    temp = ctx.temp
    ind_zt_map = ctx.ind_zt_map
    picks: list[dict[str, Any]] = []
    min_amt = safe_float(params["min_amount_yi"])
    min_tr5 = safe_float(params["min_trend_5d_pct"])
    max_vm = safe_float(params["max_vol_mult"])

    strict = params.get("require_leadership")
    themes = theme_assists(ctx) if strict else {}
    has_sector_meta = bool(ind_zt_map or themes or bundle.symbol_sectors_by_date.get(ctx.trade_date))
    for bar in day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"])
        limits = params if legacy else limits_for(sym)
        amt = safe_float(bar["amount_yi"])
        c = safe_float(bar["close"])
        pct = safe_float(bar["pct_chg"])
        if amt < min_amt or c <= 0 or not limits.get("min_pct", float("-inf")) < pct < limits.get("max_pct", 9.4):
            continue
        if not legacy and is_trend_fundamental_mine(bundle, sym):
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        if st.get("bar_depth", 0) < 5:
            continue
        ma5 = safe_float(st["ma5"], c)
        ma10 = safe_float(st["ma10"], c)
        ma20 = safe_float(st["ma20"], c)
        if not (ma5 >= ma10 * params.get("min_ma5_ma10_ratio", 0.992) and ma10 >= ma20 * params.get("min_ma10_ma20_ratio", 0.985)):
            continue

        tr5 = safe_float(st["trend_5d_pct"], 0.0)
        if not (min_tr5 <= tr5 <= limits["max_trend_5d_pct"]):
            continue

        ma5_dev = round(safe_pct_change(c, ma5, 0.0), 2)
        ma10_dev = safe_pct_change(c, ma10)
        min_dev, max_dev = limits["min_ma5_dev_pct"], limits["max_ma5_dev_pct"]
        if not (min_dev <= ma5_dev <= max_dev or (strict and min_dev <= ma10_dev <= max_dev)):
            continue

        vm = safe_float(st["vol_mult_5d"], 1.0)
        if vm > max_vm:
            continue

        ind = bundle.industry_map.get(sym, "A股")
        sec_zt = ind_zt_map.get(ind, 0)
        support = 5
        if strict:
            _, sector = _resolve_symbol_sector_info(bundle, sym, ctx.trade_date, ind)
            stage = sector.get("lifecycle_stage")
            if stage == "CROWDED" or c <= safe_float(bar.get("open")) or not 0 < vm < 1:
                continue
            low = safe_float(bar.get("low"))
            if 0 < low <= ma5 * 1.01 and c >= ma5:
                support = 5
            elif 0 < low <= ma10 * 1.01 and c >= ma10:
                support = 10
            else:
                continue
            if any(x["high"] == x["low"] and safe_float(x.get("pct_chg")) >= limit_up_threshold(sym)
                   for x in st["prev_bars"][-3:]):
                continue
            members = bundle.symbol_themes_by_date.get(ctx.trade_date, {}).get(sym, [])
            strongest = max((themes.get(code, 0) for code, _ in members), default=0)
            if (has_sector_meta and stage not in {"EMERGING", "FERMENTING"}
                    and sec_zt < params["min_sector_zt"] and strongest < 4):
                continue
        evidence = daily_evidence(ctx, sym, bar, params, legacy=legacy)
        if evidence is None:
            continue
        if strict:
            evidence["support_days"] = support
            evidence["theme_leaders"] = strongest
            evidence["sector_meta_available"] = has_sector_meta
        score = 58.0
        if -1.5 <= ma5_dev <= 1.8:
            score += 16.0
        else:
            score += 8.0
        if vm <= params.get("shrink_vol_mult", 1.05):
            score += 10.0 if legacy else 7.0
        if not legacy and evidence["depth"] >= 5:
            score += max(0, evidence["dna_score"] - 50) * 0.15
        if "strong_close_pos" in params and evidence["close_pos"] >= params["strong_close_pos"]:
            score += 4.0
        if not legacy and (evidence["mf_ratio"] or 0) > 0:
            score += 4.0
        if ma5 > ma10 > ma20:
            score += 8.0
        score += min(10.0, math.log1p(amt) * 2.4)
        score += min(6.0, sec_zt * 2.0)
        score = round(clamp(score, 40.0, 97.0), 1)
        grade = "S" if score >= 82 else ("A" if score >= 70 else "B")
        sweet = (-2.0 <= ma5_dev <= 2.0) and (3.0 <= tr5 <= 20.0) and vm <= 1.25
        levels = _make_trade_levels(c, ma5, ma10) if legacy else _make_trend_levels(c, ma10, ma20, TREND_CORE_PROFILE, ma5=ma5)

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
                "emotion_stage": stage_key,
                "emotion_temp": temp,
                "sector_zt_count": sec_zt,
                "signal_tag": f"主线缩量回踩 · 守{support}日线" if strict else f"容量中军{amt:.0f}亿 · 贴5日线({ma5_dev:+.1f}%)",
                "reason_brief": (f"主线板块有助攻，回踩{support}日线后收阳站稳，量比 {vm:.2f} 倍。" + quality_note(evidence))
                if strict else f"近5日趋势 +{tr5:.1f}% 呈均线多头，今日回踩5日线({ma5:.2f})附近且量比 {vm:.2f} 倍无恐慌抛压，属主线容量中军低吸窗。" + quality_note(evidence),
                "quadrant": {"x": ma5_dev, "y": tr5, "size": round(amt, 2), "sweet": sweet},
                "factors": {
                    **evidence, "ma5_dev_pct": ma5_dev, "trend_5d_pct": tr5, "vol_mult": vm, "ma5": ma5, "ma10": ma10, "sector_zt": sec_zt},
                "levels": levels,
            }
        )


    return picks


def eval_weak_to_strong(ctx: EvalContext) -> list[dict[str, Any]]:
    bundle = ctx.bundle
    params = effective_params(ctx, "weak_to_strong")
    legacy = legacy_rules("weak_to_strong", params)
    limits_for = daily_limits(params)
    date_idx = ctx.date_idx
    day_bars = ctx.day_bars
    stage_key = ctx.stage_key
    temp = ctx.temp
    ind_zt_map = ctx.ind_zt_map
    max_meta_pct = int(params["max_meta_pct"])
    picks: list[dict[str, Any]] = []
    min_today_pct = safe_float(params["min_today_pct"])
    min_vm = safe_float(params["min_vol_mult"])
    max_vm = safe_float(params["max_vol_mult"])
    min_amt = safe_float(params["min_amount_yi"])

    prev_td = bundle.dates[date_idx - 1] if date_idx > 0 else ""
    prev_lims = bundle.limits_by_date.get(prev_td, {}) if prev_td else {}

    for bar in day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"])
        limits = params if legacy else limits_for(sym)
        amt = safe_float(bar["amount_yi"])
        c = safe_float(bar["close"])
        o = safe_float(bar["open"])
        pct = safe_float(bar["pct_chg"])
        if amt < min_amt or c <= o or pct < min_today_pct:
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        prev_bar = st.get("prev_bar") if legacy else bundle.bars_by_sym.get(sym, {}).get(prev_td)
        if not prev_bar:
            continue

        prev_pct = safe_float(prev_bar["pct_chg"])
        prev_high = safe_float(prev_bar["high"])
        prev_close = safe_float(prev_bar["close"])
        prev_open = safe_float(prev_bar["open"])
        prev_lp = prev_lims.get(sym)
        was_broken = bool(prev_lp and prev_lp.get("is_break")) if legacy else is_bar_broken_board(sym, prev_bar, prev_lp)
        upper_shadow_pct = safe_pct_change(prev_high, max(prev_close, prev_open), 0.0)
        had_diverge = was_broken or (prev_pct <= limits["max_prev_pct"] and (prev_pct < -0.5 or upper_shadow_pct >= 2.2))
        if not had_diverge:
            continue

        # Today must reclaim above yesterday's close (strong reversal)
        if c <= max(prev_close, prev_open) * 1.005:
            continue

        vm = safe_float(st.get("vol_mult_5d"), 1.0)
        if not (min_vm <= vm <= max_vm):
            continue

        ind = bundle.industry_map.get(sym, "A股")
        sec_zt = ind_zt_map.get(ind, 0)
        drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=(sec_zt >= 2 or amt >= 6.0), consec_boards=0)
        if drv.meta_pct > max_meta_pct:
            continue

        ma5 = safe_float(st.get("ma5"), c)
        ma10 = safe_float(st.get("ma10"), c)
        evidence = daily_evidence(ctx, sym, bar, params, legacy=legacy)
        if evidence is None:
            continue
        score = 58.0
        if was_broken:
            score += 18.0
        elif prev_pct <= -1.5:
            score += 12.0
        else:
            score += 8.0
        if pct >= 7.0:
            score += 10.0
        elif pct >= 4.5:
            score += 6.0
        if 1.2 <= vm <= 2.5:
            score += 8.0
        score += min(8.0, sec_zt * 2.5)
        if drv.meta_pct >= 50:
            score -= 14.0
        score = round(clamp(score, 38.0, 98.0), 1)
        grade = "S" if score >= 82 else ("A" if score >= 68 else "B")
        sweet = (3.5 <= pct <= 11.0) and (1.1 <= vm <= 2.6)
        levels = _make_trade_levels(c, ma5, ma10)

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
                "emotion_stage": stage_key,
                "emotion_temp": temp,
                "sector_zt_count": sec_zt,
                "signal_tag": "炸板反包弱转强" if was_broken else f"昨分歧({prev_pct:+.1f}%)今反包",
                "reason_brief": f"昨日{'盘中炸板分歧' if was_broken else f'分歧震荡({prev_pct:+.1f}%)'}后，今日反包收涨 {pct:+.2f}%（量比 {vm:.2f} 倍）收复前日实体，属游资经典弱转强信号。" + quality_note(evidence),
                "quadrant": {"x": round(pct, 2), "y": round(vm, 2), "size": round(amt, 2), "sweet": sweet},
                "factors": {
                    **evidence, "prev_pct": round(prev_pct, 2), "was_broken": was_broken, "vol_mult": vm, "sector_zt": sec_zt, "meta_pct": drv.meta_pct},
                "levels": levels,
            }
        )


    return picks
