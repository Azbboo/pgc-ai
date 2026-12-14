"""Breakout & first-board strategy evaluators (vol_breakout / first_board / first_board_pullback)."""

from __future__ import annotations

import math
from typing import Any

from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.strategy_arena.models import (
    EvalContext,
    _compute_symbol_rolling_stats,
    _hhmm_to_hours_after_open,
    _make_trade_levels,
)
from app.utils.math_safe import clamp, safe_div, safe_float, safe_pct_change


def eval_vol_breakout(ctx: EvalContext) -> list[dict[str, Any]]:
    bundle = ctx.bundle
    params = ctx.params
    date_idx = ctx.date_idx
    day_bars = ctx.day_bars
    stage_key = ctx.stage_key
    temp = ctx.temp
    lims_today = ctx.lims_today
    ind_zt_map = ctx.ind_zt_map
    max_meta_pct = ctx.max_meta_pct
    picks: list[dict[str, Any]] = []
    min_vm = safe_float(params.get("min_vol_mult"), 1.5)
    max_vm = safe_float(params.get("max_vol_mult"), 3.5)
    min_pct = safe_float(params.get("min_pct"), 2.0)
    max_pct = safe_float(params.get("max_pct"), 11.5)
    min_amt = safe_float(params.get("min_amount_yi"), 2.0)
    min_sec_zt = int(params.get("min_sector_zt", 0))

    for bar in day_bars:
        name = str(bar.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        sym = str(bar["symbol"])
        c = safe_float(bar["close"])
        o = safe_float(bar["open"])
        pct = safe_float(bar["pct_chg"])
        amt = safe_float(bar["amount_yi"])
        if c <= o or c <= 0 or amt < min_amt or not (min_pct <= pct <= max_pct):
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        if st.get("bar_depth", 0) < 3:
            continue
        vm = safe_float(st["vol_mult_5d"], 1.0)
        if not (min_vm <= vm <= max_vm):
            continue

        ma5 = safe_float(st["ma5"], c)
        ma10 = safe_float(st["ma10"], c)
        if c < ma5 * 0.99:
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

        # Score: sweet spot 1.6~2.8x vol, standing on MA5, sector assistance, solid liquidity
        score = 56.0
        if 1.6 <= vm <= 2.8:
            score += 16.0
        else:
            score += 7.0
        if ma5 >= ma10:
            score += 10.0
        score += min(12.0, sec_zt * 3.0)
        score += min(8.0, math.log1p(max(amt, 0.1)) * 2.5)
        if drv.meta_pct >= 50:
            score -= 12.0
        score = round(clamp(score, 35.0, 98.0), 1)
        grade = "S" if score >= 80 else ("A" if score >= 68 else "B")
        sweet = (1.5 <= vm <= 3.0) and (2.5 <= pct <= 9.5) and (ma5 >= ma10)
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
                "signal_tag": f"放量{vm:.1f}倍·{'首板启动' if boards == 1 else ('多头中大阳' if pct >= 5 else '温和阳线')}",
                "reason_brief": f"成交 {amt:.1f} 亿，5日量比 {vm:.2f} 倍落在健康放量带，收盘站稳5日线 {ma5:.2f}（所属「{ind}」{sec_zt}家涨停）。",
                "quadrant": {"x": round(vm, 2), "y": round(pct, 2), "size": round(amt, 2), "sweet": sweet},
                "factors": {"vol_mult": vm, "ma5": ma5, "ma10": ma10, "boards": boards, "meta_pct": drv.meta_pct, "sector_zt": sec_zt},
                "levels": levels,
            }
        )


    return picks


def _classify_seal_and_break_risk(
    *,
    fd_ratio: float,
    open_t: int,
    sec_zt: int,
    sec_brk: int,
    sec_break_rate: float,
    market_break_rate: float,
) -> tuple[str, str]:
    """Classify intraday seal stability & broken-board risk tier for a sealed first-board stock."""
    if fd_ratio < 0.05:
        seal_status = "薄封防炸"
    elif open_t > 0 and fd_ratio >= 0.10:
        seal_status = "回封强承接"
    elif open_t > 0:
        seal_status = "换手回封"
    elif fd_ratio >= 0.25:
        seal_status = "硬板封死"
    else:
        seal_status = "封板稳健"

    if (
        fd_ratio < 0.05
        or open_t >= 2
        or (sec_brk >= 2 and sec_brk >= sec_zt)
        or market_break_rate >= 35.0
    ):
        break_risk = "高"
    elif fd_ratio < 0.10 or open_t == 1 or (sec_brk >= 1 and sec_break_rate >= 40.0):
        break_risk = "中"
    else:
        break_risk = "低"
    return seal_status, break_risk


