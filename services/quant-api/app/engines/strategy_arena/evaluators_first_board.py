"""Original first_board rules."""


from __future__ import annotations

from statistics import median
from typing import Any

from app.engines.call_auction.seal_state_machine import is_20cm_symbol
from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.strategy_arena.models import (
    EvalContext,
    _compute_symbol_rolling_stats,
    _hhmm_to_hours_after_open,
    _make_trade_levels,
)
from app.utils.math_safe import clamp, safe_div, safe_float, safe_pct_change


def _classify_seal_and_break_risk(
    *,
    fd_ratio: float,
    open_t: int | None,
    sec_zt: int,
    sec_brk: int,
    sec_break_rate: float,
    market_break_rate: float,
) -> tuple[str, str]:
    """Classify intraday seal stability & broken-board risk tier for a sealed first-board stock."""
    if fd_ratio < 0.05:
        seal_status = "薄封防炸"
    elif open_t is None:
        seal_status = "开板次数待核实"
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
        or (open_t is not None and open_t >= 2)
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

    valid_fb_ratios: list[float] = []
    for lp in lims_today.values():
        if lp.get("limit_type") != "u" or lp.get("is_break") or int(lp.get("limit_times") or 0) != 1:
            continue
        nm = str(lp.get("name") or "")
        if "ST" in nm.upper() or "退" in nm:
            continue
        lp_fd = safe_float(lp.get("fd_amount_yi"), 0.0)
        lp_amt = safe_float(lp.get("amount_yi"), 0.0)
        if lp_fd > 0.0 and lp_amt > 0.0:
            valid_fb_ratios.append(safe_div(lp_fd, lp_amt, 0.0))
    residual_mode = len(valid_fb_ratios) >= 3 and median(valid_fb_ratios) < 0.03
    seal_mode = "residual_rank" if residual_mode else "ratio"

    for sym, lp in lims_today.items():
        if lp.get("limit_type") != "u" or lp.get("is_break") or int(lp.get("limit_times") or 0) != 1:
            continue
        name = str(lp.get("name") or "")
        if "ST" in name.upper() or "退" in name:
            continue
        ftime = str(lp.get("first_time") or "15:00")[:5] or "15:00"
        if before_time and ftime > before_time:
            continue
        open_t = int(lp["open_times"]) if lp.get("open_times") is not None else None
        if zero_brk and open_t != 0:
            continue
        if open_t is not None and open_t > max_open_times:
            continue
        fd_yi = safe_float(lp.get("fd_amount_yi"), 0.0)
        amt = safe_float(lp.get("amount_yi"), 0.0)
        if fd_yi < min_fd or amt < min_amt:
            continue

        fd_ratio = round(safe_div(fd_yi, max(amt, 0.01), 0.0), 4)
        fd_ratio_pct = round(fd_ratio * 100.0, 1)
        raw_ratio = safe_div(fd_yi, amt, 0.0) if (fd_yi > 0.0 and amt > 0.0) else 0.0
        if valid_fb_ratios and fd_yi > 0.0 and amt > 0.0:
            less = sum(1 for r in valid_fb_ratios if r < raw_ratio)
            equal = sum(1 for r in valid_fb_ratios if r == raw_ratio)
            fd_pct_rank = round((less + 0.5 * equal) / len(valid_fb_ratios), 4)
        else:
            fd_pct_rank = 0.0

        if min_fd_ratio > 0.0:
            if residual_mode:
                if fd_yi <= 0.0 or amt <= 0.0 or fd_pct_rank < 0.60:
                    continue
            elif fd_ratio < min_fd_ratio:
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
        effective_max_open_pct = max_open_pct * 1.5 if is_20cm_symbol(sym) else max_open_pct
        if open_pct > effective_max_open_pct:
            continue

        ind = bundle.industry_map.get(sym) or "A股"
        has_ind = ind != "A股"
        sec_zt = ind_zt_map.get(ind, 1) if has_ind else 0
        if has_ind and sec_zt < min_sec_zt:
            continue
        sec_brk = ind_break_map.get(ind, 0) if has_ind else 0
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
        elif open_t is not None:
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

        breaks = f"炸板 {open_t} 次" if open_t is not None else "开板次数待核实"
        reason = (
            f"{ftime} 真实换手首封（高开 {open_pct:+.1f}%，{breaks}），"
            f"封成比 {fd_ratio_pct:.1f}%（{seal_status}），站稳20日线且启动前10日仅 {pre_10d_pct:+.1f}%，"
            + (f"所属「{ind}」{sec_zt} 家涨停助攻" if has_ind else "当日行业记录缺失，未计板块助攻")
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
                    "seal_mode": seal_mode,
                    "fd_pct_rank": fd_pct_rank,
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
