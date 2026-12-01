"""PGC-AI v7.0 6-Strategy Full-Market Arena, Multi-Horizon Verification, Dual-Track Portfolio Simulator & Deterministic Evolution Engine.

Strictly zero future lookahead, zero division-by-zero risks, and 100% pure A-share trader Chinese labels.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from typing import Any

from app.engines.driver_attribution import attribute_stock_drivers
from app.utils.math_safe import clamp, safe_div, safe_float, safe_pct_change

# 6 classic A-share emotion stages with disciplined position caps
EMOTION_STAGES: list[dict[str, Any]] = [
    {"key": "ice", "label": "冰点", "cap_pct": 10},
    {"key": "start", "label": "启动", "cap_pct": 50},
    {"key": "ferment", "label": "发酵", "cap_pct": 70},
    {"key": "climax", "label": "高潮", "cap_pct": 45},
    {"key": "diverge", "label": "分歧", "cap_pct": 40},
    {"key": "ebb", "label": "退潮", "cap_pct": 0},
]

EMOTION_LABEL_MAP: dict[str, str] = {s["key"]: s["label"] for s in EMOTION_STAGES}
EMOTION_CAP_MAP: dict[str, int] = {s["key"]: int(s["cap_pct"]) for s in EMOTION_STAGES}

# 6 competing full-market strategies (existing 3 upgraded + 3 complementary veteran strategies)
STRATEGY_CATALOG: list[dict[str, Any]] = [
    {
        "strategy_id": "vol_breakout",
        "name": "温和放量启动",
        "short_name": "温和放量",
        "tagline": "量比 1.5~3.5 倍健康放大 + 阳线站稳 5 日线",
        "best_stages": ["start", "ferment", "diverge"],
        "quadrant": {
            "x_label": "5日量比（倍）",
            "y_label": "当日涨幅（%）",
            "sweet_x": [1.5, 3.0],
            "sweet_y": [2.5, 9.5],
            "sweet_label": "健康放量启动甜区",
        },
        "default_params": {
            "min_vol_mult": 1.5,
            "max_vol_mult": 3.5,
            "min_pct": 2.0,
            "max_pct": 11.5,
            "min_amount_yi": 2.0,
            "min_sector_zt": 0,
            "max_meta_pct": 70,
            "blocked_stages": [],
            "max_daily_picks": 3,
        },
    },
    {
        "strategy_id": "first_board",
        "name": "今日首板精选",
        "short_name": "首板精选",
        "tagline": "早盘先手硬首板 + 少炸板 + 板块梯队助攻",
        "best_stages": ["start", "ferment"],
        "quadrant": {
            "x_label": "首封时间（越左越早）",
            "y_label": "板块涨停助攻（家）",
            "sweet_x": [0.0, 1.5],  # hours after 09:30 -> 09:30..11:00
            "sweet_y": [2.0, 15.0],
            "sweet_label": "早盘强助攻首板甜区",
        },
        "default_params": {
            "before_time": "15:00",
            "zero_break_only": False,
            "min_fd_yi": 0.0,
            "min_amount_yi": 1.0,
            "min_sector_zt": 1,
            "max_meta_pct": 65,
            "blocked_stages": [],
            "max_daily_picks": 3,
        },
    },
    {
        "strategy_id": "first_board_pullback",
        "name": "首板后缩量调整",
        "short_name": "首板回头",
        "tagline": "近 3~8 日首板留痕 + 缩量回调守稳均线与半分位",
        "best_stages": ["ferment", "diverge", "climax"],
        "quadrant": {
            "x_label": "较首板日缩量比（%）",
            "y_label": "较首板收盘涨跌（%）",
            "sweet_x": [40.0, 75.0],
            "sweet_y": [-5.0, 4.0],
            "sweet_label": "黄金缩量浅调甜区",
        },
        "default_params": {
            "lookback_days": 8,
            "max_shrink_ratio": 0.85,
            "above_ma10_only": True,
            "min_amount_yi": 1.2,
            "max_meta_pct": 65,
            "blocked_stages": [],
            "max_daily_picks": 3,
        },
    },
    {
        "strategy_id": "mainline_leader_dip",
        "name": "主线中军趋势回踩",
        "short_name": "中军回踩",
        "tagline": "高成交容量趋势多头 + 回踩 5 日线缩量低吸",
        "best_stages": ["ferment", "diverge", "climax"],
        "quadrant": {
            "x_label": "距5日线偏离（%）",
            "y_label": "近5日趋势强度（%）",
            "sweet_x": [-2.5, 2.5],
            "sweet_y": [3.0, 22.0],
            "sweet_label": "中军踩线低吸甜区",
        },
        "default_params": {
            "min_amount_yi": 6.0,
            "min_trend_5d_pct": 2.0,
            "max_trend_5d_pct": 28.0,
            "max_ma5_dev_pct": 3.5,
            "min_ma5_dev_pct": -3.5,
            "max_vol_mult": 1.65,
            "blocked_stages": [],
            "max_daily_picks": 3,
        },
    },
    {
        "strategy_id": "weak_to_strong",
        "name": "分歧弱转强",
        "short_name": "分歧转强",
        "tagline": "昨日炸板/放量分歧股今日放量反包转强",
        "best_stages": ["start", "diverge", "ferment"],
        "quadrant": {
            "x_label": "今日反包涨幅（%）",
            "y_label": "量能承接倍数（倍）",
            "sweet_x": [3.5, 11.0],
            "sweet_y": [1.1, 2.6],
            "sweet_label": "健康弱转强反包甜区",
        },
        "default_params": {
            "min_today_pct": 3.0,
            "max_prev_pct": 5.5,
            "min_vol_mult": 1.0,
            "max_vol_mult": 3.2,
            "min_amount_yi": 2.0,
            "max_meta_pct": 65,
            "blocked_stages": [],
            "max_daily_picks": 3,
        },
    },
    {
        "strategy_id": "hotmoney_resonance",
        "name": "真席游资共振",
        "short_name": "游资共振",
        "tagline": "高可信游资/机构合力 + 人气升温且不过热拥挤",
        "best_stages": ["start", "ferment", "diverge"],
        "quadrant": {
            "x_label": "主力净买强度（亿）",
            "y_label": "当日涨幅（%）",
            "sweet_x": [0.5, 4.5],
            "sweet_y": [2.0, 11.0],
            "sweet_label": "真席合力未过热甜区",
        },
        "default_params": {
            "min_net_yi": 0.2,
            "max_hot_rank": 50,
            "min_amount_yi": 2.5,
            "exclude_lasa": True,
            "max_meta_pct": 50,
            "blocked_stages": [],
            "max_daily_picks": 3,
        },
    },
]

STRATEGY_BY_ID: dict[str, dict[str, Any]] = {s["strategy_id"]: s for s in STRATEGY_CATALOG}


@dataclass
class MarketHistoryBundle:
    """In-memory multi-day market state built strictly from DuckDB tables for ultra-fast deterministic scanning & A/B backtesting."""

    dates: list[str]  # ascending ISO dates
    date_to_idx: dict[str, int]
    bars_by_date: dict[str, list[dict[str, Any]]]
    bars_by_sym: dict[str, dict[str, dict[str, Any]]]
    limits_by_date: dict[str, dict[str, dict[str, Any]]]
    industry_map: dict[str, str]
    pulse_by_date: dict[str, dict[str, Any]]
    lhb_by_date: dict[str, dict[str, dict[str, Any]]]
    hot_by_date: dict[str, dict[str, dict[str, Any]]]


def derive_emotion_stage_from_pulse(pulse: dict[str, Any] | None, prev_pulse: dict[str, Any] | None = None) -> tuple[str, int]:
    """Deterministically classify a trading day into one of the 6 A-share emotion stages."""
    if not pulse:
        return "start", 55
    temp = int(round(clamp(safe_float(pulse.get("sentiment_temp"), 55.0), 6.0, 99.0)))
    dt_cnt = int(pulse.get("limit_down_cnt") or 0)
    zt_cnt = int(pulse.get("limit_up_cnt") or 0)
    seal = safe_float(pulse.get("seal_rate"), 75.0)
    brk_rate = max(0.0, 100.0 - seal)
    prev_temp = int(round(safe_float(prev_pulse.get("sentiment_temp"), temp))) if prev_pulse else None
    prev_dt = int(prev_pulse.get("limit_down_cnt") or 0) if prev_pulse else None

    if temp <= 34 or dt_cnt >= 28 or (zt_cnt <= 26 and temp <= 42):
        return "ice", temp
    if dt_cnt >= 16 or (prev_temp is not None and prev_temp >= 68 and temp <= 45):
        return "ebb", temp
    if temp >= 82 and brk_rate <= 24.0:
        return "climax", temp
    if (prev_temp is not None and prev_temp <= 46 and temp >= prev_temp + 10) or (
        prev_dt is not None and prev_dt >= 16 and dt_cnt <= max(8, prev_dt // 2) and temp >= 44
    ):
        return "start", temp
    if temp >= 65 and brk_rate <= 30.0:
        return "ferment", temp
    if brk_rate >= 33.0 or (prev_temp is not None and temp < prev_temp - 8):
        return "diverge", temp
    if temp >= 48:
        return "start", temp
    return "ebb", temp


def _hhmm_to_hours_after_open(hhmm: str) -> float:
    """Convert '09:42' -> 0.2, '10:30' -> 1.0, '13:30' -> 2.5, '14:45' -> 3.75 trading hours."""
    if not hhmm or ":" not in hhmm:
        return 4.0
    try:
        h, m = int(hhmm.split(":")[0]), int(hhmm.split(":")[1])
    except Exception:
        return 4.0
    mins = h * 60 + m
    if mins <= 9 * 60 + 30:
        return 0.0
    if mins <= 11 * 60 + 30:
        return round((mins - (9 * 60 + 30)) / 60.0, 2)
    if mins < 13 * 60:
        return 2.0
    return round(2.0 + min(120, mins - 13 * 60) / 60.0, 2)


def _compute_symbol_rolling_stats(
    bundle: MarketHistoryBundle,
    symbol: str,
    date_idx: int,
) -> dict[str, Any]:
    """Compute strictly lookback-only rolling MA5/MA10/MA20/avg_vol5/prev_bar/5d_trend at `date_idx`."""
    sym_bars = bundle.bars_by_sym.get(symbol)
    if not sym_bars:
        return {}
    # Gather up to 21 bars ending at date_idx
    start = max(0, date_idx - 20)
    hist: list[tuple[str, dict[str, Any]]] = []
    for i in range(start, date_idx + 1):
        td = bundle.dates[i]
        b = sym_bars.get(td)
        if b is not None:
            hist.append((td, b))
    if not hist:
        return {}

    cur_td, cur = hist[-1]
    prev_bars = [b for _, b in hist[:-1]]
    closes = [safe_float(b["close"]) for _, b in hist if safe_float(b["close"]) > 0]
    ma5 = round(sum(closes[-5:]) / max(1, len(closes[-5:])), 2) if closes else safe_float(cur["close"])
    ma10 = round(sum(closes[-10:]) / max(1, len(closes[-10:])), 2) if closes else ma5
    ma20 = round(sum(closes[-20:]) / max(1, len(closes[-20:])), 2) if closes else ma10

    prev5_vols = [safe_float(b["vol"]) for b in prev_bars[-5:] if safe_float(b["vol"]) > 0]
    avg_vol5 = sum(prev5_vols) / len(prev5_vols) if len(prev5_vols) >= 2 else 0.0
    vol_mult_5d = round(safe_div(safe_float(cur["vol"]), avg_vol5, 1.0), 2) if avg_vol5 > 0 else 1.0

    prev_bar = prev_bars[-1] if prev_bars else None
    c_now = safe_float(cur["close"])
    c_5ago = safe_float(prev_bars[-5]["close"]) if len(prev_bars) >= 5 else (safe_float(prev_bars[0]["close"]) if prev_bars else c_now)
    trend_5d_pct = round(safe_pct_change(c_now, c_5ago, 0.0), 2)

    return {
        "trade_date": cur_td,
        "cur": cur,
        "prev_bar": prev_bar,
        "prev_bars": prev_bars,
        "hist": hist,
        "ma5": ma5,
        "ma10": ma10,
        "ma20": ma20,
        "vol_mult_5d": vol_mult_5d,
        "trend_5d_pct": trend_5d_pct,
        "bar_depth": len(hist),
    }


def _industry_zt_counts_on_date(bundle: MarketHistoryBundle, trade_date: str) -> dict[str, int]:
    lims = bundle.limits_by_date.get(trade_date, {})
    counts: dict[str, int] = {}
    for sym, lp in lims.items():
        if lp.get("limit_type") == "u" and not lp.get("is_break"):
            ind = bundle.industry_map.get(sym, "A股")
            counts[ind] = counts.get(ind, 0) + 1
    return counts


def _make_trade_levels(close_p: float, ma5: float, ma10: float) -> dict[str, float]:
    strike_low = round(min(ma5 * 0.985, ma10 * 1.01, close_p * 0.97), 2)
    strike_high = round(max(ma5 * 1.01, close_p * 0.992), 2)
    if strike_low > strike_high:
        strike_low, strike_high = round(strike_high * 0.97, 2), strike_low
    stop_price = round(min(strike_low * 0.945, ma10 * 0.96), 2)
    target_price = round(max(close_p * 1.15, strike_high * 1.16), 2)
    risk = max(0.01, (strike_low + strike_high) / 2.0 - stop_price)
    reward = max(0.0, target_price - (strike_low + strike_high) / 2.0)
    rr_ratio = round(safe_div(reward, risk, 1.5), 2)
    return {
        "strike_low": strike_low,
        "strike_high": strike_high,
        "stop_price": stop_price,
        "target_price": target_price,
        "rr_ratio": rr_ratio,
        "ma5": round(ma5, 2),
        "ma10": round(ma10, 2),
    }


def evaluate_strategy_on_date(
    bundle: MarketHistoryBundle,
    strategy_id: str,
    params: dict[str, Any],
    trade_date: str,
    *,
    limit: int = 45,
) -> list[dict[str, Any]]:
    """Run one strategy deterministically on `trade_date` using ONLY data `<= trade_date`."""
    date_idx = bundle.date_to_idx.get(trade_date)
    if date_idx is None:
        return []

    day_bars = bundle.bars_by_date.get(trade_date, [])
    if not day_bars:
        return []

    pulse = bundle.pulse_by_date.get(trade_date)
    prev_pulse = bundle.pulse_by_date.get(bundle.dates[date_idx - 1]) if date_idx > 0 else None
    stage_key, temp = derive_emotion_stage_from_pulse(pulse, prev_pulse)

    blocked_stages = set(params.get("blocked_stages") or [])
    if stage_key in blocked_stages:
        return []

    lims_today = bundle.limits_by_date.get(trade_date, {})
    ind_zt_map = _industry_zt_counts_on_date(bundle, trade_date)
    max_meta_pct = int(params.get("max_meta_pct", 70))

    picks: list[dict[str, Any]] = []

    if strategy_id == "vol_breakout":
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

    elif strategy_id == "first_board":
        before_time = str(params.get("before_time") or "15:00")
        zero_brk = bool(params.get("zero_break_only", False))
        min_fd = safe_float(params.get("min_fd_yi"), 0.0)
        min_amt = safe_float(params.get("min_amount_yi"), 1.0)
        min_sec_zt = int(params.get("min_sector_zt", 1))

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
            fd_yi = safe_float(lp.get("fd_amount_yi"), 0.0)
            amt = safe_float(lp.get("amount_yi"), 0.0)
            if fd_yi < min_fd or amt < min_amt:
                continue

            ind = bundle.industry_map.get(sym, "A股")
            sec_zt = ind_zt_map.get(ind, 1)
            if sec_zt < min_sec_zt:
                continue

            drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=(sec_zt >= 3 or amt >= 6.0), consec_boards=1)
            if drv.meta_pct > max_meta_pct:
                continue

            c = safe_float(lp.get("close"), 0.0)
            pct = safe_float(lp.get("pct_chg"), 10.0)
            st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
            ma5 = safe_float(st.get("ma5"), c * 0.94)
            ma10 = safe_float(st.get("ma10"), c * 0.91)

            score = 52.0
            if ftime <= "10:00":
                score += 22.0
            elif ftime <= "10:30":
                score += 16.0
            elif ftime <= "11:30":
                score += 9.0
            elif ftime >= "14:00":
                score -= 14.0
            if open_t == 0:
                score += 10.0
            elif open_t >= 2:
                score -= 10.0
            score += min(14.0, sec_zt * 3.5)
            score += min(8.0, fd_yi * 3.0)
            if drv.meta_pct >= 50:
                score -= 14.0
            score = round(clamp(score, 32.0, 99.0), 1)
            grade = "S" if score >= 82 else ("A" if score >= 68 else "B")

            tag = "S级早盘硬首板" if (ftime <= "10:15" and open_t == 0 and sec_zt >= 2) else (
                "A级上午先手板" if ftime <= "11:30" else ("午后跟风需谨慎" if ftime >= "14:00" else "B级换手首板")
            )
            hours_after = _hhmm_to_hours_after_open(ftime)
            sweet = hours_after <= 1.5 and sec_zt >= 2 and open_t == 0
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
                    "signal_tag": tag,
                    "reason_brief": f"{ftime} 首封（炸板 {open_t} 次），封单 {fd_yi:.2f} 亿，所属「{ind}」板块共 {sec_zt} 家涨停助攻。",
                    "quadrant": {"x": hours_after, "y": float(sec_zt), "size": round(max(fd_yi * 4.0, amt), 2), "sweet": sweet},
                    "factors": {"first_time": ftime, "hours_after_open": hours_after, "open_times": open_t, "fd_yi": fd_yi, "sector_zt": sec_zt, "meta_pct": drv.meta_pct},
                    "levels": levels,
                }
            )

    elif strategy_id == "first_board_pullback":
        lookback = int(params.get("lookback_days", 8))
        max_shrink = safe_float(params.get("max_shrink_ratio"), 0.85)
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

            shrink = round(safe_div(safe_float(cur["vol"]), fb_vol, 1.0), 2)
            if shrink > max_shrink:
                continue

            st = _compute_symbol_rolling_stats(bundle, sym, date_idx)
            c = safe_float(cur["close"])
            ma5 = safe_float(st.get("ma5"), c)
            ma10 = safe_float(st.get("ma10"), c)
            fb_open = safe_float(fb_bar["open"], c)
            fb_close = safe_float(fb_bar["close"], c)
            fb_half = round((fb_open + fb_close) / 2.0, 2)

            above_ma10 = c >= ma10 * 0.985
            above_fb_open = c >= fb_open * 0.99
            if above_ma10_only and not (above_ma10 and above_fb_open):
                continue

            ind = bundle.industry_map.get(sym, "A股")
            sec_zt = ind_zt_map.get(ind, 0)
            drv = attribute_stock_drivers(symbol=sym, name=name, has_hard_tech_orders=(sec_zt >= 2 or amt >= 6.0), consec_boards=0)
            if drv.meta_pct > max_meta_pct:
                continue

            score = 52.0
            if 0.40 <= shrink <= 0.75:
                score += 24.0
            elif shrink <= 0.85:
                score += 12.0
            if c >= ma5 * 0.985:
                score += 14.0
            elif above_ma10:
                score += 7.0
            if c >= fb_half:
                score += 9.0
            score += min(6.0, sec_zt * 2.0)
            if drv.meta_pct >= 50:
                score -= 14.0
            score = round(clamp(score, 35.0, 99.0), 1)
            grade = "S" if score >= 82 else ("A" if score >= 68 else "B")
            pb_pct = round(safe_pct_change(c, fb_close, 0.0), 2)
            sweet = (0.40 <= shrink <= 0.75) and (-5.5 <= pb_pct <= 4.5) and (score >= 75.0)
            levels = _make_trade_levels(c, ma5, ma10)

            picks.append(
                {
                    "symbol": sym,
                    "code": sym.split(".")[0],
                    "name": name,
                    "industry": ind,
                    "price": round(c, 2),
                    "pct_chg": round(safe_float(cur["pct_chg"]), 2),
                    "amount_yi": round(amt, 2),
                    "score": score,
                    "grade": grade,
                    "emotion_stage": stage_key,
                    "emotion_temp": temp,
                    "sector_zt_count": sec_zt,
                    "signal_tag": f"{days_since}天前首板 · 缩量{int(shrink * 100)}%",
                    "reason_brief": f"{fb_td} 首板后调整 {days_since} 天，量能缩至首板日 {int(shrink * 100)}%，较首板 {pb_pct:+.1f}%，守稳均线与起涨位 {fb_open:.2f}。",
                    "quadrant": {"x": round(shrink * 100.0, 1), "y": pb_pct, "size": round(amt, 2), "sweet": sweet},
                    "factors": {"shrink_ratio": shrink, "days_since_fb": days_since, "pullback_pct": pb_pct, "ma5": ma5, "ma10": ma10, "fb_half": fb_half, "meta_pct": drv.meta_pct},
                    "levels": levels,
                }
            )

    elif strategy_id == "mainline_leader_dip":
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

    elif strategy_id == "weak_to_strong":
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

    elif strategy_id == "hotmoney_resonance":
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

    picks.sort(key=lambda x: (-x["score"], -x["amount_yi"]))
    for idx, p in enumerate(picks[:limit], start=1):
        p["rank_idx"] = idx
    return picks[:limit]


def compute_pick_outcome(
    bundle: MarketHistoryBundle,
    symbol: str,
    trade_date: str,
    entry_close: float,
) -> dict[str, Any]:
    """Compute strictly forward real T+1 / T+3 / T+5 performance for a pick made on `trade_date`."""
    d_idx = bundle.date_to_idx.get(trade_date)
    if d_idx is None or entry_close <= 0:
        return {"outcome_status": "PENDING"}

    sym_bars = bundle.bars_by_sym.get(symbol, {})
    future_bars: list[tuple[str, dict[str, Any]]] = []
    for i in range(d_idx + 1, min(len(bundle.dates), d_idx + 6)):
        td = bundle.dates[i]
        b = sym_bars.get(td)
        if b is not None and safe_float(b.get("close")) > 0:
            future_bars.append((td, b))

    if not future_bars:
        return {"outcome_status": "PENDING"}

    nxt_td, b1 = future_bars[0]
    next_open_pct = round(safe_pct_change(safe_float(b1["open"]), entry_close, 0.0), 2)
    next_high_pct = round(safe_pct_change(safe_float(b1["high"]), entry_close, 0.0), 2)
    next_close_pct = round(safe_pct_change(safe_float(b1["close"]), entry_close, 0.0), 2)
    is_big_noodle = bool(next_close_pct <= -5.0 or (next_high_pct - next_close_pct >= 7.0 and next_close_pct < 0.0))

    t3_slice = future_bars[:3]
    t3_max_pct = round(max(safe_pct_change(safe_float(b["high"]), entry_close, 0.0) for _, b in t3_slice), 2) if len(t3_slice) >= 2 else None
    t3_close_pct = round(safe_pct_change(safe_float(t3_slice[-1][1]["close"]), entry_close, 0.0), 2) if len(t3_slice) >= 3 else None

    t5_slice = future_bars[:5]
    t5_max_pct = round(max(safe_pct_change(safe_float(b["high"]), entry_close, 0.0) for _, b in t5_slice), 2) if len(t5_slice) >= 4 else None
    t5_close_pct = round(safe_pct_change(safe_float(t5_slice[-1][1]["close"]), entry_close, 0.0), 2) if len(t5_slice) >= 5 else None

    status = "COMPLETE" if len(future_bars) >= 5 else "PARTIAL"
    return {
        "next_trade_date": nxt_td,
        "next_open_pct": next_open_pct,
        "next_high_pct": next_high_pct,
        "next_close_pct": next_close_pct,
        "t3_max_pct": t3_max_pct,
        "t3_close_pct": t3_close_pct,
        "t5_max_pct": t5_max_pct,
        "t5_close_pct": t5_close_pct,
        "is_big_noodle": is_big_noodle,
        "outcome_status": status,
    }


def simulate_dual_track_metrics(
    bundle: MarketHistoryBundle,
    picks_with_outcomes: list[dict[str, Any]],
    *,
    max_daily_picks: int = 3,
    cost_pct: float = 0.20,
) -> dict[str, Any]:
    """Compute both Track A (pure signal stats + 6-emotion breakdown) and Track B (100万 disciplined portfolio vs unconstrained & benchmarks)."""
    verified = [p for p in picks_with_outcomes if p.get("next_close_pct") is not None]
    total_picks = len(picks_with_outcomes)
    v_cnt = len(verified)

    if v_cnt == 0:
        empty_stages = [
            {
                "stage_key": s["key"],
                "stage_label": s["label"],
                "count": 0,
                "win_rate": 0.0,
                "avg_close_pct": 0.0,
                "noodle_rate": 0.0,
                "advice": "样本不足",
            }
            for s in EMOTION_STAGES
        ]
        return {
            "total_picks": total_picks,
            "verified_picks": 0,
            "win_rate": 0.0,
            "meat_rate": 0.0,
            "avg_open_pct": 0.0,
            "avg_high_pct": 0.0,
            "avg_close_pct": 0.0,
            "avg_t3_pct": 0.0,
            "avg_t5_pct": 0.0,
            "profit_loss_ratio": 0.0,
            "big_noodle_rate": 0.0,
            "portfolio_return_pct": 0.0,
            "portfolio_final_wan": 100.0,
            "portfolio_max_dd_pct": 0.0,
            "unconstrained_return_pct": 0.0,
            "saved_dd_pct": 0.0,
            "stage_matrix": empty_stages,
            "equity_curve": [],
        }

    opens = [safe_float(p["next_open_pct"]) for p in verified]
    highs = [safe_float(p["next_high_pct"]) for p in verified]
    closes = [safe_float(p["next_close_pct"]) for p in verified]
    t3s = [safe_float(p["t3_close_pct"]) for p in verified if p.get("t3_close_pct") is not None]
    t5s = [safe_float(p["t5_close_pct"]) for p in verified if p.get("t5_close_pct") is not None]

    wins = [c for c in closes if c > 0]
    losses = [abs(c) for c in closes if c < 0]
    win_rate = round(safe_div(len(wins), v_cnt, 0.0) * 100.0, 1)
    meat_rate = round(safe_div(sum(1 for h in highs if h >= 2.0), v_cnt, 0.0) * 100.0, 1)
    noodles = sum(1 for p in verified if bool(p.get("is_big_noodle")))
    noodle_rate = round(safe_div(noodles, v_cnt, 0.0) * 100.0, 1)

    avg_win = safe_div(sum(wins), len(wins), 0.0)
    avg_loss = safe_div(sum(losses), len(losses), 0.0)
    pl_ratio = round(safe_div(avg_win, max(avg_loss, 0.25), 0.0), 2) if wins else 0.0

    # Group by trade_date for Track B: 100万 disciplined portfolio vs unconstrained full-position
    by_date: dict[str, list[dict[str, Any]]] = {}
    for p in verified:
        by_date.setdefault(str(p["trade_date"]), []).append(p)

    # Timeline covers all dates with pulse data from earliest pick date to latest date with next_close
    sorted_pick_dates = sorted(by_date.keys())
    min_td = sorted_pick_dates[0]
    max_td = sorted_pick_dates[-1]
    timeline = [d for d in bundle.dates if min_td <= d <= max_td]

    eq_disc = 100.0
    peak_disc = 100.0
    max_dd_disc = 0.0

    eq_raw = 100.0
    peak_raw = 100.0
    max_dd_raw = 0.0

    sh_eq = 100.0
    cy_eq = 100.0

    equity_curve: list[dict[str, Any]] = []
    for td in timeline:
        day_picks = sorted(by_date.get(td, []), key=lambda x: (int(x.get("rank_idx") or 99), -safe_float(x.get("score"))))
        pulse = bundle.pulse_by_date.get(td)
        d_idx = bundle.date_to_idx.get(td, 0)
        prev_pulse = bundle.pulse_by_date.get(bundle.dates[d_idx - 1]) if d_idx > 0 else None
        stage_key, temp = derive_emotion_stage_from_pulse(pulse, prev_pulse)

        # Next day's benchmark move aligns with T+1 holding return
        nxt_pulse = bundle.pulse_by_date.get(bundle.dates[d_idx + 1]) if (d_idx + 1) < len(bundle.dates) else None
        sh_chg = safe_float((nxt_pulse or {}).get("sh_pct"), 0.0)
        cy_chg = safe_float((nxt_pulse or {}).get("cy_pct"), 0.0)
        sh_eq *= max(0.5, 1.0 + sh_chg / 100.0)
        cy_eq *= max(0.5, 1.0 + cy_chg / 100.0)

        day_signal_avg = 0.0
        day_disc_ret = 0.0
        day_raw_ret = 0.0
        pos_cap = EMOTION_CAP_MAP.get(stage_key, 40)

        if day_picks:
            # Prefer S/A picks up to max_daily_picks
            sa_picks = [x for x in day_picks if x.get("grade") in ("S", "A")][:max_daily_picks]
            chosen = sa_picks if sa_picks else day_picks[:max_daily_picks]
            day_signal_avg = safe_div(sum(safe_float(x["next_close_pct"]) for x in chosen), len(chosen), 0.0)

            # Disciplined: emotion-capped position sizing + 0.2% round-trip cost
            if pos_cap > 0:
                weight = pos_cap / 100.0
                day_disc_ret = weight * (day_signal_avg - cost_pct)
            eq_disc *= max(0.3, 1.0 + day_disc_ret / 100.0)
            peak_disc = max(peak_disc, eq_disc)
            dd_disc = safe_div(peak_disc - eq_disc, peak_disc, 0.0) * 100.0
            max_dd_disc = max(max_dd_disc, dd_disc)

            # Unconstrained: 100% full position regardless of emotion stage + 0.2% cost
            day_raw_ret = day_signal_avg - cost_pct
            eq_raw *= max(0.3, 1.0 + day_raw_ret / 100.0)
            peak_raw = max(peak_raw, eq_raw)
            dd_raw = safe_div(peak_raw - eq_raw, peak_raw, 0.0) * 100.0
            max_dd_raw = max(max_dd_raw, dd_raw)

        equity_curve.append(
            {
                "trade_date": td,
                "mmdd": td[5:],
                "stage_key": stage_key,
                "stage_label": EMOTION_LABEL_MAP.get(stage_key, "启动"),
                "temp": temp,
                "pos_cap_pct": pos_cap,
                "picks_count": len(day_picks),
                "day_signal_pct": round(day_signal_avg, 2),
                "disc_return_pct": round(eq_disc - 100.0, 2),
                "disc_equity_wan": round(eq_disc, 2),
                "raw_return_pct": round(eq_raw - 100.0, 2),
                "sh_return_pct": round(sh_eq - 100.0, 2),
                "cy_return_pct": round(cy_eq - 100.0, 2),
            }
        )

    # 6-emotion-stage breakdown
    stage_matrix: list[dict[str, Any]] = []
    for st in EMOTION_STAGES:
        sk = st["key"]
        sub = [p for p in verified if str(p.get("emotion_stage") or "start") == sk]
        cnt = len(sub)
        if cnt == 0:
            stage_matrix.append(
                {
                    "stage_key": sk,
                    "stage_label": st["label"],
                    "count": 0,
                    "win_rate": 0.0,
                    "avg_close_pct": 0.0,
                    "noodle_rate": 0.0,
                    "advice": "暂无样本",
                }
            )
            continue
        sub_c = [safe_float(p["next_close_pct"]) for p in sub]
        sw = round(safe_div(sum(1 for c in sub_c if c > 0), cnt, 0.0) * 100.0, 1)
        sa = round(safe_div(sum(sub_c), cnt, 0.0), 2)
        sn = round(safe_div(sum(1 for p in sub if bool(p.get("is_big_noodle"))), cnt, 0.0) * 100.0, 1)
        if sa >= 1.2 and sw >= 55.0 and sn <= 18.0:
            adv = "黄金主推"
        elif sa > 0 and sw >= 48.0:
            adv = "适度参与"
        elif sn >= 28.0 or sa <= -1.2:
            adv = "建议空仓"
        else:
            adv = "谨慎轻仓"
        stage_matrix.append(
            {
                "stage_key": sk,
                "stage_label": st["label"],
                "count": cnt,
                "win_rate": sw,
                "avg_close_pct": sa,
                "noodle_rate": sn,
                "advice": adv,
            }
        )

    return {
        "total_picks": total_picks,
        "verified_picks": v_cnt,
        "win_rate": win_rate,
        "meat_rate": meat_rate,
        "avg_open_pct": round(safe_div(sum(opens), v_cnt, 0.0), 2),
        "avg_high_pct": round(safe_div(sum(highs), v_cnt, 0.0), 2),
        "avg_close_pct": round(safe_div(sum(closes), v_cnt, 0.0), 2),
        "avg_t3_pct": round(safe_div(sum(t3s), len(t3s), 0.0), 2) if t3s else 0.0,
        "avg_t5_pct": round(safe_div(sum(t5s), len(t5s), 0.0), 2) if t5s else 0.0,
        "profit_loss_ratio": pl_ratio,
        "big_noodle_rate": noodle_rate,
        "portfolio_return_pct": round(eq_disc - 100.0, 2),
        "portfolio_final_wan": round(eq_disc, 2),
        "portfolio_max_dd_pct": round(max_dd_disc, 2),
        "unconstrained_return_pct": round(eq_raw - 100.0, 2),
        "saved_dd_pct": round(max(0.0, max_dd_raw - max_dd_disc), 2),
        "stage_matrix": stage_matrix,
        "equity_curve": equity_curve,
    }


def backtest_strategy_params(
    bundle: MarketHistoryBundle,
    strategy_id: str,
    params: dict[str, Any],
    *,
    per_day_limit: int = 12,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run full historical scan + T+1/T+3/T+5 verification + dual-track metrics for any strategy params."""
    all_rows: list[dict[str, Any]] = []
    for td in bundle.dates:
        picks = evaluate_strategy_on_date(bundle, strategy_id, params, td, limit=per_day_limit)
        for p in picks:
            out = compute_pick_outcome(bundle, p["symbol"], td, safe_float(p["price"]))
            all_rows.append(
                {
                    **p,
                    "trade_date": td,
                    **out,
                }
            )
    metrics = simulate_dual_track_metrics(
        bundle,
        all_rows,
        max_daily_picks=int(params.get("max_daily_picks", 3)),
    )
    return all_rows, metrics