def eval_first_board(ctx: EvalContext) -> list[dict[str, Any]]:
    bundle = ctx.bundle
    params = ctx.params
    trade_date = ctx.trade_date
    date_idx = ctx.date_idx
    stage_key = ctx.stage_key
    temp = ctx.temp
    lims_today = ctx.lims_today
    ind_zt_map = ctx.ind_zt_map
    ind_break_map = ctx.ind_break_map
    market_break_rate = safe_float(ctx.market_break_rate, 0.0)
    max_meta_pct = ctx.max_meta_pct
    picks: list[dict[str, Any]] = []
    before_time = str(params.get("before_time") or "15:00")
    zero_brk = bool(params.get("zero_break_only", False))
    max_open_times = int(params.get("max_open_times", 99))
    exclude_yizi = bool(params.get("exclude_yizi", False))
    max_open_pct = safe_float(params.get("max_open_pct"), 25.0)
    require_above_ma20 = bool(params.get("require_above_ma20", False))
    max_pre_10d_pct = safe_float(params.get("max_pre_10d_pct"), 999.0)
    min_fd = safe_float(params.get("min_fd_yi"), 0.0)
    min_fd_ratio = safe_float(params.get("min_fd_ratio"), 0.0)
    max_mkt_brk = safe_float(params.get("max_market_break_rate"), 100.0)
    min_amt = safe_float(params.get("min_amount_yi"), 1.0)
    min_sec_zt = int(params.get("min_sector_zt", 1))

    if market_break_rate >= max_mkt_brk:
        return []

    for sym, lp in lims_today.items():
        if lp.get("limit_type") != "u" or lp.get("is_break") or int(lp.get("limit_times") or 0) != 1:
            continue
        name = str(lp.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        ftime = str(lp.get("first_time") or "15:00")[:5] or "15:00"
        if before_time and ftime > before_time:
            continue
        open_t = int(lp.get("open_times") or 0)
        if zero_brk and open_t > 0:
            continue
        if open_t > max_open_times:
            continue
        fd_yi = safe_float(lp.get("fd_amount_yi"), 0.0)
        amt = safe_float(lp.get("amount_yi"), 0.0)
        if fd_yi < min_fd or amt < min_amt:
            continue

        fd_ratio = round(safe_div(fd_yi, max(amt, 0.01), 0.0), 4)
        fd_ratio_pct = round(fd_ratio * 100.0, 1)
        if fd_ratio < min_fd_ratio:
            continue

        bar = bundle.bars_by_sym.get(sym, {}).get(trade_date)
        c = safe_float((bar or {}).get("close"), safe_float(lp.get("close"), 0.0))
        if exclude_yizi:
            if bar and c > 0:
                is_yizi = (safe_float(bar.get("low"), c) >= c * 0.995) or (
                    safe_float(bar.get("open"), c) >= c * 0.995 and ftime <= "09:26"
                )
            else:
                is_yizi = ftime <= "09:26" and open_t == 0
            if is_yizi:
                continue

        open_pct = (
            round(safe_pct_change(safe_float(bar.get("open")), safe_float(bar.get("prev_close")), 0.0), 2)
            if (bar and safe_float(bar.get("prev_close")) > 0)
            else 0.0
        )
        if open_pct > max_open_pct:
            continue

        ind = bundle.industry_map.get(sym, "A股")
        sec_zt = ind_zt_map.get(ind, 1)
        if sec_zt < min_sec_zt:
            continue
        sec_brk = ind_break_map.get(ind, 0)
        sec_break_rate = round(safe_div(sec_brk, max(1, sec_zt + sec_brk), 0.0) * 100.0, 1)

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        ma5 = safe_float(st.get("ma5"), c * 0.94)
        ma10 = safe_float(st.get("ma10"), c * 0.91)
        ma20 = safe_float(st.get("ma20"), ma10)
        vm = safe_float(st.get("vol_mult_5d"), 1.0)
        pre_10d_pct = safe_float(st.get("pre_10d_pct"), 0.0)
        above_ma20 = True if st.get("bar_depth", 0) < 3 else (c >= ma20 * 0.995)
        if require_above_ma20 and not above_ma20:
            continue
        if pre_10d_pct > max_pre_10d_pct:
            continue

        drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=(sec_zt >= 3 or amt >= 6.0), consec_boards=1)
        if drv.meta_pct > max_meta_pct:
            continue

        pct = safe_float(lp.get("pct_chg"), 10.0)
        score = 52.0
        if ftime <= "10:15":
            score += 15.0
        elif ftime <= "10:45":
            score += 11.0
        elif ftime <= "11:30":
            score += 6.0
        elif ftime >= "14:00":
            score -= 12.0

        if fd_ratio >= 0.25:
            score += 10.0
        elif fd_ratio >= 0.10:
            score += 5.0
        elif fd_ratio < 0.05:
            score -= 4.0

        if open_t == 0:
            score += 6.0
        elif open_t == 1:
            score += 1.0 if fd_ratio >= 0.10 else -5.0
        else:
            score -= 12.0

        score += min(14.0, sec_zt * 3.0)
        if sec_brk >= 2 and sec_brk >= sec_zt:
            score -= 10.0
        elif sec_brk >= 1 and sec_break_rate >= 40.0:
            score -= 4.0

        if amt >= 8.0:
            score += 8.0
        elif amt >= 4.0:
            score += 5.0
        else:
            score += 2.0
        if pre_10d_pct <= 10.0:
            score += 6.0
        if market_break_rate >= 35.0:
            score -= 8.0
        if drv.meta_pct >= 50:
            score -= 14.0
        score = round(clamp(score, 32.0, 99.0), 1)
        grade = "S" if score >= 82 else ("A" if score >= 68 else "B")

        seal_status, break_risk = _classify_seal_and_break_risk(
            fd_ratio=fd_ratio,
            open_t=open_t,
            sec_zt=sec_zt,
            sec_brk=sec_brk,
            sec_break_rate=sec_break_rate,
            market_break_rate=market_break_rate,
        )

        tag = "S级早盘换手硬首板" if (ftime <= "10:15" and open_t == 0 and sec_zt >= 2 and fd_ratio >= 0.10) else (
            "A级上午先手换手板" if ftime <= "11:30" else ("午后跟风需谨慎" if ftime >= "14:00" else "B级换手首板")
        )
        hours_after = _hhmm_to_hours_after_open(ftime)
        sweet = hours_after <= 1.5 and sec_zt >= 2 and open_t == 0 and fd_ratio >= 0.10 and break_risk == "低"
        levels = _make_trade_levels(c, ma5, ma10)

        reason = (
            f"{ftime} 真实换手首封（高开 {open_pct:+.1f}%，炸板 {open_t} 次），"
            f"封成比 {fd_ratio_pct:.1f}%（{seal_status}），站稳20日线且启动前10日仅 {pre_10d_pct:+.1f}%，"
            f"所属「{ind}」{sec_zt} 家涨停助攻"
        )
        if sec_brk > 0:
            reason += f"（同板块有 {sec_brk} 家炸板注意分歧）"
        if market_break_rate >= 35.0:
            reason += f"；当前全市场炸板率 {market_break_rate:.0f}% 偏高防炸"
        reason += "。"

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
                "signal_tag": tag,
                "reason_brief": reason,
                "quadrant": {"x": hours_after, "y": float(sec_zt), "size": round(max(fd_yi * 4.0, amt), 2), "sweet": sweet},
                "factors": {
                    "first_time": ftime,
                    "hours_after_open": hours_after,
                    "open_times": open_t,
                    "open_pct": open_pct,
                    "pre_10d_pct": pre_10d_pct,
                    "vol_mult": vm,
                    "above_ma20": above_ma20,
                    "fd_yi": fd_yi,
                    "fd_ratio_pct": fd_ratio_pct,
                    "seal_status": seal_status,
                    "break_risk": break_risk,
                    "sector_zt": sec_zt,
                    "sector_break_cnt": sec_brk,
                    "sector_break_rate": sec_break_rate,
                    "market_break_rate": ctx.market_break_rate,
                    "meta_pct": drv.meta_pct,
                },
                "levels": levels,
            }
        )

    return picks


