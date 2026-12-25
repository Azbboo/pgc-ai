"""Breakout & first-board strategy evaluators (vol_breakout / first_board / first_board_pullback)."""

from __future__ import annotations

import math
from typing import Any

from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.strategy_arena.models import (
    EvalContext,
    _compute_symbol_rolling_stats,
    _make_trade_levels,
)
from app.utils.math_safe import clamp, safe_div, safe_float, safe_pct_change

from .board_scale import daily_limits
from .evaluators_first_board import _classify_seal_and_break_risk as _classify_seal_and_break_risk
from .evaluators_first_board import eval_first_board as eval_first_board
from .evaluators_trend import _make_trend_levels, _quality_bonus
from .exit_risk import platform_support
from .exit_simulator import BURST_PULLBACK_PROFILE
from .selection import daily_evidence, effective_params, legacy_rules, quality_note


def eval_vol_breakout(ctx: EvalContext) -> list[dict[str, Any]]:
    bundle = ctx.bundle
    params = effective_params(ctx, "vol_breakout")
    legacy = legacy_rules("vol_breakout", params)
    limits_for = daily_limits(params)
    date_idx = ctx.date_idx
    day_bars = ctx.day_bars
    stage_key = ctx.stage_key
    temp = ctx.temp
    lims_today = ctx.lims_today
    ind_zt_map = ctx.ind_zt_map
    max_meta_pct = int(params["max_meta_pct"])
    picks: list[dict[str, Any]] = []
    min_vm = safe_float(params["min_vol_mult"])
    max_vm = safe_float(params["max_vol_mult"])
    min_amt = safe_float(params["min_amount_yi"])
    min_sec_zt = int(params["min_sector_zt"])

    for bar in day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"])
        limits = params if legacy else limits_for(sym)
        c = safe_float(bar["close"])
        o = safe_float(bar["open"])
        pct = safe_float(bar["pct_chg"])
        amt = safe_float(bar["amount_yi"])
        if c <= o or c <= 0 or amt < min_amt or not (limits["min_pct"] <= pct <= limits["max_pct"]):
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        if st.get("bar_depth", 0) < 3:
            continue
        vm = safe_float(st["vol_mult_5d"], 1.0)
        if not (min_vm <= vm <= max_vm):
            continue

        ma5 = safe_float(st["ma5"], c)
        ma10 = safe_float(st["ma10"], c)
        ma20 = st["ma20"]
        if "min_ma5_ma10_ratio" not in params:
            if c < ma5 * 0.99:
                continue
        elif c < ma5 or c < ma20 or ma5 < ma10 * params["min_ma5_ma10_ratio"]:
            continue
        if "max_pre_10d_pct" in params and st["pre_10d_pct"] > limits["max_pre_10d_pct"]:
            continue

        ind = bundle.industry_map.get(sym, "A股")
        sec_zt = ind_zt_map.get(ind, 0)
        if sec_zt < min_sec_zt:
            continue

        lp = lims_today.get(sym)
        boards = int(lp["limit_times"]) if (lp and lp.get("limit_type") == "u" and not lp.get("is_break")) else 0
        drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=(sec_zt >= 2 or amt >= 6.0), consec_boards=boards)
        if drv.meta_pct > max_meta_pct:
            continue

        evidence = daily_evidence(ctx, sym, bar, params, legacy=legacy)
        if evidence is None:
            continue
        score = 56.0
        if 1.6 <= vm <= 2.8:
            score += 16.0
        else:
            score += 7.0
        if ma5 >= ma10:
            score += 10.0
        score += min(12.0, sec_zt * 3.0)
        score += min(8.0, math.log1p(max(amt, 0.1)) * 2.5)
        score += _quality_bonus(evidence, params, close_bonus=6.0)
        if drv.meta_pct >= 50:
            score -= 12.0
        score = round(clamp(score, 35.0, 98.0), 1)
        grade = "S" if score >= 80 else ("A" if score >= 68 else "B")
        sweet = ma5 >= ma10 and (not legacy or (1.5 <= vm <= 3.0 and 2.5 <= pct <= 9.5))
        levels = _make_trade_levels(c, ma5, ma10) if legacy else _make_trend_levels(c, ma10, ma20, BURST_PULLBACK_PROFILE, ma5=ma5)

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
                "signal_tag": f"放量{vm:.1f}倍·{'首板启动' if boards == 1 else ('多头中大阳' if pct >= 5 else '温和阳线')}",
                "reason_brief": f"成交 {amt:.1f} 亿，5日量比 {vm:.2f} 倍落在健康放量带，收盘站稳5日线 {ma5:.2f}（所属「{ind}」{sec_zt}家涨停）。" + quality_note(evidence),
                "quadrant": {"x": round(vm, 2), "y": round(pct, 2), "size": round(amt, 2), "sweet": sweet},
                "factors": {
                    **evidence, "vol_mult": vm, "ma5": ma5, "ma10": ma10, "boards": boards,
                    "meta_pct": drv.meta_pct, "sector_zt": sec_zt,
                    **({} if legacy else {
                        "pre_10d_pct": st["pre_10d_pct"], "struct_low": platform_support(st, neckline=True),
                    }),
                },
                "levels": levels,
            }
        )


    return picks