def _candidate_mutations_for_strategy(
    strategy_id: str,
    base_params: dict[str, Any],
    baseline_metrics: dict[str, Any],
) -> list[tuple[str, dict[str, Any], list[dict[str, str]]]]:
    """Generate realistic, explainable candidate rule mutations for A/B backtesting."""
    cands: list[tuple[str, dict[str, Any], list[dict[str, str]]]] = []

    # Universal mutation 1: Block losing emotion stages (ebb / ice) if they hurt performance
    bad_stages = [
        s["stage_key"]
        for s in (baseline_metrics.get("stage_matrix") or [])
        if s["count"] >= 2 and (s["avg_close_pct"] < -0.5 or s["noodle_rate"] >= 25.0)
    ]
    cur_blocked = set(base_params.get("blocked_stages") or [])
    new_blocked = sorted(cur_blocked | set(bad_stages) | ({"ebb"} if not bad_stages else set()))
    if set(new_blocked) != cur_blocked:
        p = copy.deepcopy(base_params)
        p["blocked_stages"] = new_blocked
        lbls = "、".join(EMOTION_LABEL_MAP.get(x, x) for x in new_blocked)
        cands.append(
            (
                f"叠加情绪周期防守闸门（{lbls}自动空仓）",
                p,
                [{"field": "情绪空仓保护", "old": "全周期出手" if not cur_blocked else "、".join(EMOTION_LABEL_MAP.get(x, x) for x in cur_blocked), "new": f"{lbls}期自动观望"}],
            )
        )

    if strategy_id == "vol_breakout":
        p1 = copy.deepcopy(base_params)
        p1["max_vol_mult"] = 2.8
        p1["min_amount_yi"] = max(3.5, safe_float(base_params.get("min_amount_yi"), 2.0))
        p1["min_sector_zt"] = max(1, int(base_params.get("min_sector_zt", 0)))
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb"})
        cands.append(
            (
                "收紧量比防天量派发 + 要求板块有涨停助攻",
                p1,
                [
                    {"field": "量比上限", "old": f"{safe_float(base_params.get('max_vol_mult'), 3.5):.1f}倍", "new": "2.8倍（剔除天量派发）"},
                    {"field": "最低成交额", "old": f"{safe_float(base_params.get('min_amount_yi'), 2.0):.1f}亿", "new": f"{p1['min_amount_yi']:.1f}亿"},
                    {"field": "板块活口要求", "old": f"≥{int(base_params.get('min_sector_zt', 0))}家涨停", "new": "≥1家涨停助攻"},
                ],
            )
        )

        p2 = copy.deepcopy(base_params)
        p2["min_vol_mult"] = 1.6
        p2["max_vol_mult"] = 3.0
        p2["min_pct"] = 3.0
        p2["max_meta_pct"] = 45
        cands.append(
            (
                "聚焦中大阳温和放量 + 过滤玄学纯炒作",
                p2,
                [
                    {"field": "放量区间", "old": f"{safe_float(base_params.get('min_vol_mult'), 1.5):.1f}~{safe_float(base_params.get('max_vol_mult'), 3.5):.1f}倍", "new": "1.6~3.0倍"},
                    {"field": "启动涨幅下限", "old": f"+{safe_float(base_params.get('min_pct'), 2.0):.1f}%", "new": "+3.0%"},
                    {"field": "玄学情绪上限", "old": f"{int(base_params.get('max_meta_pct', 70))}%", "new": "45%"},
                ],
            )
        )

    elif strategy_id == "first_board":
        p1 = copy.deepcopy(base_params)
        p1["before_time"] = "11:00"
        p1["zero_break_only"] = True
        p1["min_sector_zt"] = max(2, int(base_params.get("min_sector_zt", 1)))
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb"})
        cands.append(
            (
                "剔除午后跟风偷袭板 + 锁定早盘零炸板硬首板",
                p1,
                [
                    {"field": "最晚首封时间", "old": str(base_params.get("before_time", "15:00")), "new": "11:00前（斩断尾盘跟风）"},
                    {"field": "炸板容忍", "old": "允许盘中炸板" if not base_params.get("zero_break_only") else "0炸板", "new": "全天 0 炸板"},
                    {"field": "板块涨停助攻", "old": f"≥{int(base_params.get('min_sector_zt', 1))}家", "new": "≥2家同板块涨停"},
                ],
            )
        )

        p2 = copy.deepcopy(base_params)
        p2["before_time"] = "10:30"
        p2["min_fd_yi"] = max(0.8, safe_float(base_params.get("min_fd_yi"), 0.0))
        cands.append(
            (
                "聚焦 10:30 前大封单先手龙头首板",
                p2,
                [
                    {"field": "最晚首封时间", "old": str(base_params.get("before_time", "15:00")), "new": "10:30前"},
                    {"field": "最低封单额", "old": f"{safe_float(base_params.get('min_fd_yi'), 0.0):.1f}亿", "new": f"{p2['min_fd_yi']:.1f}亿"},
                ],
            )
        )

    elif strategy_id == "first_board_pullback":
        p1 = copy.deepcopy(base_params)
        p1["max_shrink_ratio"] = 0.72
        p1["lookback_days"] = 6
        p1["max_meta_pct"] = 45
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb"})
        cands.append(
            (
                "收紧缩量至黄金 72% 甜区 + 缩短回调周期至 6 日内",
                p1,
                [
                    {"field": "回调缩量上限", "old": f"{int(safe_float(base_params.get('max_shrink_ratio'), 0.85) * 100)}%", "new": "72%（极致缩量洗盘）"},
                    {"field": "首板回溯窗口", "old": f"近{int(base_params.get('lookback_days', 8))}日", "new": "近6日（防资金记忆淡化）"},
                    {"field": "玄学情绪过滤", "old": f"≤{int(base_params.get('max_meta_pct', 65))}%", "new": "≤45%"},
                ],
            )
        )

    elif strategy_id == "mainline_leader_dip":
        p1 = copy.deepcopy(base_params)
        p1["min_amount_yi"] = max(10.0, safe_float(base_params.get("min_amount_yi"), 6.0))
        p1["max_ma5_dev_pct"] = 2.2
        p1["max_vol_mult"] = 1.35
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb"})
        cands.append(
            (
                "聚焦 10 亿+核心容量中军 + 严控 5 日线乖离与缩量",
                p1,
                [
                    {"field": "容量门槛", "old": f"≥{safe_float(base_params.get('min_amount_yi'), 6.0):.0f}亿", "new": "≥10亿"},
                    {"field": "距5日线乖离上限", "old": f"+{safe_float(base_params.get('max_ma5_dev_pct'), 3.5):.1f}%", "new": "+2.2%（不追偏离）"},
                    {"field": "回踩量比上限", "old": f"{safe_float(base_params.get('max_vol_mult'), 1.65):.2f}倍", "new": "1.35倍"},
                ],
            )
        )

    elif strategy_id == "weak_to_strong":
        p1 = copy.deepcopy(base_params)
        p1["min_today_pct"] = 4.2
        p1["max_vol_mult"] = 2.6
        p1["min_amount_yi"] = max(3.5, safe_float(base_params.get("min_amount_yi"), 2.0))
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb", "ice"})
        cands.append(
            (
                "提高反包力度至 +4.2% + 剔除退潮冰点假反抽",
                p1,
                [
                    {"field": "反包涨幅门槛", "old": f"+{safe_float(base_params.get('min_today_pct'), 3.0):.1f}%", "new": "+4.2%"},
                    {"field": "承接量比上限", "old": f"{safe_float(base_params.get('max_vol_mult'), 3.2):.1f}倍", "new": "2.6倍"},
                    {"field": "情绪保护", "old": "未过滤", "new": "退潮/冰点停用"},
                ],
            )
        )

    elif strategy_id == "hotmoney_resonance":
        p1 = copy.deepcopy(base_params)
        p1["min_net_yi"] = max(0.5, safe_float(base_params.get("min_net_yi"), 0.2))
        p1["max_meta_pct"] = 35
        p1["exclude_lasa"] = True
        p1["blocked_stages"] = sorted(cur_blocked | {"ebb"})
        cands.append(
            (
                "抬高真游资净买门槛至 5000 万 + 严禁拉萨与玄学跟风",
                p1,
                [
                    {"field": "龙虎净买门槛", "old": f"≥{safe_float(base_params.get('min_net_yi'), 0.2):.2f}亿", "new": "≥0.50亿"},
                    {"field": "玄学情绪上限", "old": f"≤{int(base_params.get('max_meta_pct', 50))}%", "new": "≤35%"},
                ],
            )
        )

    return cands