def eval_first_board_pullback(ctx: EvalContext) -> list[dict[str, Any]]:
    bundle = ctx.bundle
    params = ctx.params
    trade_date = ctx.trade_date
    date_idx = ctx.date_idx
    stage_key = ctx.stage_key
    temp = ctx.temp
    lims_today = ctx.lims_today
    ind_zt_map = ctx.ind_zt_map
    max_meta_pct = ctx.max_meta_pct
    picks: list[dict[str, Any]] = []
    min_days = int(params.get("min_days_since_fb", 1))
    lookback = int(params.get("lookback_days", 8))
    min_shrink = safe_float(params.get("min_shrink_ratio"), 0.0)
    max_shrink = safe_float(params.get("max_shrink_ratio"), 0.85)
    min_pct_chg = safe_float(params.get("min_pct_chg"), -25.0)
    max_pct_chg = safe_float(params.get("max_pct_chg"), 25.0)
    min_pb_pct = safe_float(params.get("min_pullback_pct"), -30.0)
    max_pb_pct = safe_float(params.get("max_pullback_pct"), 30.0)
    max_lower_sh = safe_float(params.get("max_lower_shadow_pct"), 99.0)
    max_pre_fb_10d = safe_float(params.get("max_pre_fb_10d_pct"), 999.0)
    exclude_yizi_fb = bool(params.get("exclude_yizi_fb", False))
    require_above_ma20 = bool(params.get("require_above_ma20", False))
    above_ma10_only = bool(params.get("above_ma10_only", True))
    min_amt = safe_float(params.get("min_amount_yi"), 1.2)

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

        pct = round(safe_float(cur["pct_chg"]), 2)
        if not (min_pct_chg <= pct <= max_pct_chg):
            continue

        c = safe_float(cur["close"])
        o = safe_float(cur.get("open"), c)
        l_p = safe_float(cur.get("low"), c)
        lower_sh = round(safe_pct_change(min(o, c), l_p, 0.0), 2) if l_p > 0 else 0.0
        if lower_sh > max_lower_sh:
            continue

        pb_pct = round(safe_pct_change(c, fb_close, 0.0), 2)
        if not (min_pb_pct <= pb_pct <= max_pb_pct):
            continue

        st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
        ma5 = safe_float(st.get("ma5"), c)
        ma10 = safe_float(st.get("ma10"), c)
        ma20 = safe_float(st.get("ma20"), ma10)
        fb_half = round((fb_open + fb_close) / 2.0, 2)

        if require_above_ma20 and st.get("bar_depth", 0) >= 3 and c < ma20 * 0.995:
            continue

        above_ma10 = c >= ma10 * 0.99
        above_fb_open = c >= fb_open * 0.99
        if above_ma10_only and not (above_ma10 and above_fb_open):
            continue

        fb_idx = bundle.date_to_idx.get(fb_td)
        fb_st = _compute_symbol_rolling_stats(bundle, sym, fb_idx) if fb_idx is not None else {}
        pre_fb_10d = safe_float(fb_st.get("pre_10d_pct"), 0.0)
        if pre_fb_10d > max_pre_fb_10d:
            continue

        ind = bundle.industry_map.get(sym, "A股")
        sec_zt = ind_zt_map.get(ind, 0)
        drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=(sec_zt >= 2 or amt >= 6.0), consec_boards=0)
        if drv.meta_pct > max_meta_pct:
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
        sweet = (0.35 <= shrink <= 0.55) and (-4.0 <= pb_pct <= 2.5) and (days_since in (2, 3)) and (score >= 76.0)
        levels = _make_trade_levels(c, ma5, ma10)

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
                "reason_brief": f"{fb_td} 低位首板（前10日 {pre_fb_10d:+.1f}%）后温和缩量至 {int(shrink * 100)}% 浅调第 {days_since} 天，较首板 {pb_pct:+.1f}%，守稳20日线({ma20:.2f})与起涨位 {fb_open:.2f}。",
                "quadrant": {"x": round(shrink * 100.0, 1), "y": pb_pct, "size": round(amt, 2), "sweet": sweet},
                "factors": {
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
