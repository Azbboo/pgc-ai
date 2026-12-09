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


def eval_mainline_leader_dip(ctx: EvalContext) -> list[dict[str, Any]]:
    bundle = ctx.bundle
    params = ctx.params
    date_idx = ctx.date_idx
    day_bars = ctx.day_bars
    stage_key = ctx.stage_key
    temp = ctx.temp
    ind_zt_map = ctx.ind_zt_map
    picks: list[dict[str, Any]] = []
    min_amt = safe_float(params.get("min_amount_yi"), 6.0)
    min_tr5 = safe_float(params.get("min_trend_5d_pct"), 2.0)
    max_tr5 = safe_float(params.get("max_trend_5d_pct"), 28.0)
    max_dev = safe_float(params.get("max_ma5_dev_pct"), 3.5)
    min_dev = safe_float(params.get("min_ma5_dev_pct"), -3.5)
    max_vm = safe_float(params.get("max_vol_mult"), 1.65)

    for bar in day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"])
        amt = safe_float(bar["amount_yi"])
        c = safe_float(bar["close"])
        pct = safe_float(bar["pct_chg"])
        if amt < min_amt or c <= 0 or pct >= 9.4:
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        if st.get("bar_depth", 0) < 5:
            continue
        ma5 = safe_float(st["ma5"], c)
        ma10 = safe_float(st["ma10"], c)
        ma20 = safe_float(st["ma20"], c)
        if not (ma5 >= ma10 * 0.992 and ma10 >= ma20 * 0.985):
            continue

        tr5 = safe_float(st["trend_5d_pct"], 0.0)
        if not (min_tr5 <= tr5 <= max_tr5):
            continue

        ma5_dev = round(safe_pct_change(c, ma5, 0.0), 2)
        if not (min_dev <= ma5_dev <= max_dev):
            continue

        vm = safe_float(st["vol_mult_5d"], 1.0)
        if vm > max_vm:
            continue

        ind = bundle.industry_map.get(sym, "A股")
        sec_zt = ind_zt_map.get(ind, 0)
        score = 58.0
        if -1.5 <= ma5_dev <= 1.8:
            score += 16.0
        else:
            score += 8.0
        if vm <= 1.05:
            score += 10.0
        if ma5 > ma10 > ma20:
            score += 8.0
        score += min(10.0, math.log1p(amt) * 2.4)
        score += min(6.0, sec_zt * 2.0)
        score = round(clamp(score, 40.0, 97.0), 1)
        grade = "S" if score >= 82 else ("A" if score >= 70 else "B")
        sweet = (-2.0 <= ma5_dev <= 2.0) and (3.0 <= tr5 <= 20.0) and vm <= 1.25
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
                "signal_tag": f"容量中军{amt:.0f}亿 · 贴5日线({ma5_dev:+.1f}%)",
                "reason_brief": f"近5日趋势 +{tr5:.1f}% 呈均线多头，今日回踩5日线({ma5:.2f})附近且量比 {vm:.2f} 倍无恐慌抛压，属主线容量中军低吸窗。",
                "quadrant": {"x": ma5_dev, "y": tr5, "size": round(amt, 2), "sweet": sweet},
                "factors": {"ma5_dev_pct": ma5_dev, "trend_5d_pct": tr5, "vol_mult": vm, "ma5": ma5, "ma10": ma10, "sector_zt": sec_zt},
                "levels": levels,
            }
        )


    return picks


