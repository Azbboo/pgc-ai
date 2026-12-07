"""PGC-AI v7.0 6-Strategy Full-Market Arena, Multi-Horizon Verification, Dual-Track Portfolio Simulator & Deterministic Evolution Engine.

Strictly zero future lookahead, zero division-by-zero risks, and 100% pure A-share trader Chinese labels.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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
    {
        "strategy_id": "broken_board_rebound",
        "name": "断板红开反包",
        "short_name": "断板红开",
        "tagline": "昨断板/炸板红盘 + 今竞价红开 +1.5%~+8.5% 避开一字坑",
        "best_stages": ["start", "ferment", "diverge"],
        "quadrant": {
            "x_label": "次日开盘红开幅度（%）",
            "y_label": "断板日收盘涨跌（%）",
            "sweet_x": [2.0, 8.2],
            "sweet_y": [0.0, 8.0],
            "sweet_label": "黄金红开弱转强甜区",
        },
        "default_params": {
            "min_open_pct": 1.5,
            "max_open_pct": 8.5,
            "min_break_day_pct": -3.0,
            "min_pre_boards": 1,
            "min_amount_yi": 1.8,
            "max_meta_pct": 65,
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




@dataclass
class EvalContext:
    bundle: MarketHistoryBundle
    params: dict[str, Any]
    trade_date: str
    date_idx: int
    day_bars: list[dict[str, Any]]
    stage_key: str
    temp: int
    lims_today: dict[str, dict[str, Any]]
    ind_zt_map: dict[str, int]
    max_meta_pct: int
