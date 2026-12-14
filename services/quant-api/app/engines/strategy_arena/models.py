"""PGC-AI v7.0 6-Strategy Full-Market Arena, Multi-Horizon Verification, Dual-Track Portfolio Simulator & Deterministic Evolution Engine.

Strictly zero future lookahead, zero division-by-zero risks, and 100% pure A-share trader Chinese labels.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.domains.market.emotion_cycle import (
    EMOTION_CAP_MAP as EMOTION_CAP_MAP,
)
from app.domains.market.emotion_cycle import (
    EMOTION_LABEL_MAP as EMOTION_LABEL_MAP,
)
from app.domains.market.emotion_cycle import (
    EMOTION_STAGES as EMOTION_STAGES,
)
from app.domains.market.pulse_fields import observed
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

AUCTION_STRATEGY_IDS: frozenset[str] = frozenset(
    {"r08_weak_to_strong", "auction_hunter", "r03_leader_relay", "r09_anti_nuke"}
)


def is_excluded_new_or_st_stock(name: str) -> bool:
    """Exclude ST/delisting names and first-5-day unlimited IPO names (Nxxx / Cxxx)."""
    s = str(name or "").strip()
    if not s:
        return False
    u = s.upper()
    if "ST" in u or "退" in s:
        return True
    # A-share IPO naming convention: Day-1 prefix 'N' + CJK, Days 2-5 prefix 'C' + CJK
    return len(s) >= 2 and u[0] in ("N", "C") and "\u4e00" <= s[1] <= "\u9fff"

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
        "tagline": "盘中实时追踪 · 剔除一字板与薄封，结合封成比与板块炸板率防炸板吃面",
        "best_stages": ["start", "ferment"],
        "quadrant": {
            "x_label": "首封时间（越左越早）",
            "y_label": "板块涨停助攻（家）",
            "sweet_x": [0.0, 1.5],  # hours after 09:30 -> 09:30..11:00
            "sweet_y": [2.0, 15.0],
            "sweet_label": "早盘可买换手强首板甜区",
        },
        "default_params": {
            "before_time": "13:30",
            "zero_break_only": False,
            "max_open_times": 1,
            "exclude_yizi": True,
            "max_open_pct": 6.5,
            "require_above_ma20": True,
            "max_pre_10d_pct": 20.0,
            "min_fd_yi": 0.0,
            "min_fd_ratio": 0.03,
            "max_market_break_rate": 50.0,
            "min_amount_yi": 3.0,
            "min_sector_zt": 2,
            "max_meta_pct": 60,
            "blocked_stages": ["ebb"],
            "max_daily_picks": 3,
        },
    },
    {
        "strategy_id": "first_board_pullback",
        "name": "首板后缩量调整",
        "short_name": "首板回头",
        "tagline": "低位换手首板后 2~3 日极致缩量浅调 + 守稳均线与起涨位",
        "best_stages": ["start", "ferment", "climax"],
        "quadrant": {
            "x_label": "较首板日缩量比（%）",
            "y_label": "较首板收盘涨跌（%）",
            "sweet_x": [35.0, 55.0],
            "sweet_y": [-4.0, 2.5],
            "sweet_label": "黄金极致缩量浅调甜区",
        },
        "is_observation_demoted": True,
        "observation_warning": "近一年量化环境下历史回测呈负期望，已退居观察位，建议优先关注主线分歧弱转强与竞价战法",
        "default_params": {
            "lookback_days": 3,
            "min_shrink_ratio": 0.30,
            "max_shrink_ratio": 0.60,
            "min_pct_chg": -3.5,
            "max_pct_chg": 0.5,
            "min_pullback_pct": -4.0,
            "max_pullback_pct": 2.5,
            "max_lower_shadow_pct": 2.0,
            "max_pre_fb_10d_pct": 15.0,
            "exclude_yizi_fb": True,
            "require_above_ma20": True,
            "above_ma10_only": True,
            "min_amount_yi": 1.5,
            "max_meta_pct": 60,
            "blocked_stages": ["ebb", "diverge"],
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
        "tagline": "2板+或强主线断板 + 次日温和红开 +1.2%~+5.5% 避高开一致与异动红线",
        "best_stages": ["start", "ferment"],
        "quadrant": {
            "x_label": "次日开盘红开幅度（%）",
            "y_label": "断板日收盘涨跌（%）",
            "sweet_x": [1.5, 4.5],
            "sweet_y": [-2.0, 6.0],
            "sweet_label": "温和红开弱转强甜区",
        },
        "default_params": {
            "min_open_pct": 1.2,
            "max_open_pct": 5.5,
            "min_break_day_pct": -4.0,
            "min_pre_boards": 1,
            "min_1b_sector_zt": 2,
            "min_1b_amount_yi": 4.0,
            "max_gain_10d_pct": 75.0,
            "min_amount_yi": 1.8,
            "max_meta_pct": 60,
                "blocked_stages": ["ebb", "ice", "diverge"],
                "max_daily_picks": 3,
            },
        },
    {
        "strategy_id": "r08_weak_to_strong",
        "name": "主线分歧弱转强",
        "short_name": "分歧弱转强",
        "tagline": "昨日主线分歧炸板或巨震回踩今日竞价放量高开弱转强",
        "best_stages": ["start", "ferment", "diverge", "climax"],
        "quadrant": {
            "x_label": "竞价占昨量比（%）",
            "y_label": "竞价涨幅（%）",
            "sweet_x": [4.0, 12.0],
            "sweet_y": [1.0, 4.5],
            "sweet_label": "弱转强黄金抢筹甜区",
        },
        "default_params": {
            "min_sector_score": 14,
            "min_auc_amt_yi": 0.3,
            "min_pv_pct": 4.0,
            "max_daily_picks": 3,
        },
    },
    {
        "strategy_id": "auction_hunter",
        "name": "竞价猎手抢筹",
        "short_name": "竞价抢筹",
        "tagline": "主线题材强度共振 + 倒U甜区红开 + 量能封单综合打分",
        "best_stages": ["start", "ferment", "diverge", "climax"],
        "quadrant": {
            "x_label": "竞价量比（倍）",
            "y_label": "竞价涨幅（%）",
            "sweet_x": [2.0, 6.0],
            "sweet_y": [2.0, 5.5],
            "sweet_label": "主线温和红开抢筹区",
        },
        "default_params": {
            "min_hunter_score": 64,
            "min_auc_amt_yi": 0.15,
            "max_daily_picks": 3,
        },
    },
    {
        "strategy_id": "r03_leader_relay",
        "name": "主线龙头温和接力",
        "short_name": "龙头接力",
        "tagline": "2至4板主线连板龙头非过热温和红开量能确认接力",
        "best_stages": ["start", "ferment", "diverge"],
        "quadrant": {
            "x_label": "竞价占昨量比（%）",
            "y_label": "竞价涨幅（%）",
            "sweet_x": [3.0, 10.0],
            "sweet_y": [1.0, 4.5],
            "sweet_label": "连板龙头温和换手区",
        },
        "default_params": {
            "min_boards": 2,
            "max_boards": 4,
            "min_pv_pct": 3.0,
            "max_daily_picks": 3,
        },
    },
    {
        "strategy_id": "r09_anti_nuke",
        "name": "断板低开防核反抽",
        "short_name": "低开反抽",
        "tagline": "非熊市高胜率主线断板次日恐慌低开且承接放量博弈修复",
        "best_stages": ["start", "ferment", "climax"],
        "quadrant": {
            "x_label": "竞价占昨量比（%）",
            "y_label": "竞价跌幅（%）",
            "sweet_x": [1.8, 8.0],
            "sweet_y": [-6.5, -1.8],
            "sweet_label": "主线承接反抽甜区",
        },
        "default_params": {
            "min_auc_amt_yi": 0.2,
            "min_pv_pct": 1.5,
            "max_daily_picks": 3,
        },
    },
    # ADR-007 Trend-Rotation Track (4 swing/rotation strategies, exempt from short-term ebb blanket veto)
    {
        "strategy_id": "sector_resonance_trend",
        "strategy_track": "TREND_ROTATION",
        "name": "板块共振·趋势启动",
        "short_name": "板块趋势",
        "tagline": "潜伏起势/主线发酵板块 + 站稳20/60日均线 + 20日超额与温和放量启动",
        "best_stages": ["start", "ferment", "diverge", "ebb", "ice"],
        "quadrant": {
            "x_label": "5日量比（倍）",
            "y_label": "20日相对超额（%）",
            "sweet_x": [1.3, 2.6],
            "sweet_y": [4.0, 28.0],
            "sweet_label": "主线共振温和放量启动区",
        },
        "default_params": {
            "min_amount_yi": 2.0,
            "min_vol_mult": 1.2,
            "max_vol_mult": 3.2,
            "min_rs_20d": 2.0,
            "max_turnover_pct": 18.0,
            "blocked_stages": [],
            "max_daily_picks": 3,
        },
    },
    {
        "strategy_id": "inst_vcp_breakout",
        "strategy_track": "TREND_ROTATION",
        "name": "机构吸筹·缩量收敛突破",
        "short_name": "收敛突破",
        "tagline": "近5日振幅较前期逐级收敛贴近60日箱体上沿 + 实体放量阳线有效突破",
        "best_stages": ["start", "ferment", "diverge", "climax"],
        "quadrant": {
            "x_label": "突破量比（倍）",
            "y_label": "阳线实体收盘位（%）",
            "sweet_x": [1.3, 3.0],
            "sweet_y": [75.0, 100.0],
            "sweet_label": "缩量收敛真突破甜区",
        },
        "default_params": {
            "min_amount_yi": 3.0,
            "min_vol_mult": 1.3,
            "min_high60_ratio": 0.88,
            "min_close_pos": 0.65,
            "max_atr_pct": 6.5,
            "blocked_stages": [],
            "max_daily_picks": 3,
        },
    },
    {
        "strategy_id": "trend_core_dip_v2",
        "strategy_track": "TREND_ROTATION",
        "name": "趋势中军·均线低吸",
        "short_name": "趋势低吸",
        "tagline": "大市值或高容量多头趋势中军 + 缩量回踩10/20日均线支撑带低吸",
        "best_stages": ["start", "ferment", "diverge", "ebb"],
        "quadrant": {
            "x_label": "距20日线偏离（%）",
            "y_label": "近20日趋势涨幅（%）",
            "sweet_x": [-1.5, 2.5],
            "sweet_y": [4.0, 26.0],
            "sweet_label": "中军回踩均线低吸甜区",
        },
        "default_params": {
            "min_circ_mv_yi": 80.0,
            "min_amount_yi": 5.0,
            "max_vol_mult": 1.35,
            "max_ma20_dev_pct": 4.5,
            "blocked_stages": [],
            "max_daily_picks": 3,
        },
    },
    {
        "strategy_id": "consumer_dividend_rotation",
        "strategy_track": "TREND_ROTATION",
        "name": "消费红利·景气防御轮动",
        "short_name": "消费红利",
        "tagline": "大消费与红利防御主线 + 低估值/高股息/景气锚 + 弱市分歧日逆势超额轮动",
        "best_stages": ["ebb", "ice", "diverge", "start", "ferment"],
        "quadrant": {
            "x_label": "当日逆势超额（%）",
            "y_label": "近5日趋势涨幅（%）",
            "sweet_x": [1.5, 8.0],
            "sweet_y": [2.0, 18.0],
            "sweet_label": "高低切换逆势抗跌轮动区",
        },
        "default_params": {
            "min_amount_yi": 1.5,
            "min_rs_1d": 0.8,
            "min_dv_ratio": 2.0,
            "max_pe_ttm": 35.0,
            "blocked_stages": [],
            "max_daily_picks": 3,
        },
    },
]

STRATEGY_BY_ID: dict[str, dict[str, Any]] = {s["strategy_id"]: s for s in STRATEGY_CATALOG}


def get_strategy_track(strategy_id: str | None) -> str:
    """Return 'TREND_ROTATION' or 'SHORT_TERM' for a registered strategy ID."""
    spec = STRATEGY_BY_ID.get(str(strategy_id or "").strip())
    if not spec:
        return "SHORT_TERM"
    return "TREND_ROTATION" if str(spec.get("strategy_track") or "").upper() == "TREND_ROTATION" else "SHORT_TERM"

LEGACY_V1_PARAMS: dict[str, dict[str, Any]] = {
    "first_board": {
        "before_time": "15:00",
        "zero_break_only": False,
        "max_open_times": 99,
        "exclude_yizi": False,
        "max_open_pct": 25.0,
        "require_above_ma20": False,
        "max_pre_10d_pct": 999.0,
        "min_fd_yi": 0.0,
        "min_fd_ratio": 0.0,
        "max_market_break_rate": 100.0,
        "min_amount_yi": 1.0,
        "min_sector_zt": 1,
        "max_meta_pct": 65,
        "blocked_stages": [],
        "max_daily_picks": 3,
    },
    "first_board_pullback": {
        "min_days_since_fb": 1,
        "lookback_days": 8,
        "min_shrink_ratio": 0.0,
        "max_shrink_ratio": 0.85,
        "min_pct_chg": -25.0,
        "max_pct_chg": 25.0,
        "min_pullback_pct": -30.0,
        "max_pullback_pct": 30.0,
        "max_lower_shadow_pct": 99.0,
        "max_pre_fb_10d_pct": 999.0,
        "exclude_yizi_fb": False,
        "require_above_ma20": False,
        "above_ma10_only": True,
        "min_amount_yi": 1.2,
        "max_meta_pct": 65,
        "blocked_stages": [],
        "max_daily_picks": 3,
    },
    "broken_board_rebound": {
        "min_open_pct": 1.5,
        "max_open_pct": 8.5,
        "min_break_day_pct": -3.0,
        "min_pre_boards": 1,
        "min_1b_sector_zt": 0,
        "min_1b_amount_yi": 0.0,
        "max_gain_10d_pct": 999.0,
        "min_amount_yi": 1.8,
        "max_meta_pct": 65,
        "blocked_stages": [],
        "max_daily_picks": 3,
    },
}

BUILTIN_UPGRADES: dict[str, dict[str, Any]] = {
    "first_board": {
        "version_tag": "v2.0",
        "change_note": "剔除一字板与薄封陷阱，纳入封成比与板块/全市场炸板率实时风控，要求站稳20日线与低位真实换手",
        "legacy_v1_params": LEGACY_V1_PARAMS["first_board"],
    },
    "first_board_pullback": {
        "version_tag": "v2.0",
        "change_note": "收敛为低位换手首板后2~3日极致缩量(30%~60%)浅调，修正评分倒挂并隔离退潮/分歧期",
        "legacy_v1_params": LEGACY_V1_PARAMS["first_board_pullback"],
    },
    "broken_board_rebound": {
        "version_tag": "v2.0",
        "change_note": "校准红开甜区为+1.2%~+5.5%避开一致高开砸盘坑，叠加10日异动红线与1板强助攻门槛",
        "legacy_v1_params": LEGACY_V1_PARAMS["broken_board_rebound"],
    },
}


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
    emotion_by_date: dict[str, dict[str, Any]] = field(default_factory=dict)
    valuation_by_date: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    theme_flow_by_date: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    symbol_themes_by_date: dict[str, dict[str, list[tuple[str, str]]]] = field(default_factory=dict)
    auction_by_date: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    fd_frames_by_date: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    seat_winrate_map: dict[str, dict[str, Any]] = field(default_factory=dict)
    # ADR-007 dual-engine wide-table context (250d QFQ, benchmarks, ETF, capital flow, fundamental risk, unified sectors)
    benchmark_by_date: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    etf_flow_by_date: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    capital_flow_by_date: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    fundamental_risk_by_sym: dict[str, dict[str, Any]] = field(default_factory=dict)
    sector_universe_by_date: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    symbol_sectors_by_date: dict[str, dict[str, list[dict[str, Any]]]] = field(default_factory=dict)
    evaluation_days: int | None = None

    @property
    def evaluation_dates(self) -> list[str]:
        """Keep indicator warmup in dates while limiting scored observations and validation splits."""
        return self.dates if self.evaluation_days is None else self.dates[-max(1, self.evaluation_days):]


def derive_emotion_stage_from_pulse(pulse: dict[str, Any] | None, prev_pulse: dict[str, Any] | None = None) -> tuple[str, int | None]:
    """Prefer the dated shared reading. Unclassified live intraday estimates remain separate."""
    temp_raw = observed((pulse or {}).get("sentiment_temp"))
    if not pulse or temp_raw is None or not 0 <= temp_raw <= 100:
        return "unknown", None
    if "emotion_stage" in pulse:
        if pulse["emotion_stage"] not in EMOTION_LABEL_MAP:
            return "unknown", None
        return pulse["emotion_stage"], int(pulse["sentiment_temp"])
    if any(observed(pulse.get(key)) is None for key in ("limit_up_cnt", "limit_down_cnt", "seal_rate")):
        return "unknown", None
    temp = round(temp_raw)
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


def _compute_pre_10d_pct(prev_bars: list[dict[str, Any]], fallback: float = 0.0) -> float:
    """Compute strictly prior 10-day gain ending at the latest bar in `prev_bars`."""
    if len(prev_bars) < 2:
        return fallback
    c_prev = safe_float(prev_bars[-1].get("close"))
    base_bar = prev_bars[-10] if len(prev_bars) >= 10 else prev_bars[0]
    c_base = safe_float(base_bar.get("close"))
    if c_prev <= 0 or c_base <= 0:
        return fallback
    return round(safe_pct_change(c_prev, c_base, fallback), 2)


def _compute_symbol_rolling_stats(
    bundle: MarketHistoryBundle,
    symbol: str,
    date_idx: int,
) -> dict[str, Any]:
    """Compute strictly lookback-only rolling MA5..MA120 / vol / trend / ATR stats at `date_idx`."""
    sym_bars = bundle.bars_by_sym.get(symbol)
    if not sym_bars:
        return {}
    # Gather up to 121 bars ending at date_idx (zero future leakage)
    start = max(0, date_idx - 120)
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
    ma60 = round(sum(closes[-60:]) / max(1, len(closes[-60:])), 2) if len(closes) >= 20 else ma20
    ma120 = round(sum(closes[-120:]) / max(1, len(closes[-120:])), 2) if len(closes) >= 60 else ma60

    prev5_vols = [safe_float(b["vol"]) for b in prev_bars[-5:] if safe_float(b["vol"]) > 0]
    avg_vol5 = sum(prev5_vols) / len(prev5_vols) if len(prev5_vols) >= 2 else 0.0
    prev20_vols = [safe_float(b["vol"]) for b in prev_bars[-20:] if safe_float(b["vol"]) > 0]
    avg_vol20 = sum(prev20_vols) / len(prev20_vols) if len(prev20_vols) >= 5 else avg_vol5
    vol_mult_5d = round(safe_div(safe_float(cur["vol"]), avg_vol5, 1.0), 2) if avg_vol5 > 0 else 1.0

    prev_bar = prev_bars[-1] if prev_bars else None
    c_now = safe_float(cur["close"])
    c_5ago = safe_float(prev_bars[-5]["close"]) if len(prev_bars) >= 5 else (safe_float(prev_bars[0]["close"]) if prev_bars else c_now)
    c_20ago = safe_float(prev_bars[-20]["close"]) if len(prev_bars) >= 20 else (safe_float(prev_bars[0]["close"]) if prev_bars else c_now)
    c_60ago = safe_float(prev_bars[-60]["close"]) if len(prev_bars) >= 60 else (safe_float(prev_bars[0]["close"]) if prev_bars else c_now)
    trend_5d_pct = round(safe_pct_change(c_now, c_5ago, 0.0), 2)
    ret_20d_pct = round(safe_pct_change(c_now, c_20ago, 0.0), 2)
    ret_60d_pct = round(safe_pct_change(c_now, c_60ago, 0.0), 2)
    pre_10d_pct = _compute_pre_10d_pct(prev_bars, 0.0)
    highs_60 = [safe_float(b.get("high"), safe_float(b.get("close"), 0.0)) for _, b in hist[-60:]]
    high_60d = round(max(highs_60), 2) if highs_60 else round(c_now, 2)

    tr_pcts: list[float] = []
    for _, b in hist[-14:]:
        pc = safe_float(b.get("prev_close"), safe_float(b.get("close"), 0.0))
        hi = safe_float(b.get("high"), pc)
        lo = safe_float(b.get("low"), pc)
        if pc > 0:
            tr = max(hi - lo, abs(hi - pc), abs(lo - pc))
            tr_pcts.append((tr / pc) * 100.0)
    atr_14_pct = round(sum(tr_pcts) / len(tr_pcts), 2) if tr_pcts else 0.0

    return {
        "trade_date": cur_td,
        "cur": cur,
        "prev_bar": prev_bar,
        "prev_bars": prev_bars,
        "hist": hist,
        "ma5": ma5,
        "ma10": ma10,
        "ma20": ma20,
        "ma60": ma60,
        "ma120": ma120,
        "avg_vol20": round(avg_vol20, 2),
        "vol_mult_5d": vol_mult_5d,
        "trend_5d_pct": trend_5d_pct,
        "ret_20d_pct": ret_20d_pct,
        "ret_60d_pct": ret_60d_pct,
        "high_60d": high_60d,
        "atr_14_pct": atr_14_pct,
        "pre_10d_pct": pre_10d_pct,
        "bar_depth": len(hist),
    }


def _industry_zt_counts_on_date(bundle: MarketHistoryBundle, trade_date: str) -> dict[str, int]:
    lims = bundle.limits_by_date.get(trade_date, {})
    counts: dict[str, int] = {}
    for sym, lp in lims.items():
        if lp.get("limit_type") == "u" and not lp.get("is_break"):
            ind = bundle.industry_map.get(sym, "A股")
            if ind.strip() not in {"", "A股", "其他", "未知", "--", "未分类"}:
                counts[ind] = counts.get(ind, 0) + 1
    return counts


def _industry_break_counts_on_date(bundle: MarketHistoryBundle, trade_date: str) -> dict[str, int]:
    lims = bundle.limits_by_date.get(trade_date, {})
    counts: dict[str, int] = {}
    for sym, lp in lims.items():
        if lp.get("limit_type") == "u" and bool(lp.get("is_break")):
            ind = bundle.industry_map.get(sym, "A股")
            if ind.strip() not in {"", "A股", "其他", "未知", "--", "未分类"}:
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
    temp: int | None
    lims_today: dict[str, dict[str, Any]]
    ind_zt_map: dict[str, int]
    max_meta_pct: int
    ind_break_map: dict[str, int] = field(default_factory=dict)
    market_break_rate: float | None = None