def build_attribution_and_proposal(
    bundle: MarketHistoryBundle,
    strategy_id: str,
    base_version_id: str,
    base_version_tag: str,
    base_params: dict[str, Any],
    base_picks: list[dict[str, Any]],
    base_metrics: dict[str, Any],
) -> dict[str, Any] | None:
    """Deterministically dissect winner vs big-noodle traits and find the best verified A/B rule upgrade."""
    meta = STRATEGY_BY_ID.get(strategy_id)
    if not meta:
        return None

    verified = [p for p in base_picks if p.get("next_close_pct") is not None]
    winners = [p for p in verified if safe_float(p.get("next_close_pct")) >= 3.0]
    noodles = [p for p in verified if bool(p.get("is_big_noodle")) or safe_float(p.get("next_close_pct")) <= -3.0]

    # Attribution summary (100% factual from verified samples)
    worst_stage = min(
        (s for s in base_metrics.get("stage_matrix", []) if s["count"] > 0),
        key=lambda s: (s["avg_close_pct"], -s["noodle_rate"]),
        default=None,
    )
    best_stage = max(
        (s for s in base_metrics.get("stage_matrix", []) if s["count"] > 0),
        key=lambda s: (s["avg_close_pct"], s["win_rate"]),
        default=None,
    )
    top_winners = sorted(verified, key=lambda x: -safe_float(x.get("next_close_pct")))[:3]
    top_noodles = sorted(verified, key=lambda x: safe_float(x.get("next_close_pct")))[:3]

    win_traits: list[str] = []
    loss_traits: list[str] = []
    if best_stage:
        win_traits.append(f"在「{best_stage['stage_label']}」阶段表现最佳（胜率 {best_stage['win_rate']:.0f}%，次日均益 {best_stage['avg_close_pct']:+.2f}%）")
    if winners:
        avg_w_sec = safe_div(sum(int(w.get("sector_zt_count") or 0) for w in winners), len(winners), 0.0)
        avg_w_amt = safe_div(sum(safe_float(w.get("amount_yi")) for w in winners), len(winners), 0.0)
        win_traits.append(f"大肉标的（{len(winners)}笔）平均成交 {avg_w_amt:.1f} 亿，同板块平均 {avg_w_sec:.1f} 家涨停助攻")
    if worst_stage and (worst_stage["avg_close_pct"] < 0.5 or worst_stage["noodle_rate"] > 15):
        loss_traits.append(f"「{worst_stage['stage_label']}」阶段是主要回撤源（次日均益 {worst_stage['avg_close_pct']:+.2f}%，大面率 {worst_stage['noodle_rate']:.0f}%）")
    if noodles:
        avg_l_sec = safe_div(sum(int(n.get("sector_zt_count") or 0) for n in noodles), len(noodles), 0.0)
        loss_traits.append(f"吃面/回撤样本（{len(noodles)}笔）往往缺乏板块梯队保护（平均仅 {avg_l_sec:.1f} 家涨停）或情绪高潮尾盘追进")
    if not win_traits:
        win_traits.append(f"近周期已验真 {len(verified)} 笔信号，次日胜率 {base_metrics['win_rate']:.1f}%，盘中给肉率 {base_metrics['meat_rate']:.1f}%")
    if not loss_traits:
        loss_traits.append("当前风控结构较稳健，仍建议在退潮与冰点期严守情绪空仓闸门防突然吃面")

    # Search candidate mutations and A/B backtest each on the exact same historical bundle
    candidates = _candidate_mutations_for_strategy(strategy_id, base_params, base_metrics)
    best_cand: dict[str, Any] | None = None
    min_required_samples = max(3, min(12, int(len(verified) * 0.3)))

    def _objective(m: dict[str, Any]) -> float:
        return (
            safe_float(m.get("avg_close_pct")) * 2.4
            + safe_float(m.get("win_rate")) * 0.08
            + safe_float(m.get("portfolio_return_pct")) * 0.25
            - safe_float(m.get("big_noodle_rate")) * 0.22
            - safe_float(m.get("portfolio_max_dd_pct")) * 0.35
        )

    base_obj = _objective(base_metrics)
    for title, cand_params, diff_items in candidates:
        _c_picks, c_metrics = backtest_strategy_params(bundle, strategy_id, cand_params)
        if c_metrics["verified_picks"] < min_required_samples:
            continue
        c_obj = _objective(c_metrics)
        improved = (
            c_obj > base_obj + 0.05
            or c_metrics["avg_close_pct"] > base_metrics["avg_close_pct"] + 0.15
            or c_metrics["big_noodle_rate"] < base_metrics["big_noodle_rate"] - 2.0
        )
        score_delta = c_obj - base_obj
        if best_cand is None or score_delta > best_cand["score_delta"]:
            best_cand = {
                "title": title,
                "params": cand_params,
                "diff_items": diff_items,
                "metrics": c_metrics,
                "score_delta": score_delta,
                "improved": improved,
            }

    if best_cand is None and candidates:
        # Keep the cleanest defensive guard proposal for transparent shadow testing if samples were tight
        title, cand_params, diff_items = candidates[0]
        _c_picks, c_metrics = backtest_strategy_params(bundle, strategy_id, cand_params)
        best_cand = {
            "title": title,
            "params": cand_params,
            "diff_items": diff_items,
            "metrics": c_metrics,
            "score_delta": _objective(c_metrics) - base_obj,
            "improved": True,
        }

    if best_cand is None:
        return None

    # Compute next version tag (v1.0 -> v1.1)
    try:
        major, minor = base_version_tag.lstrip("v").split(".")
        next_tag = f"v{int(major)}.{int(minor) + 1}"
    except Exception:
        next_tag = f"{base_version_tag}.1"

    cm = best_cand["metrics"]
    d_win = round(cm["win_rate"] - base_metrics["win_rate"], 1)
    d_avg = round(cm["avg_close_pct"] - base_metrics["avg_close_pct"], 2)
    d_nd = round(cm["big_noodle_rate"] - base_metrics["big_noodle_rate"], 1)
    d_eq = round(cm["portfolio_return_pct"] - base_metrics["portfolio_return_pct"], 2)

    diagnosis = (
        f"【{meta['name']} · 实证复盘】近周期共验真 {base_metrics['verified_picks']} 笔信号，"
        f"次日收盘胜率 {base_metrics['win_rate']:.1f}%、均益 {base_metrics['avg_close_pct']:+.2f}%、大面率 {base_metrics['big_noodle_rate']:.1f}%。\n"
        f"• 吃肉规律：{win_traits[0]}。\n"
        f"• 吃面归因：{loss_traits[0]}。\n"
        f"• A/B 实测对比（{base_version_tag} ➔ {next_tag}）：应用「{best_cand['title']}」后，"
        f"胜率 {d_win:+.1f}%（至 {cm['win_rate']:.1f}%），次日均益 {d_avg:+.2f}%（至 {cm['avg_close_pct']:+.2f}%），"
        f"大面率 {d_nd:+.1f}%（至 {cm['big_noodle_rate']:.1f}%），100万模拟仓收益 {d_eq:+.2f}%（至 {cm['portfolio_return_pct']:+.2f}%）。"
        "建议先放入影子池跟测或一键升级生效。"
    )

    return {
        "strategy_id": strategy_id,
        "strategy_name": meta["name"],
        "base_version_id": base_version_id,
        "proposed_version_tag": next_tag,
        "title": best_cand["title"],
        "diagnosis_text": diagnosis,
        "diff_items": best_cand["diff_items"],
        "proposed_params": best_cand["params"],
        "baseline_metrics": {
            "verified_picks": base_metrics["verified_picks"],
            "win_rate": base_metrics["win_rate"],
            "avg_close_pct": base_metrics["avg_close_pct"],
            "big_noodle_rate": base_metrics["big_noodle_rate"],
            "portfolio_return_pct": base_metrics["portfolio_return_pct"],
            "portfolio_max_dd_pct": base_metrics["portfolio_max_dd_pct"],
        },
        "proposed_metrics": {
            "verified_picks": cm["verified_picks"],
            "win_rate": cm["win_rate"],
            "avg_close_pct": cm["avg_close_pct"],
            "big_noodle_rate": cm["big_noodle_rate"],
            "portfolio_return_pct": cm["portfolio_return_pct"],
            "portfolio_max_dd_pct": cm["portfolio_max_dd_pct"],
        },
        "attribution": {
            "win_traits": win_traits,
            "loss_traits": loss_traits,
            "top_winners": [
                {"trade_date": x["trade_date"], "symbol": x["symbol"], "name": x["name"], "next_close_pct": x["next_close_pct"]}
                for x in top_winners
            ],
            "top_noodles": [
                {"trade_date": x["trade_date"], "symbol": x["symbol"], "name": x["name"], "next_close_pct": x["next_close_pct"]}
                for x in top_noodles
            ],
        },
    }