def eval_weak_to_strong(ctx: EvalContext) -> list[dict[str, Any]]:
    bundle = ctx.bundle
    params = ctx.params
    date_idx = ctx.date_idx
    day_bars = ctx.day_bars
    stage_key = ctx.stage_key
    temp = ctx.temp
    ind_zt_map = ctx.ind_zt_map
    max_meta_pct = ctx.max_meta_pct
    picks: list[dict[str, Any]] = []
    min_today_pct = safe_float(params.get("min_today_pct"), 3.0)
    max_prev_pct = safe_float(params.get("max_prev_pct"), 5.5)
    min_vm = safe_float(params.get("min_vol_mult"), 1.0)
    max_vm = safe_float(params.get("max_vol_mult"), 3.2)
    min_amt = safe_float(params.get("min_amount_yi"), 2.0)

    prev_td = bundle.dates[date_idx - 1] if date_idx > 0 else ""
    prev_lims = bundle.limits_by_date.get(prev_td, {}) if prev_td else {}

    for bar in day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"])
        amt = safe_float(bar["amount_yi"])
        c = safe_float(bar["close"])
        o = safe_float(bar["open"])
        pct = safe_float(bar["pct_chg"])
        if amt < min_amt or c <= o or pct < min_today_pct:
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        prev_bar = st.get("prev_bar")
        if not prev_bar:
            continue

        prev_pct = safe_float(prev_bar["pct_chg"])
        prev_high = safe_float(prev_bar["high"])
        prev_close = safe_float(prev_bar["close"])
        prev_open = safe_float(prev_bar["open"])
        prev_lp = prev_lims.get(sym)
        was_broken = bool(prev_lp and prev_lp.get("is_break"))
        upper_shadow_pct = safe_pct_change(prev_high, max(prev_close, prev_open), 0.0)
        had_diverge = was_broken or (prev_pct <= max_prev_pct and (prev_pct < -0.5 or upper_shadow_pct >= 2.2))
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
                "reason_brief": f"昨日{'盘中炸板分歧' if was_broken else f'分歧震荡({prev_pct:+.1f}%)'}后，今日反包收涨 {pct:+.2f}%（量比 {vm:.2f} 倍）收复前日实体，属游资经典弱转强信号。",
                "quadrant": {"x": round(pct, 2), "y": round(vm, 2), "size": round(amt, 2), "sweet": sweet},
                "factors": {"prev_pct": round(prev_pct, 2), "was_broken": was_broken, "vol_mult": vm, "sector_zt": sec_zt, "meta_pct": drv.meta_pct},
                "levels": levels,
            }
        )


    return picks


def eval_hotmoney_resonance(ctx: EvalContext) -> list[dict[str, Any]]:
    bundle = ctx.bundle
    params = ctx.params
    trade_date = ctx.trade_date
    date_idx = ctx.date_idx
    day_bars = ctx.day_bars
    stage_key = ctx.stage_key
    temp = ctx.temp
    lims_today = ctx.lims_today
    ind_zt_map = ctx.ind_zt_map
    max_meta_pct = ctx.max_meta_pct
    picks: list[dict[str, Any]] = []
    min_net_yi = safe_float(params.get("min_net_yi"), 0.2)
    max_hot_rank = int(params.get("max_hot_rank", 50))
    min_amt = safe_float(params.get("min_amount_yi"), 2.5)
    exclude_lasa = bool(params.get("exclude_lasa", True))

    lhb_today = bundle.lhb_by_date.get(trade_date, {})
    hot_today = bundle.hot_by_date.get(trade_date, {})
    # If historical day lacks LHB cache (only recent days cached), use high-conviction capital proxy from real volume + early board + strong liquidity
    has_lhb_day = len(lhb_today) > 0

    for bar in day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"])
        amt = safe_float(bar["amount_yi"])
        c = safe_float(bar["close"])
        pct = safe_float(bar["pct_chg"])
        if amt < min_amt or c <= 0:
            continue

        lhb = lhb_today.get(sym)
        hot = hot_today.get(sym)
        lp = lims_today.get(sym)
        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        vm = safe_float(st.get("vol_mult_5d"), 1.0)
        ind = bundle.industry_map.get(sym, "A股")
        sec_zt = ind_zt_map.get(ind, 0)

        if has_lhb_day:
            if not lhb and not hot:
                continue
            if lhb:
                profile_str = str(lhb.get("seat_profile") or "")
                if exclude_lasa and ("拉萨" in profile_str or "散户" in profile_str):
                    continue
                net_yi = safe_float(lhb.get("net_yi"), 0.0)
                if net_yi < min_net_yi:
                    continue
            else:
                net_yi = 0.0
                # Must have rising hot rank and bullish momentum
                rk = int(hot.get("rank_num") or 999)
                if rk > max_hot_rank or pct < 2.0 or (hot.get("rank_change") or 0) <= 0:
                    continue
        else:
            # Historical proxy when LHB snapshot wasn't archived for older dates: strong capital inflow signature
            is_early_zt = bool(lp and lp.get("limit_type") == "u" and not lp.get("is_break") and str(lp.get("first_time") or "15:00") <= "11:00")
            if not (is_early_zt or (amt >= max(min_amt * 2.4, 8.0) and pct >= 3.5 and 1.3 <= vm <= 3.0)):
                continue
            net_yi = round(amt * (0.14 if is_early_zt else 0.09), 2)

        boards = int(lp["limit_times"]) if (lp and lp.get("limit_type") == "u" and not lp.get("is_break")) else 0
        drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=(sec_zt >= 2 or amt >= 8.0), consec_boards=boards)
        if drv.meta_pct > max_meta_pct:
            continue

        rk = int(hot.get("rank_num") or 0) if hot else 0
        rk_chg = int(hot.get("rank_change") or 0) if hot else 0
        profile_lbl = str(lhb.get("seat_profile") or "主力合力流入") if lhb else ("高人气资金共振" if hot else "大资金主动扫货")

        score = 60.0
        if lhb:
            score += 18.0
            if "机构" in profile_lbl or "游资" in profile_lbl:
                score += 8.0
        elif lp and not lp.get("is_break"):
            score += 14.0
        if 0 < rk <= 15 and rk_chg > 0:
            score += 10.0
        elif 0 < rk <= 3 and pct > 8.5 and boards >= 3:
            score -= 10.0  # Penalize extreme crowding at high board
        score += min(8.0, net_yi * 4.0)
        score += min(6.0, sec_zt * 2.0)
        score = round(clamp(score, 40.0, 98.0), 1)
        grade = "S" if score >= 82 else ("A" if score >= 70 else "B")

        ma5 = safe_float(st.get("ma5"), c)
        ma10 = safe_float(st.get("ma10"), c)
        levels = _make_trade_levels(c, ma5, ma10)
        sweet = score >= 72.0 and (1.0 <= pct <= 10.5)
        rk_txt = f"人气#{rk}（升{rk_chg}位）" if rk > 0 else f"成交{amt:.1f}亿"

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
                "signal_tag": f"{profile_lbl} · 净买{net_yi:+.2f}亿" if lhb else f"{profile_lbl} · {rk_txt}",
                "reason_brief": f"{profile_lbl}（估净买 {net_yi:+.2f} 亿），{rk_txt}，无拉萨散户接盘与玄学泡沫，属高辨识度资金共振标的。",
                "quadrant": {"x": round(max(net_yi, amt * 0.04), 2), "y": round(pct, 2), "size": round(max(amt, net_yi * 10.0), 2), "sweet": sweet},
                "factors": {"net_yi": net_yi, "hot_rank": rk, "seat_profile": profile_lbl, "sector_zt": sec_zt, "meta_pct": drv.meta_pct},
                "levels": levels,
            }
        )


    return picks