def eval_first_board_pullback(ctx: EvalContext) -> list[dict[str, Any]]:
    bundle = ctx.bundle
    params = effective_params(ctx, "first_board_pullback")
    legacy = legacy_rules("first_board_pullback", params)
    limits_for = daily_limits(params)
    trade_date = ctx.trade_date
    date_idx = ctx.date_idx
    stage_key = ctx.stage_key
    temp = ctx.temp
    lims_today = ctx.lims_today
    ind_zt_map = ctx.ind_zt_map
    max_meta_pct = int(params["max_meta_pct"])
    picks: list[dict[str, Any]] = []
    min_days = int(params["min_days_since_fb"])
    lookback = int(params["lookback_days"])
    min_shrink = safe_float(params["min_shrink_ratio"])
    max_shrink = safe_float(params["max_shrink_ratio"])
    exclude_yizi_fb = bool(params["exclude_yizi_fb"])
    require_above_ma20 = bool(params["require_above_ma20"])
    above_ma10_only = bool(params["above_ma10_only"])
    min_amt = safe_float(params["min_amount_yi"])

    win_start = max(0, date_idx - lookback)
    fb_latest: dict[str, tuple[str, int]] = {}
    for i in range(win_start, date_idx):
        td_past = bundle.dates[i]
        for sym, lp in bundle.limits_by_date.get(td_past, {}).items():
            if lp.get("limit_type") == "u" and not lp.get("is_break") and int(lp.get("limit_times") or 0) == 1:
                fb_latest[sym] = (td_past, date_idx - i)

    for sym, (fb_td, days_since) in fb_latest.items():
        if days_since < min_days or days_since > lookback:
            continue
        # Skip if limit-up today
        today_lp = lims_today.get(sym)
        if today_lp and today_lp.get("limit_type") == "u" and not today_lp.get("is_break"):
            continue
        cur = bundle.bars_by_sym.get(sym, {}).get(trade_date)
        fb_bar = bundle.bars_by_sym.get(sym, {}).get(fb_td)
        if not cur or not fb_bar:
            continue
        name = str(cur.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        amt = safe_float(cur["amount_yi"])
        fb_vol = safe_float(fb_bar["vol"])
        if amt < min_amt or fb_vol <= 0:
            continue

        fb_open = safe_float(fb_bar["open"])
        fb_close = safe_float(fb_bar["close"])
        if exclude_yizi_fb and fb_close > 0 and safe_float(fb_bar.get("low"), fb_close) >= fb_close * 0.995:
            continue

        shrink = round(safe_div(safe_float(cur["vol"]), fb_vol, 1.0), 2)
        if not (min_shrink <= shrink <= max_shrink):
            continue

        limits = params if legacy else limits_for(sym)
        pct = round(safe_float(cur["pct_chg"]), 2)
        if not (limits["min_pct_chg"] <= pct <= limits["max_pct_chg"]):
            continue

        c = safe_float(cur["close"])
        o = safe_float(cur.get("open"), c)
        l_p = safe_float(cur.get("low"), c)
        lower_sh = round(safe_pct_change(min(o, c), l_p, 0.0), 2) if l_p > 0 else 0.0
        if lower_sh > limits["max_lower_shadow_pct"]:
            continue

        pb_pct = round(safe_pct_change(c, fb_close, 0.0), 2)
        if not (limits["min_pullback_pct"] <= pb_pct <= limits["max_pullback_pct"]):
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        ma5 = safe_float(st.get("ma5"), c)
        ma10 = safe_float(st.get("ma10"), c)
        ma20 = safe_float(st.get("ma20"), ma10)
        fb_half = round((fb_open + fb_close) / 2.0, 2)

        if require_above_ma20 and (not legacy or st["bar_depth"] >= 3) and c < ma20 * params.get("min_ma20_ratio", 0.995):
            continue

        above_ma10 = c >= ma10 * 0.99
        if ("min_fb_open_ratio" in params and c < fb_open * params["min_fb_open_ratio"]) or (
            above_ma10_only and (not above_ma10 or c < fb_open * 0.99)
        ):
            continue

        fb_idx = bundle.date_to_idx.get(fb_td)
        fb_st = _compute_symbol_rolling_stats(bundle, sym, fb_idx) if fb_idx is not None else {}
        pre_fb_10d = safe_float(fb_st.get("pre_10d_pct"), 0.0)
        if pre_fb_10d > limits["max_pre_fb_10d_pct"]:
            continue

        ind = bundle.industry_map.get(sym, "A股")
        sec_zt = ind_zt_map.get(ind, 0)
        drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=(sec_zt >= 2 or amt >= 6.0), consec_boards=0)
        if drv.meta_pct > max_meta_pct:
            continue

        evidence = daily_evidence(ctx, sym, cur, params, legacy=legacy)
        if evidence is None:
            continue
        score = 52.0
        if 0.35 <= shrink <= 0.55:
            score += 18.0
        elif 0.30 <= shrink <= 0.65:
            score += 9.0
        else:
            score += 3.0
        if amt >= 6.0:
            score += 10.0
        elif amt >= 3.0:
            score += 4.0
        else:
            score += 2.0
        score += 8.0 if days_since in (2, 3) else 2.0
        if c >= ma5 * 0.985:
            score += 8.0
        elif above_ma10:
            score += 3.0
        if c >= fb_half:
            score += 6.0
        if lower_sh <= 1.2:
            score += 5.0
        score += min(4.0, sec_zt * 1.5)
        if drv.meta_pct >= 50:
            score -= 14.0
        score = round(clamp(score, 35.0, 98.0), 1)
        grade = "S" if score >= 82 else ("A" if score >= 70 else "B")
        support = f"关注10日线({ma10:.2f})" if legacy else f"守稳20日线({ma20:.2f})"
        sweet = (0.35 <= shrink <= 0.55) and (-4.0 <= pb_pct <= 2.5) and (days_since in (2, 3)) and (score >= 76.0)
        levels = _make_trade_levels(c, ma5, ma10) if legacy else _make_trend_levels(c, ma10, ma20, BURST_PULLBACK_PROFILE, ma5=ma5)

        picks.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": name,
                "industry": ind,
                "price": round(c, 2),
                "pct_chg": pct,
                "amount_yi": round(amt, 2),
                "score": score,
                "grade": grade,
                "emotion_stage": stage_key,
                "emotion_temp": temp,
                "sector_zt_count": sec_zt,
                "signal_tag": f"{days_since}天前低位首板 · 缩量{int(shrink * 100)}%",
                "reason_brief": f"{fb_td} 低位首板（前10日 {pre_fb_10d:+.1f}%）后温和缩量至 {int(shrink * 100)}% 浅调第 {days_since} 天，较首板 {pb_pct:+.1f}%，{support}与起涨位 {fb_open:.2f}。" + quality_note(evidence),
                "quadrant": {"x": round(shrink * 100.0, 1), "y": pb_pct, "size": round(amt, 2), "sweet": sweet},
                "factors": {
                    **evidence,
                    "shrink_ratio": shrink,
                    "days_since_fb": days_since,
                    "pullback_pct": pb_pct,
                    "lower_shadow_pct": lower_sh,
                    "pre_fb_10d_pct": pre_fb_10d,
                    "ma5": ma5,
                    "ma10": ma10,
                    "ma20": ma20,
                    "fb_half": fb_half,
                    "meta_pct": drv.meta_pct,
                },
                "levels": levels,
            }
        )

    return picks
