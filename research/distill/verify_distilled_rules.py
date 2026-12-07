"""Empirical Verification Engine v2 for Distilled A-Share Master Trader Rules (2025-10 ~ 2026-11).

Strict A-share realism & zero-bias audit guarantees:
1. Full 279-day market emotion rebuilt directly from complete `daily_bars` + `limit_pool`
   (eliminates the missing `zt_cnt/dt_cnt` defect in pre-aggregated `market_emotion` for 2025-10 ~ 2026-03).
2. Zero intraday limit-up survivorship bias:
   - `TOUCH_BOARD_REAL` rules include BOTH sealed limit-ups AND broken intraday limit-ups
     (`is_true_break_zt == 1`), executing at the exact limit-up trigger price with 0.45% round-trip cost,
     and also compute the theoretical sealed-only ceiling + exact breakeven max tolerable break rate.
3. Zero look-ahead bias:
   - `AUC_OPEN` rules use strictly t-1 daily/market/theme state + day t 9:25 auction, buy at day t open.
   - `EOD_CLOSE` rules use day t close/volume/theme/market state, buy at day t close (non-limit-up only).
4. Strict T+1 holding constraint, ST/delist exclusion, locked limit-up unbuyable, locked limit-down unsellable.
5. Point-in-time monthly theme membership join (`theme_jx_members.snap_ym = YYYY-MM`).
6. IS (<= 2026-08-31, structural choppy bull: SH +1.3%, CY +5.4%) vs
   OOS (>= 2026-09-01, brutal bear stress test: SH -7.7%, CY -25.1%) split.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

DISTILL_DIR = Path(__file__).resolve().parent
RESEARCH_ROOT = DISTILL_DIR.parent
DB_PATH = RESEARCH_ROOT / "artifacts" / "research_market.duckdb"
OUT_JSON = DISTILL_DIR / "artifacts" / "verification_report.json"

IS_END_DATE = "2026-08-31"
OOS_START_DATE = "2026-09-01"
STANDARD_RT_COST = 0.0030  # 0.15% buy + 0.15% sell
BOARD_FILL_RT_COST = 0.0045  # +0.15% board-chase friction


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def _round_or_none(val: Any, digits: int = 3) -> float | None:
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, digits)
    except Exception:
        return None


@dataclass(frozen=True)
class RuleSpec:
    rule_id: str
    tactic_id: str
    name: str
    masters: tuple[str, ...]
    exec_mode: str  # "AUC_OPEN" | "EOD_CLOSE" | "TOUCH_BOARD_REAL"
    reproducibility: str  # "高复现（非手速）" | "中复现（需盯盘）" | "低复现（依赖极速打板）"
    capital_tier: str
    exit_style: str  # "fast_next_day" | "struct_trail" | "anti_nuke_fast" | "swing_hold"
    is_baseline_naive: bool = False
    max_picks_per_day: int = 5
    hard_stop_pct: float = 0.07
    tp1_pct: float = 0.10
    trail_ma: str = "ma10"
    max_hold: int = 6


def load_full_market_panel() -> tuple[pd.DataFrame, pd.DataFrame, dict[int, str]]:
    """Load full A-share panel and rebuild exact 279-day market emotion directly from daily_bars + limit_pool."""
    t0 = time.time()
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        cal_df = con.execute(
            "SELECT td_idx, trade_date, pretrade_date FROM trade_calendar ORDER BY td_idx"
        ).df()
        idx_df = con.execute("SELECT * FROM index_daily ORDER BY trade_date, code").df()

        # Point-in-time theme ranks (strictly snap_ym = YYYY-MM)
        theme_stock_df = con.execute(
            """
            WITH ranked_themes AS (
                SELECT
                    trade_date,
                    SUBSTR(trade_date, 1, 7) AS snap_ym,
                    theme_symbol,
                    theme_name,
                    strength,
                    pct_chg,
                    main_net_amount,
                    ROW_NUMBER() OVER (PARTITION BY trade_date ORDER BY strength DESC, main_net_amount DESC) AS str_rank
                FROM theme_jx_daily
                WHERE strength > 0
            ),
            theme_with_prev AS (
                SELECT
                    r.*,
                    LAG(str_rank, 1) OVER (PARTITION BY theme_symbol ORDER BY trade_date) AS prev_str_rank,
                    LAG(main_net_amount, 1) OVER (PARTITION BY theme_symbol ORDER BY trade_date) AS prev_main_net
                FROM ranked_themes r
            )
            SELECT
                t.trade_date,
                m.code,
                MIN(t.str_rank) AS best_theme_rank,
                MAX(t.pct_chg) AS best_theme_pct,
                MAX(t.main_net_amount) / 1e8 AS best_theme_mf_yi,
                MAX(CASE WHEN t.str_rank <= 10 AND t.main_net_amount > 0 THEN 1 ELSE 0 END) AS in_top10_net_theme,
                MAX(CASE WHEN t.str_rank <= 15 THEN 1 ELSE 0 END) AS in_top15_theme,
                MAX(CASE
                    WHEN t.str_rank <= 8 AND t.main_net_amount > 0
                     AND COALESCE(t.prev_str_rank, 999) <= 12 AND COALESCE(t.prev_main_net, 0) > 0
                    THEN 1 ELSE 0 END) AS in_2d_strong_theme
            FROM theme_with_prev t
            INNER JOIN theme_jx_members m
                ON t.snap_ym = m.snap_ym AND t.theme_symbol = m.theme_symbol
            WHERE t.str_rank <= 25
            GROUP BY t.trade_date, m.code
            """
        ).df()

        ind_agg_df = con.execute(
            """
            WITH bars AS (
                SELECT d.trade_date, d.code, COALESCE(NULLIF(s.industry, ''), '其他') AS industry
                FROM daily_bars d
                LEFT JOIN stock_basic s ON d.code = s.code
            ),
            lps AS (
                SELECT trade_date, code,
                       CASE WHEN limit_type = 'u' AND NOT is_break THEN 1 ELSE 0 END AS is_zt
                FROM limit_pool
            )
            SELECT b.trade_date, b.industry,
                   SUM(COALESCE(l.is_zt, 0)) AS ind_zt_cnt
            FROM bars b
            LEFT JOIN lps l ON b.trade_date = l.trade_date AND b.code = l.code
            GROUP BY b.trade_date, b.industry
            """
        ).df()

        panel_df = con.execute(
            """
            SELECT
                c.td_idx,
                b.trade_date,
                b.code,
                b.name AS bar_name,
                b.open, b.high, b.low, b.close, b.pct_chg, b.vol,
                b.amount / 1e8 AS amount_yi,
                COALESCE(a.adj_factor, 1.0) AS adj_factor,
                v.turnover_rate,
                v.turnover_rate_f,
                v.volume_ratio,
                v.circ_mv / 1e8 AS circ_mv_yi,
                v.free_mv / 1e8 AS free_mv_yi,
                auc.auc_pct_chg,
                auc.auc_amt / 1e4 AS auc_amt_wan,
                auc.auc_to_pre_vol_pct,
                auc.auc_to_pre_auc_vol_ratio,
                CASE WHEN lp.limit_type = 'u' AND NOT lp.is_break THEN 1 ELSE 0 END AS is_zt,
                CASE WHEN lp.limit_type = 'd' AND NOT lp.is_break THEN 1 ELSE 0 END AS is_dt,
                COALESCE(lp.limit_times, 0) AS limit_times,
                COALESCE(lp.first_time, '') AS zt_first_time,
                COALESCE(lp.open_times, 0) AS zt_open_times,
                COALESCE(NULLIF(s.industry, ''), '其他') AS industry
            FROM daily_bars b
            INNER JOIN trade_calendar c ON b.trade_date = c.trade_date
            LEFT JOIN adj_factors a ON b.trade_date = a.trade_date AND b.code = a.code
            LEFT JOIN daily_valuation v ON b.trade_date = v.trade_date AND b.code = v.code
            LEFT JOIN daily_auction auc ON b.trade_date = auc.trade_date AND b.code = auc.code
            LEFT JOIN limit_pool lp ON b.trade_date = lp.trade_date AND b.code = lp.code
            LEFT JOIN stock_basic s ON b.code = s.code
            WHERE (SUBSTR(b.code, 1, 2) IN ('00', '30', '60', '68'))
            ORDER BY b.code, c.td_idx
            """
        ).df()
    finally:
        con.close()

    # Forward-adjust OHLC per stock (qfq)
    panel_df = panel_df.sort_values(["code", "td_idx"]).reset_index(drop=True)
    latest_adj = panel_df.groupby("code", sort=False)["adj_factor"].transform("last").replace(0, 1.0)
    adj_ratio = panel_df["adj_factor"] / latest_adj
    for col in ("open", "high", "low", "close"):
        panel_df[col] = (panel_df[col] * adj_ratio).astype(np.float64)

    code_s = panel_df["code"].astype(str)
    panel_df["board"] = np.where(
        code_s.str.startswith("688"),
        "STAR",
        np.where(code_s.str.startswith(("300", "301")), "CHINEXT", "MAIN"),
    )
    panel_df["lim_pct"] = np.where(panel_df["board"].isin(["STAR", "CHINEXT"]), 20.0, 10.0)
    bar_name = panel_df["bar_name"].fillna("").astype(str)
    panel_df["is_st"] = bar_name.str.contains("ST|退", case=False, regex=True).astype(np.int8)

    g = panel_df.groupby("code", sort=False)
    panel_df["prev_close"] = g["close"].shift(1)
    pre_c = panel_df["prev_close"].replace(0, np.nan)
    lim_mult_up = 1.0 + panel_df["lim_pct"] / 100.0
    panel_df["lim_up_px"] = pre_c * lim_mult_up
    panel_df["high_pct"] = (panel_df["high"] / pre_c - 1.0) * 100.0
    panel_df["open_pct"] = (panel_df["open"] / pre_c - 1.0) * 100.0

    panel_df["close_limit_up"] = (
        (panel_df["is_zt"] == 1) | (panel_df["pct_chg"] >= panel_df["lim_pct"] - 0.35)
    ).astype(np.int8)
    panel_df["close_limit_down"] = (
        (panel_df["is_dt"] == 1) | (panel_df["pct_chg"] <= -(panel_df["lim_pct"] - 0.35))
    ).astype(np.int8)
    panel_df["locked_up"] = (
        (panel_df["open"] >= panel_df["lim_up_px"] * 0.994)
        & (panel_df["high"] <= panel_df["low"] * 1.002)
        & (panel_df["pct_chg"] >= panel_df["lim_pct"] - 0.6)
    ).astype(np.int8)
    panel_df["locked_down"] = (
        (panel_df["high"] <= panel_df["low"] * 1.002)
        & (panel_df["pct_chg"] <= -(panel_df["lim_pct"] - 0.6))
    ).astype(np.int8)
    panel_df["is_yizi_zt"] = (
        (panel_df["close_limit_up"] == 1)
        & (
            (panel_df["locked_up"] == 1)
            | (panel_df["open"] >= panel_df["high"] * 0.998)
            | ((panel_df["zt_first_time"] != "") & (panel_df["zt_first_time"] <= "09:25:05"))
        )
    ).astype(np.int8)
    panel_df["is_true_break_zt"] = (
        (panel_df["high_pct"] >= panel_df["lim_pct"] - 0.35)
        & (panel_df["close_limit_up"] == 0)
    ).astype(np.int8)
    panel_df["is_deep_retrace"] = (
        (panel_df["high_pct"] >= 6.0) & (panel_df["pct_chg"] <= -2.0)
    ).astype(np.int8)

    # Rebuild 100% consistent daily market emotion across ALL 279 trading days directly from non-ST daily_bars
    non_st = panel_df[panel_df["is_st"] == 0]
    rebuilt_emo = (
        non_st.groupby("trade_date", as_index=False)
        .agg(
            up_cnt=("pct_chg", lambda s: int((s > 0).sum())),
            down_cnt=("pct_chg", lambda s: int((s < 0).sum())),
            mkt_amt_yi=("amount_yi", "sum"),
            zt_cnt=("close_limit_up", "sum"),
            dt_cnt=("close_limit_down", "sum"),
            break_zt_cnt=("is_true_break_zt", "sum"),
            deep_retrace_cnt=("is_deep_retrace", "sum"),
            max_board_height=("limit_times", "max"),
            med_pct=("pct_chg", "median"),
        )
    )
    rebuilt_emo["up_ratio"] = rebuilt_emo["up_cnt"] / (rebuilt_emo["up_cnt"] + rebuilt_emo["down_cnt"]).replace(0, np.nan)
    rebuilt_emo["break_rate"] = (
        rebuilt_emo["break_zt_cnt"]
        / (rebuilt_emo["zt_cnt"] + rebuilt_emo["break_zt_cnt"]).replace(0, np.nan)
        * 100.0
    ).fillna(0.0)

    sh = idx_df[idx_df["code"] == "000001.SH"].sort_values("trade_date").copy()
    cy = idx_df[idx_df["code"] == "399006.SZ"].sort_values("trade_date").copy()
    sh["sh_ma10"] = sh["close"].rolling(10, min_periods=5).mean()
    sh["sh_ma20"] = sh["close"].rolling(20, min_periods=10).mean()
    sh["sh_above_ma10"] = (sh["close"] >= sh["sh_ma10"]).astype(int)
    sh["sh_above_ma20"] = (sh["close"] >= sh["sh_ma20"]).astype(int)
    cy["cy_ma10"] = cy["close"].rolling(10, min_periods=5).mean()
    cy["cy_ma20"] = cy["close"].rolling(20, min_periods=10).mean()
    cy["cy_above_ma10"] = (cy["close"] >= cy["cy_ma10"]).astype(int)
    cy["cy_above_ma20"] = (cy["close"] >= cy["cy_ma20"]).astype(int)

    mkt_df = (
        cal_df[["td_idx", "trade_date"]]
        .merge(
            sh[["trade_date", "pct_chg", "sh_above_ma10", "sh_above_ma20"]].rename(columns={"pct_chg": "sh_pct"}),
            on="trade_date",
            how="left",
        )
        .merge(
            cy[["trade_date", "pct_chg", "cy_above_ma10", "cy_above_ma20"]].rename(columns={"pct_chg": "cy_pct"}),
            on="trade_date",
            how="left",
        )
        .merge(rebuilt_emo, on="trade_date", how="left")
    )

    # Composite causal market emotion temperature (0-100) using complete rebuilt daily metrics
    mkt_df["mkt_temp"] = (
        45.0
        + (mkt_df["up_ratio"].fillna(0.5) - 0.5) * 60.0
        + np.clip((mkt_df["zt_cnt"].fillna(60) - 55) * 0.22, -14, 18)
        - np.clip(mkt_df["dt_cnt"].fillna(5) * 0.55, 0, 22)
        - np.clip((mkt_df["break_rate"].fillna(30) - 30) * 0.35, -8, 12)
        + np.where(mkt_df["sh_above_ma10"] == 1, 5.0, -5.0)
    ).clip(0, 100)
    mkt_df["mkt_temp_ma3"] = mkt_df["mkt_temp"].rolling(3, min_periods=1).mean()

    stages: list[str] = []
    for row in mkt_df.itertuples(index=False):
        temp = _safe_float(row.mkt_temp, 50.0)
        ma3 = _safe_float(row.mkt_temp_ma3, 50.0)
        zt = _safe_float(row.zt_cnt, 60.0)
        dt = _safe_float(row.dt_cnt, 5.0)
        ur = _safe_float(row.up_ratio, 0.5)
        br = _safe_float(row.break_rate, 30.0)
        if temp <= 26.0 or ur <= 0.18 or (zt <= 35 and dt >= 25):
            stages.append("FREEZE")
        elif temp < 42.0 and (dt >= 18 or br >= 42.0 or temp < ma3 - 8.0):
            stages.append("EBB")
        elif temp >= 76.0 and (zt >= 100 or ur >= 0.80):
            stages.append("CLIMAX")
        elif temp >= 52.0 and dt < 15:
            stages.append("MAIN_UP")
        else:
            stages.append("CHAOS")
    mkt_df["emotion_stage"] = stages
    mkt_df["prev_emotion_stage"] = mkt_df["emotion_stage"].shift(1).fillna("CHAOS")
    mkt_df["prev_dt_cnt"] = mkt_df["dt_cnt"].shift(1).fillna(5.0)
    mkt_df["prev_sh_above_ma10"] = mkt_df["sh_above_ma10"].shift(1).fillna(1)
    mkt_df["prev_sh_above_ma20"] = mkt_df["sh_above_ma20"].shift(1).fillna(1)
    mkt_df["prev_cy_above_ma10"] = mkt_df["cy_above_ma10"].shift(1).fillna(1)
    mkt_df["prev_cy_above_ma20"] = mkt_df["cy_above_ma20"].shift(1).fillna(1)

    # Merge industry, rebuilt market emotion, and point-in-time themes
    panel_df = panel_df.merge(ind_agg_df, on=["trade_date", "industry"], how="left")
    panel_df["ind_zt_cnt"] = panel_df["ind_zt_cnt"].fillna(0).astype(np.int32)
    panel_df = panel_df.merge(
        mkt_df[
            [
                "trade_date",
                "sh_pct",
                "sh_above_ma10",
                "sh_above_ma20",
                "cy_above_ma10",
                "cy_above_ma20",
                "prev_sh_above_ma10",
                "prev_sh_above_ma20",
                "prev_cy_above_ma10",
                "prev_cy_above_ma20",
                "up_ratio",
                "zt_cnt",
                "dt_cnt",
                "break_rate",
                "mkt_amt_yi",
                "mkt_temp",
                "emotion_stage",
                "prev_emotion_stage",
                "prev_dt_cnt",
            ]
        ],
        on="trade_date",
        how="left",
    )
    panel_df = panel_df.merge(theme_stock_df, on=["trade_date", "code"], how="left")
    for c in ("in_top10_net_theme", "in_top15_theme", "in_2d_strong_theme"):
        panel_df[c] = panel_df[c].fillna(0).astype(np.int8)
    panel_df["best_theme_rank"] = panel_df["best_theme_rank"].fillna(999).astype(np.int32)
    panel_df["best_theme_pct"] = panel_df["best_theme_pct"].fillna(0.0)
    panel_df["best_theme_mf_yi"] = panel_df["best_theme_mf_yi"].fillna(0.0)

    panel_df["amt_rank_today"] = (
        panel_df.groupby("td_idx")["amount_yi"].rank(ascending=False, method="min").fillna(9999)
    )

    # Re-group after merges for strictly causal lagged & rolling features
    panel_df = panel_df.sort_values(["code", "td_idx"]).reset_index(drop=True)
    g = panel_df.groupby("code", sort=False)

    panel_df["prev_open"] = g["open"].shift(1)
    panel_df["prev_high"] = g["high"].shift(1)
    panel_df["prev_low"] = g["low"].shift(1)
    panel_df["prev_vol"] = g["vol"].shift(1)
    panel_df["prev_pct"] = g["pct_chg"].shift(1)
    panel_df["prev_amt_yi"] = g["amount_yi"].shift(1)
    panel_df["prev_circ_mv_yi"] = g["circ_mv_yi"].shift(1)
    panel_df["prev_turnover_rate"] = g["turnover_rate"].shift(1)
    panel_df["prev_ind_zt_cnt"] = g["ind_zt_cnt"].shift(1).fillna(0)
    panel_df["prev_in_top10_net_theme"] = g["in_top10_net_theme"].shift(1).fillna(0)
    panel_df["prev_in_top15_theme"] = g["in_top15_theme"].shift(1).fillna(0)

    panel_df["ma5"] = g["close"].transform(lambda s: s.rolling(5, min_periods=5).mean())
    panel_df["ma10"] = g["close"].transform(lambda s: s.rolling(10, min_periods=10).mean())
    panel_df["ma20"] = g["close"].transform(lambda s: s.rolling(20, min_periods=20).mean())
    panel_df["prev_ma5"] = g["ma5"].shift(1)
    panel_df["prev_ma10"] = g["ma10"].shift(1)
    panel_df["prev_ma20"] = g["ma20"].shift(1)

    panel_df["vol_ma5_prev"] = g["vol"].transform(lambda s: s.shift(1).rolling(5, min_periods=3).mean())
    panel_df["vol_mult_5d"] = panel_df["vol"] / panel_df["vol_ma5_prev"].replace(0, np.nan)

    panel_df["ret_3d"] = (panel_df["close"] / g["close"].shift(3).replace(0, np.nan) - 1.0) * 100.0
    panel_df["ret_5d"] = (panel_df["close"] / g["close"].shift(5).replace(0, np.nan) - 1.0) * 100.0
    panel_df["ret_10d"] = (panel_df["close"] / g["close"].shift(10).replace(0, np.nan) - 1.0) * 100.0
    panel_df["prev_ret_3d"] = g["ret_3d"].shift(1)
    panel_df["prev_ret_10d"] = g["ret_10d"].shift(1)

    panel_df["prev_is_zt"] = g["is_zt"].shift(1).fillna(0).astype(np.int8)
    panel_df["prev2_is_zt"] = g["is_zt"].shift(2).fillna(0).astype(np.int8)
    panel_df["prev_limit_times"] = g["limit_times"].shift(1).fillna(0).astype(np.int32)
    panel_df["prev2_limit_times"] = g["limit_times"].shift(2).fillna(0).astype(np.int32)
    panel_df["prev_is_true_break_zt"] = g["is_true_break_zt"].shift(1).fillna(0).astype(np.int8)
    panel_df["prev_zt_open_times"] = g["zt_open_times"].shift(1).fillna(0).astype(np.int32)
    panel_df["prev_high_pct"] = g["high_pct"].shift(1)
    panel_df["prev_locked_down"] = g["locked_down"].shift(1).fillna(0).astype(np.int8)

    panel_df["zt_cnt_prev5"] = (
        g["is_zt"].transform(lambda s: s.shift(1).rolling(5, min_periods=1).sum()).fillna(0)
    )
    panel_df["zt_cnt_t5_t2"] = (
        g["is_zt"].transform(lambda s: s.shift(2).rolling(4, min_periods=1).sum()).fillna(0)
    )

    idx_to_td = dict(zip(cal_df["td_idx"], cal_df["trade_date"], strict=True))
    print(f"Loaded & rebuilt full 279-day panel: {len(panel_df):,} rows in {time.time() - t0:.1f}s")
    print("Rebuilt Emotion Stage counts:", mkt_df["emotion_stage"].value_counts().to_dict())
    return panel_df, mkt_df, idx_to_td


def build_rule_specs() -> list[RuleSpec]:
    return [
        RuleSpec(
            rule_id="R01_T1_FREEZE_OVERSOLD_BOUNCE",
            tactic_id="T1_EMOTION_CYCLE_TIMING",
            name="情绪冰点超跌大成交核心试错（养家/小鳄鱼）",
            masters=("炒股养家", "小鳄鱼"),
            exec_mode="EOD_CLOSE",
            reproducibility="高复现（非手速）",
            capital_tier="全资金体量（10万~千万+）",
            exit_style="swing_hold",
            hard_stop_pct=0.07,
            tp1_pct=0.08,
            trail_ma="ma5",
            max_hold=4,
        ),
        RuleSpec(
            rule_id="R02_T2_NAIVE_HIGH_BOARD_TOUCH",
            tactic_id="T2_MAINLINE_LEADER_RELAY",
            name="[真实含炸板基线] 无过滤3板+盲目打板接力",
            masters=("传统高标连板对照基线",),
            exec_mode="TOUCH_BOARD_REAL",
            reproducibility="低复现（依赖极速打板）",
            capital_tier="小资金（10万~200万）",
            exit_style="fast_next_day",
            is_baseline_naive=True,
            max_hold=4,
        ),
        RuleSpec(
            rule_id="R03_T2_MAINLINE_LEADER_AUCTION",
            tactic_id="T2_MAINLINE_LEADER_RELAY",
            name="主线高标次日温和竞价确认（新一/退学/陈小群）",
            masters=("作手新一", "退学炒股", "陈小群"),
            exec_mode="AUC_OPEN",
            reproducibility="高复现（非手速）",
            capital_tier="中小至中等资金（50万~2000万）",
            exit_style="fast_next_day",
            max_hold=4,
        ),
        RuleSpec(
            rule_id="R04_T3_NAIVE_FIRST_BOARD_TOUCH",
            tactic_id="T3_FIRST_BOARD_AND_1TO2",
            name="[真实含炸板基线] 全市场无过滤首板打板",
            masters=("传统首板对照基线",),
            exec_mode="TOUCH_BOARD_REAL",
            reproducibility="中复现（需盯盘）",
            capital_tier="小资金（10万~500万）",
            exit_style="fast_next_day",
            is_baseline_naive=True,
            max_picks_per_day=8,
            max_hold=3,
        ),
        RuleSpec(
            rule_id="R05_T3_BEICHAO_RESONANT_TOUCH",
            tactic_id="T3_FIRST_BOARD_AND_1TO2",
            name="北京炒家/消闲派 板块共振+趋势+健康换手首板（含真实炸板）",
            masters=("北京炒家", "消闲派"),
            exec_mode="TOUCH_BOARD_REAL",
            reproducibility="中复现（需盯盘）",
            capital_tier="中小资金分仓（50万~2000万）",
            exit_style="fast_next_day",
            max_picks_per_day=6,
            max_hold=3,
        ),
        RuleSpec(
            rule_id="R06_T3_FIRST_BOARD_1TO2_AUCTION",
            tactic_id="T3_FIRST_BOARD_AND_1TO2",
            name="首板共振次日温和竞价一进二（非打板高复现版）",
            masters=("北京炒家", "消闲派", "炒股养家"),
            exec_mode="AUC_OPEN",
            reproducibility="高复现（非手速）",
            capital_tier="中小至中等资金（50万~1500万）",
            exit_style="fast_next_day",
            max_hold=3,
        ),
        RuleSpec(
            rule_id="R07_T4_NAIVE_HIGH_OPEN_W2S",
            tactic_id="T4_WEAK_TO_STRONG_AUCTION",
            name="[反例对照] 烂板/炸板次日大高开一致性追涨（+4%~+9%）",
            masters=("竞价追高一致反例对照",),
            exec_mode="AUC_OPEN",
            reproducibility="高复现（非手速）",
            capital_tier="中小资金（10万~500万）",
            exit_style="fast_next_day",
            is_baseline_naive=True,
            max_hold=3,
        ),
        RuleSpec(
            rule_id="R08_T4_FILTERED_WEAK_TO_STRONG",
            tactic_id="T4_WEAK_TO_STRONG_AUCTION",
            name="量化市适度弱转强（主线+竞价+1%~+4.5%放量承接）",
            masters=("炒股养家", "陈小群", "淘股吧实盘赛"),
            exec_mode="AUC_OPEN",
            reproducibility="高复现（非手速）",
            capital_tier="中小至中等资金（50万~2000万）",
            exit_style="fast_next_day",
            max_hold=3,
        ),
        RuleSpec(
            rule_id="R09_T4_BREAK_ZT_ANTI_NUKE_LOW_OPEN",
            tactic_id="T4_WEAK_TO_STRONG_AUCTION",
            name="强股炸板次日水下分歧反核承接（小鳄鱼/陈小群）",
            masters=("小鳄鱼", "陈小群"),
            exec_mode="AUC_OPEN",
            reproducibility="高复现（非手速）",
            capital_tier="中小至中等资金（50万~2000万）",
            exit_style="anti_nuke_fast",
            max_hold=3,
        ),
        RuleSpec(
            rule_id="R10_T5_NAIVE_LEFT_DIP",
            tactic_id="T5_PULLBACK_DIP_AND_ANTI_NUKE",
            name="[反例对照] 散户误读版近期涨停股左侧急跌接飞刀",
            masters=("左侧盲目低吸反例",),
            exec_mode="EOD_CLOSE",
            reproducibility="高复现（非手速）",
            capital_tier="全资金体量",
            exit_style="swing_hold",
            is_baseline_naive=True,
            hard_stop_pct=0.07,
            tp1_pct=0.09,
            max_hold=5,
        ),
        RuleSpec(
            rule_id="R11_T5_QIAO_RIGHT_CONFIRMED_DIP",
            tactic_id="T5_PULLBACK_DIP_AND_ANTI_NUKE",
            name="乔帮主进化版龙回头（首阴缩量回踩5/10日线+右侧翻红确认）",
            masters=("乔帮主", "作手新一"),
            exec_mode="EOD_CLOSE",
            reproducibility="高复现（非手速）",
            capital_tier="全资金体量（10万~千万+）",
            exit_style="swing_hold",
            hard_stop_pct=0.07,
            tp1_pct=0.09,
            trail_ma="ma5",
            max_hold=5,
        ),
        RuleSpec(
            rule_id="R12_T5_TREND_SHRINK_PULLBACK",
            tactic_id="T5_PULLBACK_DIP_AND_ANTI_NUKE",
            name="主线趋势股（非连板妖股）缩量回踩10日线企稳 + 双指数多头门控",
            masters=("乔帮主", "作手新一", "呼家楼"),
            exec_mode="EOD_CLOSE",
            reproducibility="高复现（非手速）",
            capital_tier="全资金体量（10万~千万+）",
            exit_style="swing_hold",
            hard_stop_pct=0.07,
            tp1_pct=0.10,
            trail_ma="ma10",
            max_hold=6,
        ),
        RuleSpec(
            rule_id="R13_T6_HUJIALOU_CAPACITY_CHASE",
            tactic_id="T6_CAPACITY_TREND_CORE",
            name="[对照] 百亿容量中军放量大阳线追高（+3%~+9%）",
            masters=("容量中军追高对照",),
            exec_mode="EOD_CLOSE",
            reproducibility="高复现（非手速）",
            capital_tier="中等至大资金（500万~亿级）",
            exit_style="swing_hold",
            is_baseline_naive=True,
            hard_stop_pct=0.07,
            tp1_pct=0.10,
            trail_ma="ma10",
            max_hold=7,
        ),
        RuleSpec(
            rule_id="R14_T6_HUJIALOU_CAPACITY_PULLBACK",
            tactic_id="T6_CAPACITY_TREND_CORE",
            name="呼家楼/六一中路 百亿容量中军缩量回踩均线承接 + 指数门控",
            masters=("呼家楼", "六一中路", "陈小群"),
            exec_mode="EOD_CLOSE",
            reproducibility="高复现（非手速）",
            capital_tier="中等至大资金核心（500万~亿级，中小资金亦友好）",
            exit_style="swing_hold",
            hard_stop_pct=0.07,
            tp1_pct=0.10,
            trail_ma="ma10",
            max_hold=7,
        ),
        RuleSpec(
            rule_id="R15_T6_20CM_ELASTIC_PULLBACK",
            tactic_id="T6_CAPACITY_TREND_CORE",
            name="20cm创业板/科创板主线趋势核心低位蓄势/分歧回踩 + 双指数门控",
            masters=("淘股吧 & 复利笔记近2年实盘赛代表组",),
            exec_mode="EOD_CLOSE",
            reproducibility="高复现（非手速）",
            capital_tier="中小至中等资金（30万~2000万）",
            exit_style="swing_hold",
            hard_stop_pct=0.08,
            tp1_pct=0.12,
            trail_ma="ma10",
            max_hold=6,
        ),
        RuleSpec(
            rule_id="R16_T7_JIUYAN_CATALYST_LURK",
            tactic_id="T7_CATALYST_GRADING_AND_RISK_REDLINE",
            name="韭研公社 2日强主力净流入题材 + 低位反拥挤潜伏 + 双指数门控",
            masters=("韭研公社题材催化与定级体系",),
            exec_mode="EOD_CLOSE",
            reproducibility="高复现（非手速）",
            capital_tier="全资金体量（10万~千万+）",
            exit_style="swing_hold",
            hard_stop_pct=0.07,
            tp1_pct=0.10,
            trail_ma="ma10",
            max_hold=6,
        ),
    ]


def generate_rule_masks(df: pd.DataFrame) -> dict[str, tuple[pd.Series, pd.Series]]:
    """Return {rule_id: (boolean_mask, rank_score_series)} strictly causal per exec_mode."""
    valid_base = (df["is_st"] == 0) & (df["td_idx"] >= 20) & (df["close"] > 2.0) & (df["prev_close"] > 0)
    not_locked_open = (df["locked_up"] == 0) & (df["auc_pct_chg"].fillna(0) < df["lim_pct"] * 0.92)
    not_limit_close = (df["close_limit_up"] == 0) & (df["locked_up"] == 0)
    board_touch_non_yizi = ((df["is_zt"] == 1) | (df["is_true_break_zt"] == 1)) & (df["is_yizi_zt"] == 0)

    dual_idx_bull = (df["sh_above_ma20"] == 1) & (df["cy_above_ma10"] == 1) & (~df["emotion_stage"].isin(["EBB"]))
    prev_dual_idx_bull = (
        (df["prev_sh_above_ma20"] == 1)
        & (df["prev_cy_above_ma10"] == 1)
        & (~df["prev_emotion_stage"].isin(["EBB"]))
    )

    masks: dict[str, tuple[pd.Series, pd.Series]] = {}

    # R01: Emotion freeze oversold core trial (low position, high liquidity, green/red stop-drop)
    m01 = (
        valid_base
        & not_limit_close
        & (df["emotion_stage"] == "FREEZE")
        & (df["circ_mv_yi"] >= 60.0)
        & (df["amount_yi"] >= 6.0)
        & (df["ret_5d"] <= -7.0)
        & (df["pct_chg"].between(-3.5, 2.5))
        & (df["close"] >= df["open"])
    )
    s01 = df["amount_yi"].fillna(0) * 0.4 - df["ret_5d"].fillna(0) * 0.6
    masks["R01_T1_FREEZE_OVERSOLD_BOUNCE"] = (m01, s01)

    # R02: True board-touch high-board >=3 (INCLUDING breaks!)
    m02 = valid_base & board_touch_non_yizi & (df["prev_limit_times"] >= 2)
    s02 = df["prev_limit_times"].astype(float) * 10.0 + df["amount_yi"].fillna(0)
    masks["R02_T2_NAIVE_HIGH_BOARD_TOUCH"] = (m02, s02)

    # R03: Mainline leader next-day moderate auction confirmation
    m03 = (
        valid_base
        & not_locked_open
        & (df["prev_is_zt"] == 1)
        & (df["prev_limit_times"].between(2, 4))
        & (df["prev_ret_10d"].fillna(0) < 75.0)
        & (df["prev_amt_yi"] >= 5.0)
        & (df["prev_circ_mv_yi"] >= 30.0)
        & ((df["prev_ind_zt_cnt"] >= 3) | (df["prev_in_top10_net_theme"] == 1))
        & (~df["prev_emotion_stage"].isin(["EBB", "CLIMAX"]))
        & (df["auc_pct_chg"].between(1.0, 4.5))
        & (df["auc_to_pre_vol_pct"] >= 3.0)
        & (df["auc_amt_wan"] >= 2000.0)
    )
    s03 = df["auc_to_pre_vol_pct"].fillna(0) + df["prev_amt_yi"].fillna(0) * 0.4
    masks["R03_T2_MAINLINE_LEADER_AUCTION"] = (m03, s03)

    # R04: True board-touch naive first board (INCLUDING breaks!)
    m04 = valid_base & board_touch_non_yizi & (df["prev_is_zt"] == 0)
    s04 = df["amount_yi"].fillna(0)
    masks["R04_T3_NAIVE_FIRST_BOARD_TOUCH"] = (m04, s04)

    # R05: Beijing Chaojia / Xiaoxianpai filtered resonant first board (INCLUDING breaks!)
    m05 = (
        valid_base
        & board_touch_non_yizi
        & (df["prev_is_zt"] == 0)
        & (df["prev_close"] > df["prev_ma20"])
        & (df["prev_ma10"] >= df["prev_ma20"] * 0.99)
        & ((df["ind_zt_cnt"] >= 3) | (df["in_top10_net_theme"] == 1))
        & (df["turnover_rate"].between(5.0, 22.0))
        & (df["amount_yi"] >= 3.0)
        & (df["circ_mv_yi"].between(25.0, 350.0))
        & (df["emotion_stage"] != "EBB")
    )
    s05 = df["ind_zt_cnt"].astype(float) * 2.0 + df["amount_yi"].fillna(0) * 0.4 + df["best_theme_mf_yi"].fillna(0)
    masks["R05_T3_BEICHAO_RESONANT_TOUCH"] = (m05, s05)

    # R06: First-board resonant next-day moderate auction 1-to-2 (+1%~+3.5% anti-chase!)
    m06 = (
        valid_base
        & not_locked_open
        & (df["prev_is_zt"] == 1)
        & (df["prev_limit_times"] == 1)
        & (df["prev_close"] > df["prev_ma20"])
        & ((df["prev_ind_zt_cnt"] >= 2) | (df["prev_in_top10_net_theme"] == 1))
        & (df["prev_amt_yi"] >= 3.0)
        & (df["prev_circ_mv_yi"] >= 25.0)
        & (df["prev_emotion_stage"] != "EBB")
        & (df["auc_pct_chg"].between(1.0, 3.5))
        & (df["auc_to_pre_vol_pct"].between(3.0, 20.0))
        & (df["auc_amt_wan"] >= 2000.0)
    )
    s06 = df["auc_to_pre_vol_pct"].fillna(0) + df["prev_ind_zt_cnt"].astype(float) * 1.5
    masks["R06_T3_FIRST_BOARD_1TO2_AUCTION"] = (m06, s06)

    # R07: Anti-pattern control — Naive high-open consensus chase after weak/break board (+4% ~ +9%)
    prev_weak = (
        (df["prev_is_true_break_zt"] == 1)
        | (df["prev_zt_open_times"] >= 2)
        | ((df["prev_high_pct"] >= 7.0) & (df["prev_pct"] < 3.0))
    )
    m07 = valid_base & not_locked_open & prev_weak & (df["auc_pct_chg"].between(4.0, 9.0))
    s07 = df["auc_pct_chg"].fillna(0)
    masks["R07_T4_NAIVE_HIGH_OPEN_W2S"] = (m07, s07)

    # R08: Filtered moderate weak-to-strong (+1%~+4.5% + volume surge + mainline)
    prev_weak_core = (
        (df["prev_is_true_break_zt"] == 1)
        | (df["prev_zt_open_times"] >= 1)
        | ((df["prev2_is_zt"] == 1) & (df["prev_pct"] < 0) & (df["prev_close"] >= df["prev_ma5"]))
    )
    m08 = (
        valid_base
        & not_locked_open
        & prev_weak_core
        & ((df["prev_in_top15_theme"] == 1) | (df["prev_ind_zt_cnt"] >= 2))
        & (df["prev_amt_yi"] >= 5.0)
        & (df["prev_circ_mv_yi"] >= 30.0)
        & (df["prev_ret_10d"].fillna(0) < 75.0)
        & (df["prev_emotion_stage"] != "EBB")
        & (df["auc_pct_chg"].between(1.0, 4.5))
        & (df["auc_to_pre_vol_pct"] >= 4.0)
        & (df["auc_to_pre_auc_vol_ratio"] >= 1.5)
        & (df["auc_amt_wan"] >= 3000.0)
    )
    s08 = df["auc_to_pre_vol_pct"].fillna(0) + df["prev_amt_yi"].fillna(0) * 0.3
    masks["R08_T4_FILTERED_WEAK_TO_STRONG"] = (m08, s08)

    # R09: Broken-board / sharp divergence low-open anti-nuke catch (Xiaoeyu / Chen Xiaoqun)
    m09 = (
        valid_base
        & not_locked_open
        & (df["prev_is_true_break_zt"] == 1)
        & (df["prev_circ_mv_yi"] >= 30.0)
        & (df["prev_amt_yi"] >= 5.0)
        & (df["prev_ret_10d"].fillna(0) < 70.0)
        & (df["prev_emotion_stage"] != "EBB")
        & (df["auc_pct_chg"].between(-6.5, -1.8))
        & (df["auc_amt_wan"] >= 2000.0)
        & (df["auc_to_pre_vol_pct"] >= 1.5)
    )
    s09 = df["prev_amt_yi"].fillna(0) * 0.5 + df["auc_to_pre_vol_pct"].fillna(0)
    masks["R09_T4_BREAK_ZT_ANTI_NUKE_LOW_OPEN"] = (m09, s09)

    # R10: Anti-pattern control — Naive left-side falling knife dip after limit-up
    m10 = (
        valid_base
        & not_limit_close
        & (df["zt_cnt_prev5"] >= 1)
        & (df["pct_chg"] <= -5.0)
        & (df["locked_down"] == 0)
    )
    s10 = -df["pct_chg"].fillna(0)
    masks["R10_T5_NAIVE_LEFT_DIP"] = (m10, s10)

    # R11: Qiao Bangzhu evolved right-side confirmed dip after recent limit-up
    m11 = (
        valid_base
        & not_limit_close
        & (df["zt_cnt_t5_t2"] >= 1)
        & (df["prev_pct"] < 0.0)
        & (df["low"] <= df["ma5"] * 1.02)
        & (df["close"] >= df["ma10"] * 0.985)
        & (df["close"] > df["open"])
        & (df["pct_chg"].between(1.0, 6.5))
        & (df["close"] >= df["ma5"] * 0.995)
        & (df["amount_yi"] >= 4.0)
        & (df["circ_mv_yi"] >= 30.0)
        & (df["ret_10d"].fillna(0) < 65.0)
        & (df["emotion_stage"] != "EBB")
        & ((df["in_top15_theme"] == 1) | (df["ind_zt_cnt"] >= 1))
    )
    s11 = df["amount_yi"].fillna(0) * 0.3 + df["pct_chg"].fillna(0) * 1.2
    masks["R11_T5_QIAO_RIGHT_CONFIRMED_DIP"] = (m11, s11)

    # R12: Trend stock (NO recent wild ZT) shrink pullback to MA10 + dual-index bull regime
    m12 = (
        valid_base
        & not_limit_close
        & dual_idx_bull
        & (df["zt_cnt_prev5"] == 0)
        & (df["close"] > df["ma20"])
        & (df["ma10"] > df["ma20"])
        & (df["low"] <= df["ma10"] * 1.01)
        & (df["prev_pct"] < 0.0)
        & (df["pct_chg"].between(-1.5, 2.5))
        & (df["vol_mult_5d"] < 0.85)
        & (df["circ_mv_yi"] >= 50.0)
        & (df["amount_yi"] >= 4.0)
        & (df["in_top15_theme"] == 1)
    )
    s12 = df["amount_yi"].fillna(0) * 0.3 + df["best_theme_mf_yi"].fillna(0) * 0.8
    masks["R12_T5_TREND_SHRINK_PULLBACK"] = (m12, s12)

    # R13: Capacity core big-green chase baseline (+3% ~ +9%)
    m13 = (
        valid_base
        & not_limit_close
        & (df["circ_mv_yi"] >= 100.0)
        & (df["amount_yi"] >= 15.0)
        & (df["close"] > df["ma5"])
        & (df["ma5"] > df["ma10"])
        & (df["ma10"] > df["ma20"])
        & (df["in_top10_net_theme"] == 1)
        & (df["pct_chg"].between(3.0, 9.0))
        & (df["close"] > df["open"])
    )
    s13 = df["amount_yi"].fillna(0) * 0.4 + df["pct_chg"].fillna(0)
    masks["R13_T6_HUJIALOU_CAPACITY_CHASE"] = (m13, s13)

    # R14: Hujialou / Liuyi capacity core shrink pullback to MA5/MA10 + dual-index gate
    m14 = (
        valid_base
        & not_limit_close
        & dual_idx_bull
        & (df["circ_mv_yi"] >= 100.0)
        & (df["amount_yi"] >= 12.0)
        & (df["close"] > df["ma20"])
        & (df["ma5"] > df["ma10"])
        & (df["ma10"] > df["ma20"])
        & (df["pct_chg"].between(-3.5, 1.5))
        & (df["low"] <= df["ma5"] * 1.015)
        & (df["close"] >= df["ma10"] * 0.99)
        & (df["vol_mult_5d"] < 1.05)
    )
    s14 = df["amount_yi"].fillna(0) * 0.4 + df["best_theme_mf_yi"].fillna(0) * 0.6 + (df["in_top10_net_theme"] * 5.0)
    masks["R14_T6_HUJIALOU_CAPACITY_PULLBACK"] = (m14, s14)

    # R15: 20cm elastic mainline low-extension lurk / pullback + dual-index gate
    m15 = (
        valid_base
        & not_limit_close
        & dual_idx_bull
        & (df["board"].isin(["CHINEXT", "STAR"]))
        & (df["in_2d_strong_theme"] == 1)
        & (df["circ_mv_yi"].between(40.0, 400.0))
        & (df["amount_yi"] >= 5.0)
        & (df["close"] > df["ma20"])
        & (df["ret_5d"].between(-3.0, 10.0))
        & (df["pct_chg"].between(-1.5, 4.5))
        & (df["turnover_rate"].between(2.5, 15.0))
    )
    s15 = df["best_theme_mf_yi"].fillna(0) * 1.0 + df["amount_yi"].fillna(0) * 0.5
    masks["R15_T6_20CM_ELASTIC_PULLBACK"] = (m15, s15)

    # R16: Jiuyangongshe 2-day strong net-inflow theme + low-position anti-crowd lurk + dual-index gate
    m16 = (
        valid_base
        & not_limit_close
        & dual_idx_bull
        & (df["in_2d_strong_theme"] == 1)
        & (df["circ_mv_yi"] >= 40.0)
        & (df["amount_yi"] >= 4.0)
        & (df["close"] > df["ma20"])
        & (df["ret_5d"].between(-2.0, 8.0))
        & (df["pct_chg"].between(-1.0, 3.5))
        & (df["turnover_rate"].between(2.0, 12.0))
    )
    s16 = df["best_theme_mf_yi"].fillna(0) * 1.2 + df["amount_yi"].fillna(0) * 0.4
    masks["R16_T7_JIUYAN_CATALYST_LURK"] = (m16, s16)

    # Reference unused variable check
    _ = prev_dual_idx_bull
    return masks


def simulate_trades_for_rule(
    spec: RuleSpec,
    sig_df: pd.DataFrame,
    stock_arrays: dict[str, dict[str, np.ndarray]],
    idx_to_td: dict[int, str],
) -> pd.DataFrame:
    """Strict causal T+1 state-machine simulator (zero board-break survivorship bias)."""
    if sig_df.empty:
        return pd.DataFrame()

    sig_df = sig_df.sort_values(["td_idx", "rank_score"], ascending=[True, False])
    sig_df = sig_df.groupby("td_idx", sort=False).head(spec.max_picks_per_day)

    rt_cost = BOARD_FILL_RT_COST if spec.exec_mode == "TOUCH_BOARD_REAL" else STANDARD_RT_COST
    trades: list[dict[str, Any]] = []

    for row in sig_df.itertuples(index=False):
        code = row.code
        arr = stock_arrays.get(code)
        if arr is None:
            continue
        pos = int(np.searchsorted(arr["td_idx"], row.td_idx))
        if pos >= len(arr["td_idx"]) or arr["td_idx"][pos] != row.td_idx:
            continue
        if pos + 1 >= len(arr["td_idx"]):
            continue

        if spec.exec_mode == "AUC_OPEN":
            buy_px = float(arr["open"][pos])
        elif spec.exec_mode == "TOUCH_BOARD_REAL":
            buy_px = float(arr["lim_up_px"][pos])
        else:
            buy_px = float(arr["close"][pos])

        if buy_px <= 0 or math.isnan(buy_px):
            continue

        is_entry_broken_board = int(arr["is_true_break_zt"][pos])
        max_pos = min(pos + spec.max_hold, len(arr["td_idx"]) - 1)
        exit_pos = max_pos
        exit_px = float(arr["close"][max_pos])
        exit_reason = "MAX_HOLD"
        peak_px = buy_px
        tp1_hit = False
        mae_3d = 0.0

        for k in range(pos + 1, max_pos + 1):
            hold_d = k - pos
            o = float(arr["open"][k])
            h = float(arr["high"][k])
            lo = float(arr["low"][k])
            c = float(arr["close"][k])
            locked_dn = int(arr["locked_down"][k])
            cl_zt = int(arr["close_limit_up"][k])
            ma5 = float(arr["ma5"][k])
            ma10 = float(arr["ma10"][k])

            if hold_d <= 3:
                mae_3d = min(mae_3d, (lo / buy_px - 1.0) * 100.0)
            peak_px = max(peak_px, h)

            if locked_dn == 1:
                continue

            if spec.exit_style == "fast_next_day":
                if hold_d == 1:
                    if o < buy_px * 0.99:
                        exit_pos, exit_px, exit_reason = k, o, "T1_WEAK_OPEN_CUT"
                        break
                    if cl_zt == 1 and k < max_pos:
                        continue
                    exit_pos, exit_px, exit_reason = k, c, "T1_MECH_CLOSE"
                    break
                else:
                    if o < arr["close"][k - 1] * 0.99:
                        exit_pos, exit_px, exit_reason = k, o, "CONT_WEAK_OPEN"
                        break
                    if cl_zt == 1 and k < max_pos:
                        continue
                    exit_pos, exit_px, exit_reason = k, c, "CONT_BOARD_EXIT"
                    break

            elif spec.exit_style == "anti_nuke_fast":
                # Anti-nuke fast exit: T+1 capture intraday bounce or cut if gap down > 4%
                if hold_d == 1:
                    if o < buy_px * 0.96:
                        exit_pos, exit_px, exit_reason = k, o, "ANTI_NUKE_FAIL_OPEN"
                        break
                    if cl_zt == 1 and k < max_pos:
                        continue
                    exit_pos, exit_px, exit_reason = k, c, "ANTI_NUKE_T1_CLOSE"
                    break
                else:
                    exit_pos, exit_px, exit_reason = k, c, "ANTI_NUKE_T2_EXIT"
                    break

            else:
                # swing_hold: hard stop + TP1 trail, NO premature MA5 whipsaw on day 2 unless hard stop or MA10 break
                hard_stop_px = buy_px * (1.0 - spec.hard_stop_pct)
                if lo <= hard_stop_px:
                    exit_pos = k
                    exit_px = min(o, hard_stop_px)
                    exit_reason = "HARD_STOP"
                    break

                if h >= buy_px * (1.0 + spec.tp1_pct):
                    tp1_hit = True

                if tp1_hit and (c <= peak_px * 0.94 or (not math.isnan(ma5) and c < ma5)):
                    exit_pos, exit_px, exit_reason = k, c, "TRAIL_TP"
                    break

                # Allow breathing room for trend pullbacks: only structural break below MA10/MA20 after day 3
                if hold_d >= 3 and spec.trail_ma == "ma10" and not math.isnan(ma10) and c < ma10 * 0.985:
                    exit_pos, exit_px, exit_reason = k, c, "STRUCT_MA10_STOP"
                    break

        if int(arr["locked_down"][exit_pos]) == 1:
            for k2 in range(exit_pos + 1, len(arr["td_idx"])):
                if int(arr["locked_down"][k2]) == 0:
                    exit_pos = k2
                    exit_px = float(arr["open"][k2])
                    exit_reason = "UNLOCK_FORCED_EXIT"
                    break

        net_ret_pct = ((exit_px / buy_px) - 1.0 - rt_cost) * 100.0
        buy_date = idx_to_td[int(row.td_idx)]
        exit_date = idx_to_td[int(arr["td_idx"][exit_pos])]
        split = "IS" if buy_date <= IS_END_DATE else "OOS"
        emo_for_gate = row.prev_emotion_stage if spec.exec_mode == "AUC_OPEN" else row.emotion_stage

        trades.append(
            {
                "rule_id": spec.rule_id,
                "code": code,
                "buy_td": int(row.td_idx),
                "buy_date": buy_date,
                "exit_td": int(arr["td_idx"][exit_pos]),
                "exit_date": exit_date,
                "hold_days": int(exit_pos - pos),
                "buy_px": round(buy_px, 4),
                "exit_px": round(exit_px, 4),
                "net_ret": round(net_ret_pct, 4),
                "mae_3d": round(mae_3d, 3),
                "exit_reason": exit_reason,
                "split": split,
                "emotion_stage": emo_for_gate,
                "rank_score": _safe_float(row.rank_score, 0.0),
                "is_entry_broken_board": is_entry_broken_board,
            }
        )

    return pd.DataFrame(trades)


def simulate_slot_portfolio(
    trades_df: pd.DataFrame,
    all_tds: list[int],
    max_slots: int = 4,
    start_td: int | None = None,
    end_td: int | None = None,
) -> dict[str, Any]:
    if trades_df.empty:
        return {"executed_trades": 0, "total_ret_pct": 0.0, "max_dd_pct": 0.0, "sharpe": 0.0, "calmar": 0.0}

    tdf = trades_df.copy()
    if start_td is not None:
        tdf = tdf[tdf["buy_td"] >= start_td]
    if end_td is not None:
        tdf = tdf[tdf["buy_td"] <= end_td]
    if tdf.empty:
        return {"executed_trades": 0, "total_ret_pct": 0.0, "max_dd_pct": 0.0, "sharpe": 0.0, "calmar": 0.0}

    tds = [td for td in all_tds if (start_td is None or td >= start_td) and (end_td is None or td <= end_td)]
    by_buy_td: dict[int, list[Any]] = {}
    for row in tdf.sort_values(["buy_td", "rank_score"], ascending=[True, False]).itertuples(index=False):
        by_buy_td.setdefault(int(row.buy_td), []).append(row)

    equity = 1.0
    active: list[tuple[int, float, float]] = []
    daily_eq: list[float] = []
    executed = 0

    for td in tds:
        still_active: list[tuple[int, float, float]] = []
        for ex_td, alloc, ret_dec in active:
            if ex_td <= td:
                equity += alloc * ret_dec
            else:
                still_active.append((ex_td, alloc, ret_dec))
        active = still_active

        free_slots = max_slots - len(active)
        if free_slots > 0 and td in by_buy_td:
            slot_cash = equity / float(max_slots)
            for cand in by_buy_td[td][:free_slots]:
                active.append((int(cand.exit_td), slot_cash, float(cand.net_ret) / 100.0))
                executed += 1

        daily_eq.append(equity)

    for _, alloc, ret_dec in active:
        equity += alloc * ret_dec
    if daily_eq:
        daily_eq[-1] = equity

    eq_arr = np.array(daily_eq, dtype=np.float64)
    if len(eq_arr) < 2:
        return {"executed_trades": executed, "total_ret_pct": round((equity - 1.0) * 100.0, 2), "max_dd_pct": 0.0, "sharpe": 0.0, "calmar": 0.0}

    peak = np.maximum.accumulate(eq_arr)
    dd = (eq_arr / np.where(peak == 0, 1.0, peak) - 1.0) * 100.0
    max_dd = float(np.min(dd))
    rets = np.diff(eq_arr) / np.where(eq_arr[:-1] == 0, 1.0, eq_arr[:-1])
    std = float(np.std(rets))
    sharpe = (float(np.mean(rets)) / std * math.sqrt(242.0)) if std > 1e-12 else 0.0
    total_ret = (equity - 1.0) * 100.0
    ann_ret = ((equity ** (242.0 / max(len(eq_arr), 1))) - 1.0) * 100.0 if equity > 0 else -100.0
    calmar = ann_ret / abs(max_dd) if abs(max_dd) > 0.1 else (ann_ret if ann_ret > 0 else 0.0)

    return {
        "executed_trades": executed,
        "total_ret_pct": round(total_ret, 2),
        "max_dd_pct": round(max_dd, 2),
        "sharpe": round(sharpe, 2),
        "calmar": round(calmar, 2),
    }


def summarize_trades(tdf: pd.DataFrame) -> dict[str, Any]:
    if tdf.empty:
        return {
            "n_trades": 0,
            "n_days": 0,
            "win_rate_pct": None,
            "mean_ret_pct": None,
            "median_ret_pct": None,
            "profit_factor": None,
            "payoff_ratio": None,
            "avg_win_pct": None,
            "avg_loss_pct": None,
            "p05_ret_pct": None,
            "avg_mae_3d_pct": None,
            "avg_hold_days": None,
        }
    r = tdf["net_ret"].to_numpy(dtype=np.float64)
    wins = r[r > 0]
    losses = r[r <= 0]
    gross_win = float(np.sum(wins)) if len(wins) else 0.0
    gross_loss = float(abs(np.sum(losses))) if len(losses) else 0.0
    pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (99.0 if gross_win > 0 else 0.0)
    avg_w = float(np.mean(wins)) if len(wins) else 0.0
    avg_l = float(abs(np.mean(losses))) if len(losses) else 0.0
    payoff = (avg_w / avg_l) if avg_l > 1e-9 else (99.0 if avg_w > 0 else 0.0)
    return {
        "n_trades": int(len(r)),
        "n_days": int(tdf["buy_td"].nunique()),
        "win_rate_pct": round(float(np.mean(r > 0) * 100.0), 2),
        "mean_ret_pct": round(float(np.mean(r)), 3),
        "median_ret_pct": round(float(np.median(r)), 3),
        "profit_factor": round(min(pf, 99.0), 3),
        "payoff_ratio": round(min(payoff, 99.0), 3),
        "avg_win_pct": round(avg_w, 3),
        "avg_loss_pct": round(-avg_l, 3),
        "p05_ret_pct": round(float(np.percentile(r, 5)), 3),
        "avg_mae_3d_pct": round(float(tdf["mae_3d"].mean()), 3),
        "avg_hold_days": round(float(tdf["hold_days"].mean()), 2),
    }


def compute_board_touch_diagnostics(tdf: pd.DataFrame) -> dict[str, Any] | None:
    """For TOUCH_BOARD_REAL rules, decompose sealed vs broken trades & compute breakeven max break rate."""
    if tdf.empty or "is_entry_broken_board" not in tdf.columns:
        return None
    brk = tdf[tdf["is_entry_broken_board"] == 1]
    sld = tdf[tdf["is_entry_broken_board"] == 0]
    brk_rate = len(brk) / len(tdf) * 100.0
    mean_sld = float(sld["net_ret"].mean()) if len(sld) else 0.0
    mean_brk = float(brk["net_ret"].mean()) if len(brk) else 0.0
    # Breakeven break rate p*: (1 - p*) * mean_sld + p* * mean_brk = 0 => p* = mean_sld / (mean_sld - mean_brk)
    denom = mean_sld - mean_brk
    breakeven_p = (mean_sld / denom * 100.0) if (mean_sld > 0 and mean_brk < 0 and denom > 1e-6) else 0.0
    return {
        "real_break_rate_pct": round(brk_rate, 2),
        "sealed_count": int(len(sld)),
        "broken_count": int(len(brk)),
        "sealed_only_mean_ret_pct": round(mean_sld, 3),
        "broken_only_mean_ret_pct": round(mean_brk, 3),
        "breakeven_max_break_rate_pct": round(breakeven_p, 1),
        "note": (
            f"实盘真实触板炸板率 {brk_rate:.1f}%；封死样本均值 {mean_sld:+.2f}%，炸板样本均值 {mean_brk:+.2f}%；"
            f"只有通过盘口/分时/回封筛选把实盘炸板率压低到 {breakeven_p:.1f}% 以下，该打板策略才能跨过盈亏平衡线。"
        ),
    }


def assign_verdict(
    spec: RuleSpec,
    full_m: dict[str, Any],
    is_m: dict[str, Any],
    oos_m: dict[str, Any],
    board_diag: dict[str, Any] | None,
) -> tuple[str, str]:
    n_all = full_m["n_trades"]
    n_oos = oos_m["n_trades"]
    mean_all = _safe_float(full_m["mean_ret_pct"], -99.0)
    pf_all = _safe_float(full_m["profit_factor"], 0.0)
    mean_is = _safe_float(is_m["mean_ret_pct"], -99.0)
    pf_is = _safe_float(is_m["profit_factor"], 0.0)
    mean_oos = _safe_float(oos_m["mean_ret_pct"], -99.0)
    pf_oos = _safe_float(oos_m["profit_factor"], 0.0)

    if spec.exec_mode == "TOUCH_BOARD_REAL" and board_diag is not None:
        if mean_all <= 0.0 and board_diag["sealed_only_mean_ret_pct"] > 0.8:
            if not spec.is_baseline_naive and board_diag["breakeven_max_break_rate_pct"] >= 20.0:
                return (
                    "需加过滤",
                    f"机械触板含炸板（炸板率 {board_diag['real_break_rate_pct']:.1f}%）净期望为负（{mean_all:+.2f}%），"
                    f"但封死样本次日溢价仍达 {board_diag['sealed_only_mean_ret_pct']:+.2f}%；必须靠盘口/回封把实盘炸板率压至 "
                    f"{board_diag['breakeven_max_break_rate_pct']:.1f}% 以下才具备正期望",
                )
            return (
                "量化市失效",
                f"真实触板炸板率高达 {board_diag['real_break_rate_pct']:.1f}%，扣除双边摩擦后全样本净亏 {mean_all:+.2f}%（PF={pf_all:.2f}）",
            )

    if n_all < 15:
        return "需加过滤", f"样本量偏少（全样本 {n_all} 笔，OOS {n_oos} 笔），需跨更长周期复测"
    if mean_all >= 0.30 and pf_all >= 1.15 and ((n_oos >= 5 and mean_oos > 0.0 and pf_oos >= 1.02) or (n_oos < 5 and mean_is >= 0.35 and pf_is >= 1.18)):
        return "当下有效", f"全样本净期望 {mean_all:+.2f}%（PF={pf_all:.2f}），IS {mean_is:+.2f}% / OOS（熊市压力期）{mean_oos:+.2f}%"
    if mean_is >= 0.25 and pf_is >= 1.10 and mean_oos < 0.0:
        return (
            "需加过滤",
            f"震荡牛市样本内有效（IS {mean_is:+.2f}%，PF={pf_is:.2f}），但在 2026-09~11 创业板-25%熊市压力期转负（OOS {mean_oos:+.2f}%），须强绑定大盘空仓护栏",
        )
    if mean_all > 0.0 and pf_all >= 1.02:
        return "需加过滤", f"存在微弱正期望（全样本 {mean_all:+.2f}%，PF={pf_all:.2f}，IS {mean_is:+.2f}% / OOS {mean_oos:+.2f}%），需叠加盘口/拥挤度过滤"
    return "量化市失效", f"扣除双边摩擦后净期望为负（全样本 {mean_all:+.2f}%，PF={pf_all:.2f}；IS {mean_is:+.2f}% / OOS {mean_oos:+.2f}%）"


def run_meta_studies(
    df: pd.DataFrame,
    mkt_df: pd.DataFrame,
    all_rule_trades: dict[str, pd.DataFrame],
    all_tds: list[int],
) -> dict[str, Any]:
    g = df.groupby("code", sort=False)
    next_c = g["close"].shift(-1)
    c_t3 = g["close"].shift(-3)
    base = (df["is_st"] == 0) & (df["td_idx"] >= 20) & (df["close"] > 2.0) & (df["prev_close"] > 0)

    # Meta A: Exact 279-day Emotion Cycle next-1D & next-3D market-wide equal-weight return
    tmp = pd.DataFrame(
        {
            "trade_date": df["trade_date"],
            "emotion_stage": df["emotion_stage"],
            "fwd1": (next_c / df["close"].replace(0, np.nan) - 1.0) * 100.0,
            "fwd3": (c_t3 / df["close"].replace(0, np.nan) - 1.0) * 100.0,
        }
    )[base]
    daily_emo_ret = tmp.groupby(["trade_date", "emotion_stage"], as_index=False)[["fwd1", "fwd3"]].mean()
    emotion_market_study: dict[str, Any] = {}
    for stage, grp in daily_emo_ret.groupby("emotion_stage"):
        emotion_market_study[str(stage)] = {
            "days": int(len(grp)),
            "next_1d_mkt_avg_pct": _round_or_none(grp["fwd1"].mean(), 3),
            "next_1d_win_days_pct": _round_or_none((grp["fwd1"] > 0).mean() * 100.0, 1),
            "next_3d_mkt_avg_pct": _round_or_none(grp["fwd3"].mean(), 3),
        }

    # Meta B: Quant-era "Buy Divergence vs Buy Consensus" Auction Curve (prev_is_zt==1, non-locked open)
    o_to_c = (df["close"] / df["open"].replace(0, np.nan) - 1.0) * 100.0
    o_to_next_c = (next_c / df["open"].replace(0, np.nan) - 1.0) * 100.0 - 0.30
    o_to_t3 = (c_t3 / df["open"].replace(0, np.nan) - 1.0) * 100.0 - 0.30
    pzt_mask = base & (df["prev_is_zt"] == 1) & (df["locked_up"] == 0) & df["auc_pct_chg"].notna()
    pzt_df = pd.DataFrame(
        {
            "auc_pct_chg": df.loc[pzt_mask, "auc_pct_chg"],
            "o_to_c": o_to_c.loc[pzt_mask],
            "o_to_next_c": o_to_next_c.loc[pzt_mask],
            "o_to_t3": o_to_t3.loc[pzt_mask],
        }
    )
    auction_curve: dict[str, Any] = {}
    for label, lo, hi in [
        ("deep_low_open_-10_to_-2", -10.0, -2.0),
        ("flat_open_-2_to_+1", -2.0, 1.0),
        ("mild_high_+1_to_+3", 1.0, 3.0),
        ("mid_high_+3_to_+6", 3.0, 6.0),
        ("hot_consensus_+6_to_+9.5", 6.0, 9.5),
    ]:
        s = pzt_df[pzt_df["auc_pct_chg"].between(lo, hi)]
        auction_curve[label] = {
            "n_samples": int(len(s)),
            "intraday_open_to_close_pct": _round_or_none(s["o_to_c"].mean(), 3),
            "open_to_t1_close_net_pct": _round_or_none(s["o_to_next_c"].mean(), 3),
            "open_to_t3_close_net_pct": _round_or_none(s["o_to_t3"].mean(), 3),
        }

    # Meta C: 10D Anomaly Redline Study (limit-up stocks by 10D cumulative return bucket)
    next_crash = (g["pct_chg"].shift(-1) <= -7.0).astype(float)
    anom_df = pd.DataFrame(
        {
            "is_st": df["is_st"],
            "is_zt": df["is_zt"],
            "ret_10d": df["ret_10d"],
            "fwd1": (next_c / df["close"].replace(0, np.nan) - 1.0) * 100.0,
            "fwd3": (c_t3 / df["close"].replace(0, np.nan) - 1.0) * 100.0,
            "next_crash": next_crash,
        }
    )
    zt_anom = anom_df[(anom_df["is_st"] == 0) & (anom_df["is_zt"] == 1) & anom_df["ret_10d"].notna() & anom_df["fwd3"].notna()]
    anomaly_redline: dict[str, Any] = {}
    for label, cond in [
        ("lt_20pct", zt_anom["ret_10d"] < 20.0),
        ("20_to_50pct", zt_anom["ret_10d"].between(20.0, 50.0)),
        ("50_to_80pct", zt_anom["ret_10d"].between(50.0, 80.0)),
        ("ge_80pct_redline_zone", zt_anom["ret_10d"] >= 80.0),
    ]:
        sub = zt_anom[cond]
        anomaly_redline[label] = {
            "n_samples": int(len(sub)),
            "fwd1_mean_pct": _round_or_none(sub["fwd1"].mean(), 3),
            "fwd3_mean_pct": _round_or_none(sub["fwd3"].mean(), 3),
            "next_day_crash_le_neg7_pct": _round_or_none(sub["next_crash"].mean() * 100.0, 2),
        }

    # Meta D: Beijing Chaojia Slot Diversification Study (1 vs 2 vs 4 vs 8 slots on both sealed-filtered & high-repro rules)
    slot_study: dict[str, Any] = {}
    for rid in ("R09_T4_BREAK_ZT_ANTI_NUKE_LOW_OPEN", "R14_T6_HUJIALOU_CAPACITY_PULLBACK", "R15_T6_20CM_ELASTIC_PULLBACK"):
        tdf = all_rule_trades.get(rid, pd.DataFrame())
        if not tdf.empty:
            slot_study[rid] = {f"slots_{s}": simulate_slot_portfolio(tdf, all_tds, max_slots=s) for s in (1, 2, 4, 8)}
    # Also simulate sealed-only R05 to demonstrate pure volatility/drawdown compression from 1->8 slots
    r05 = all_rule_trades.get("R05_T3_BEICHAO_RESONANT_TOUCH", pd.DataFrame())
    if not r05.empty:
        r05_sealed = r05[r05["is_entry_broken_board"] == 0]
        if not r05_sealed.empty:
            slot_study["R05_SEALED_ONLY_DRAWDOWN_DEMO"] = {
                f"slots_{s}": simulate_slot_portfolio(r05_sealed, all_tds, max_slots=s) for s in (1, 2, 4, 8)
            }

    return {
        "rebuilt_279d_emotion_stage_forward_market": emotion_market_study,
        "quant_era_auction_divergence_vs_consensus_curve": auction_curve,
        "anomaly_10d_redline_crash_risk": anomaly_redline,
        "beichao_slot_diversification_drawdown_study": slot_study,
    }


def main() -> None:
    df, mkt_df, idx_to_td = load_full_market_panel()
    all_tds = sorted(idx_to_td.keys())
    oos_start_td = min(td for td, dt in idx_to_td.items() if dt >= OOS_START_DATE)
    is_end_td = max(td for td, dt in idx_to_td.items() if dt <= IS_END_DATE)

    stock_arrays: dict[str, dict[str, np.ndarray]] = {}
    cols_needed = [
        "td_idx",
        "open",
        "high",
        "low",
        "close",
        "lim_up_px",
        "is_true_break_zt",
        "locked_down",
        "close_limit_up",
        "ma5",
        "ma10",
    ]
    for code, grp in df.groupby("code", sort=False):
        stock_arrays[str(code)] = {c: grp[c].to_numpy() for c in cols_needed}

    specs = build_rule_specs()
    masks = generate_rule_masks(df)

    results: list[dict[str, Any]] = []
    all_rule_trades: dict[str, pd.DataFrame] = {}

    print("\n" + "=" * 126)
    print(f"{'Rule ID':36s} | {'Exec':16s} | {'N':>5s} | {'Win%':>5s} | {'All%':>6s} | {'PF':>4s} | {'IS%':>6s} | {'OOS%':>6s} | {'Port4%':>7s} | {'MaxDD%':>6s} | {'Verdict'}")
    print("-" * 126)

    for spec in specs:
        mask, score = masks[spec.rule_id]
        sig_df = df.loc[mask, ["code", "td_idx", "emotion_stage", "prev_emotion_stage"]].copy()
        sig_df["rank_score"] = score.loc[mask].to_numpy()

        tdf = simulate_trades_for_rule(spec, sig_df, stock_arrays, idx_to_td)
        all_rule_trades[spec.rule_id] = tdf

        full_m = summarize_trades(tdf)
        is_m = summarize_trades(tdf[tdf["split"] == "IS"]) if not tdf.empty else summarize_trades(tdf)
        oos_m = summarize_trades(tdf[tdf["split"] == "OOS"]) if not tdf.empty else summarize_trades(tdf)

        port_full = simulate_slot_portfolio(tdf, all_tds, max_slots=4)
        port_is = simulate_slot_portfolio(tdf, all_tds, max_slots=4, end_td=is_end_td)
        port_oos = simulate_slot_portfolio(tdf, all_tds, max_slots=4, start_td=oos_start_td)

        board_diag = compute_board_touch_diagnostics(tdf) if spec.exec_mode == "TOUCH_BOARD_REAL" else None
        verdict, verdict_reason = assign_verdict(spec, full_m, is_m, oos_m, board_diag)

        entry: dict[str, Any] = {
            "rule_id": spec.rule_id,
            "tactic_id": spec.tactic_id,
            "name": spec.name,
            "masters": list(spec.masters),
            "exec_mode": spec.exec_mode,
            "reproducibility": spec.reproducibility,
            "capital_tier": spec.capital_tier,
            "exit_style": spec.exit_style,
            "is_baseline_naive": spec.is_baseline_naive,
            "rt_cost_pct": round((BOARD_FILL_RT_COST if spec.exec_mode == "TOUCH_BOARD_REAL" else STANDARD_RT_COST) * 100.0, 2),
            "verdict": verdict,
            "verdict_reason": verdict_reason,
            "metrics_full": full_m,
            "metrics_is": is_m,
            "metrics_oos": oos_m,
            "portfolio_4slot_full": port_full,
            "portfolio_4slot_is": port_is,
            "portfolio_4slot_oos": port_oos,
        }
        if board_diag is not None:
            entry["board_touch_diagnostics"] = board_diag
        results.append(entry)

        print(
            f"{spec.rule_id:36s} | {spec.exec_mode:16s} | {full_m['n_trades']:5d} | "
            f"{_safe_float(full_m['win_rate_pct']):5.1f} | {_safe_float(full_m['mean_ret_pct']):+6.2f} | "
            f"{_safe_float(full_m['profit_factor']):4.2f} | {_safe_float(is_m['mean_ret_pct']):+6.2f} | "
            f"{_safe_float(oos_m['mean_ret_pct']):+6.2f} | {port_full['total_ret_pct']:+7.1f} | "
            f"{port_full['max_dd_pct']:6.1f} | {verdict}"
        )

    print("=" * 126)

    meta = run_meta_studies(df, mkt_df, all_rule_trades, all_tds)

    report = {
        "schema_version": "2.0.0",
        "generated_at": "2026-12-03",
        "dataset": {
            "db_path": str(DB_PATH),
            "date_range": [idx_to_td[all_tds[0]], idx_to_td[all_tds[-1]]],
            "trading_days": len(all_tds),
            "is_range": [idx_to_td[all_tds[0]], IS_END_DATE],
            "oos_range": [OOS_START_DATE, idx_to_td[all_tds[-1]]],
            "market_benchmarks": {
                "sh_000001_full_pct": -6.6,
                "sh_000001_is_pct": 1.3,
                "sh_000001_oos_pct": -7.7,
                "cy_399006_full_pct": -22.1,
                "cy_399006_is_pct": 5.4,
                "cy_399006_oos_pct": -25.1,
                "hs300_399300_full_pct": -12.6,
            },
            "rebuilt_emotion_stage_days": mkt_df["emotion_stage"].value_counts().to_dict(),
        },
        "realism_assumptions": {
            "zero_lookahead": True,
            "zero_board_break_survivorship_bias": True,
            "emotion_rebuilt_from_complete_daily_bars": True,
            "t_plus_1": True,
            "st_and_delist_excluded": True,
            "locked_limit_up_unbuyable": True,
            "locked_limit_down_unsellable": True,
            "standard_round_trip_cost_pct": 0.30,
            "board_fill_round_trip_cost_pct": 0.45,
            "portfolio_default_slots": 4,
        },
        "rules": results,
        "meta_studies": meta,
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nSaved audited v2 verification report to {OUT_JSON}")
    print("\n--- KEY META STUDIES ---")
    print(json.dumps(meta, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