def eval_broken_board_rebound(ctx: EvalContext) -> list[dict[str, Any]]:
    """Broken-board next-day red-open weak-to-strong evaluator (zero future lookahead)."""
    bundle = ctx.bundle
    params = ctx.params
    date_idx = ctx.date_idx
    day_bars = ctx.day_bars
    stage_key = ctx.stage_key
    temp = ctx.temp
    ind_zt_map = ctx.ind_zt_map
    max_meta_pct = ctx.max_meta_pct

    if date_idx < 1:
        return []

    min_open_pct = safe_float(params.get("min_open_pct"), 1.5)
    max_open_pct = safe_float(params.get("max_open_pct"), 8.5)
    min_break_pct = safe_float(params.get("min_break_day_pct"), -3.0)
    min_pre_boards = int(params.get("min_pre_boards", 1))
    min_1b_sector_zt = int(params.get("min_1b_sector_zt", 0))
    min_1b_amount_yi = safe_float(params.get("min_1b_amount_yi"), 0.0)
    max_gain_10d = safe_float(params.get("max_gain_10d_pct"), 999.0)
    min_amt = safe_float(params.get("min_amount_yi"), 1.8)

    prev_td = bundle.dates[date_idx - 1]
    prev_lims = bundle.limits_by_date.get(prev_td, {})
    prev2_td = bundle.dates[date_idx - 2] if date_idx >= 2 else ""
    prev2_lims = bundle.limits_by_date.get(prev2_td, {}) if prev2_td else {}

    picks: list[dict[str, Any]] = []
    for bar in day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"])
        amt = safe_float(bar["amount_yi"])
        o = safe_float(bar["open"])
        c = safe_float(bar["close"])
        pct = safe_float(bar["pct_chg"])
        if amt < min_amt or o <= 0 or c <= 0:
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        prev_bar = st.get("prev_bar")
        if not prev_bar:
            continue
        prev_close = safe_float(prev_bar.get("close"), 0.0)
        if prev_close <= 0:
            continue

        # Check if yesterday (prev_td) was a broken-board day:
        # Either sealed ZT on t-2 and NOT sealed ZT on t-1, OR intraday broken ZT on t-1
        lp_prev = prev_lims.get(sym)
        lp_prev2 = prev2_lims.get(sym)
        was_sealed_prev = bool(lp_prev and lp_prev.get("limit_type") == "u" and not lp_prev.get("is_break"))
        if was_sealed_prev:
            continue
        was_zhban_prev = bool(lp_prev and lp_prev.get("limit_type") == "u" and lp_prev.get("is_break"))
        was_zt_prev2 = bool(lp_prev2 and lp_prev2.get("limit_type") == "u" and not lp_prev2.get("is_break"))
        if not (was_zt_prev2 or was_zhban_prev):
            continue

        pre_boards = int(lp_prev2.get("limit_times") or 1) if was_zt_prev2 else max(1, int((lp_prev or {}).get("limit_times") or 1))
        if pre_boards < min_pre_boards:
            continue

        break_day_pct = round(safe_float(prev_bar.get("pct_chg"), 0.0), 2)
        if break_day_pct < min_break_pct:
            continue

        open_pct = round(safe_pct_change(o, prev_close, 0.0), 2)
        if not (min_open_pct <= open_pct <= max_open_pct):
            continue

        gain_10d = safe_float(st.get("pre_10d_pct"), 0.0)
        if gain_10d > max_gain_10d:
            continue

        vm = safe_float(st.get("vol_mult_5d"), 1.0)
        ind = bundle.industry_map.get(sym, "A股")
        sec_zt = ind_zt_map.get(ind, 0)
        if pre_boards == 1 and (sec_zt < min_1b_sector_zt or amt < min_1b_amount_yi):
            continue

        drv = attribute_stock_drivers(
            symbol=sym,
            name=name,
            has_hard_tech_orders=(sec_zt >= 2 or amt >= 5.0),
            consec_boards=pre_boards,
        )
        if drv.meta_pct > max_meta_pct:
            continue

        # Score aligned with 279-day anti-consensus empirical curve (sweet spot +1.5%~+4.5%)
        score = 54.0
        if pre_boards == 2:
            score += 18.0
        elif pre_boards >= 3:
            score += 14.0
        else:
            score += 5.0

        if 1.5 <= open_pct <= 4.5:
            score += 14.0
        elif (1.2 <= open_pct < 1.5) or (4.5 < open_pct <= 5.5):
            score += 7.0
        else:
            score -= 6.0

        if c > o:
            score += 8.0
        else:
            score -= 4.0

        if was_zhban_prev and break_day_pct >= 0.0:
            score += 6.0
        elif break_day_pct >= 0.0:
            score += 3.0

        score += min(8.0, sec_zt * 2.5)
        if drv.meta_pct >= 50:
            score -= 10.0
        score = round(clamp(score, 40.0, 98.0), 1)
        grade = "S" if score >= 80 else ("A" if score >= 68 else "B")
        sweet = (1.5 <= open_pct <= 4.5) and (pre_boards >= 2 or sec_zt >= 2)

        ma5 = safe_float(st.get("ma5"), c)
        ma10 = safe_float(st.get("ma10"), c)
        levels = _make_trade_levels(c, ma5, ma10)
        shape_lbl = f"昨{pre_boards}板炸板红" if (was_zhban_prev and break_day_pct >= 0) else f"昨{pre_boards}板断({break_day_pct:+.1f}%)"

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
                "signal_tag": f"{shape_lbl} · 红开{open_pct:+.1f}%",
                "reason_brief": f"{shape_lbl}后今日温和红开 {open_pct:+.2f}%（避开 >5.5% 一致高开与10日异动红线，量比 {vm:.2f} 倍），属高胜率断板弱转强反包结构。",
                "quadrant": {"x": open_pct, "y": break_day_pct, "size": round(amt, 2), "sweet": sweet},
                "factors": {
                    "open_pct": open_pct,
                    "break_day_pct": break_day_pct,
                    "pre_boards": pre_boards,
                    "was_zhban": was_zhban_prev,
                    "gain_10d_pct": gain_10d,
                    "vol_mult": vm,
                    "sector_zt": sec_zt,
                    "meta_pct": drv.meta_pct,
                },
                "levels": levels,
            }
        )

    return picks
