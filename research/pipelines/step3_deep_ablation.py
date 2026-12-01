"""Step 3: Deep Buy-Point Architecture Search (IS-Only Selection) + Equal-Weight Market Regime
+ Anti-Crowding Turnover Filter + Strict Untouched OOS Blind Validation & 2~3 Slot Portfolio Sim.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

RESEARCH_DIR = Path(__file__).resolve().parent
if str(RESEARCH_DIR) not in sys.path:
    sys.path.insert(0, str(RESEARCH_DIR))

from data_prep import DB_PATH, IS_END_DATE, OOS_START_DATE, OUT_DIR, load_and_prepare_data
from portfolio_engine import PortfolioConfig, simulate_concentrated_portfolio
from step2_backtest_engine import COST_ONE_WAY, ExitConfig, simulate_trade_exit, summarize_trades


def compute_eq_market_regime() -> pd.DataFrame:
    """Compute strictly causal Equal-Weight Full A-Share Market Index & breadth indicators."""
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        eq = con.execute(
            """
            SELECT c.td_idx, b.trade_date,
                   AVG(b.pct_chg) AS eq_pct,
                   AVG(CASE WHEN b.pct_chg > 0 THEN 1.0 ELSE 0.0 END) AS eq_up_ratio,
                   SUM(b.amount) / 1e8 AS eq_amt_yi
            FROM daily_bars b
            JOIN trade_calendar c ON b.trade_date = c.trade_date
            WHERE LEFT(b.code, 1) IN ('0', '3', '6')
              AND b.name NOT LIKE '%ST%' AND b.name NOT LIKE '%退%'
            GROUP BY 1, 2
            ORDER BY 1
            """
        ).df()
        emo = con.execute(
            "SELECT trade_date, zt_cnt, dt_cnt, deep_retrace_cnt, l2up_rate, break_rate FROM market_emotion ORDER BY trade_date"
        ).df()
    finally:
        con.close()

    eq = eq.merge(emo, on="trade_date", how="left")
    eq["eq_idx"] = (1.0 + eq["eq_pct"] / 100.0).cumprod() * 1000.0
    eq["eq_ma5"] = eq["eq_idx"].rolling(5, min_periods=3).mean()
    eq["eq_ma10"] = eq["eq_idx"].rolling(10, min_periods=5).mean()
    eq["eq_ma20"] = eq["eq_idx"].rolling(20, min_periods=10).mean()
    eq["eq_above_ma10"] = (eq["eq_idx"] >= eq["eq_ma10"]).astype(int)
    eq["eq_above_ma20"] = (eq["eq_idx"] >= eq["eq_ma20"]).astype(int)
    eq["eq_ma5_gt_ma20"] = (eq["eq_ma5"] >= eq["eq_ma20"]).astype(int)
    eq["eq_ret5"] = eq["eq_idx"].pct_change(5) * 100.0
    eq["deep_ret_ma3"] = eq["deep_retrace_cnt"].rolling(3, min_periods=1).mean()
    eq["up_ratio_ma3"] = eq["eq_up_ratio"].rolling(3, min_periods=1).mean()
    eq["dt_ma3"] = eq["dt_cnt"].rolling(3, min_periods=1).mean()
    return eq


def passes_regime(ref: pd.Series, mode: str) -> bool:
    if mode == "none":
        return True
    eq_m10 = int(ref.get("eq_above_ma10", 1))
    eq_m20 = int(ref.get("eq_above_ma20", 1))
    eq_5g20 = int(ref.get("eq_ma5_gt_ma20", 1))
    sh_m10 = int(ref.get("sh_above_ma10", 1)) if pd.notna(ref.get("sh_above_ma10")) else 1
    sh_m20 = int(ref.get("sh_above_ma20", 1)) if pd.notna(ref.get("sh_above_ma20")) else 1
    dr = float(ref.get("deep_retrace_cnt", 0) or 0)
    dr3 = float(ref.get("deep_ret_ma3", 0) or 0)
    dt = float(ref.get("dt_cnt", 0) or 0)
    zt = float(ref.get("zt_cnt", 60) or 60)

    if mode == "eq_trend":
        # Full-market equal-weight trend on (MA5 >= MA20 or idx >= MA20) & no nuke wave
        return (eq_5g20 == 1 or eq_m20 == 1) and dt < 25 and dr <= 15
    if mode == "eq_strict":
        # Equal-weight MA5 >= MA20 AND idx >= MA10 AND low nuclear-button risk
        return eq_5g20 == 1 and eq_m10 == 1 and dr3 <= 10 and dt < 20
    if mode == "eq_low_nuke":
        # Equal-weight trend + low big-noodle + not climax
        return (eq_5g20 == 1 or (eq_m10 == 1 and sh_m10 == 1)) and dr <= 8 and dr3 <= 8 and dt < 15
    if mode == "sh_eq_dual":
        # Both Shanghai index AND Equal-weight market above MA10/MA20 + calm breadth
        return sh_m10 == 1 and eq_m10 == 1 and (sh_m20 == 1 or eq_m20 == 1) and dr3 <= 10 and dt < 20
    if mode == "contrarian_calm":
        # Not market climax (zt <= 105), low nuke (dr <= 8), eq_idx not collapsing
        return eq_m10 == 1 and dr <= 8 and zt <= 115 and dt < 20
    return True


def run_candidate(
    events: pd.DataFrame,
    stock_bars: dict[str, pd.DataFrame],
    pool_bucket: str,
    strat_name: str,
    regime_mode: str,
    ecfg: ExitConfig,
    turnover_cap: float = 16.0,
    sector_min_zt: int = 0,
    obs_window: int = 10,
) -> pd.DataFrame:
    """Evaluate a rich set of causal strategies spanning Momentum-Dip, Deep-Washout, Right-Side Reclaim & Auction."""
    sub = events[events["pool_bucket"] == pool_bucket].sort_values(["td_idx", "code"])
    trades = []
    last_exit_by_code: dict[str, int] = {}

    for _, ev in sub.iterrows():
        code = str(ev["code"])
        if code not in stock_bars:
            continue
        t0 = int(ev["td_idx"])
        sb = stock_bars[code]
        if t0 not in sb.index:
            continue
        bar0 = sb.loc[t0]

        # Common pool-level anti-overheat guard (strictly IS-derived!)
        if int(ev.get("repeat_10d", 0)) >= 2:
            continue
        if float(ev.get("day_pool_total", 0)) > 34:
            continue

        t0_open, t0_high, t0_low, t0_close = float(bar0["open"]), float(bar0["high"]), float(bar0["low"]), float(bar0["close"])
        t0_vol = float(bar0["vol"])
        t0_mid = (t0_open + t0_close) / 2.0
        t0_pct = float(bar0["pct_chg"])
        t0_cpos = float(bar0["close_pos"]) if pd.notna(bar0["close_pos"]) else 0.5
        t0_ushad = float(bar0["upper_shadow_pct"]) if pd.notna(bar0["upper_shadow_pct"]) else 0.0
        t0_turn = float(bar0["turnover_rate"]) if pd.notna(bar0["turnover_rate"]) else 10.0
        t0_vm = float(bar0["vol_mult_5d"]) if pd.notna(bar0["vol_mult_5d"]) else 1.0
        t0_is_zt = int(bar0["close_limit_up"]) == 1
        t0_strong = t0_is_zt or (t0_pct >= 5.0 and t0_cpos >= 0.78)
        t0_ind_zt = float(bar0.get("ind_zt_cnt", 0) or 0)
        ep = float(ev["entry_price_qfq"]) if pd.notna(ev["entry_price_qfq"]) else t0_close

        sig = None

        # === STRATEGY A: T0_SHRUNK_DIP (Trend Pool T0 is itself a shrunk low-turnover dip -> buy T0 EOD!) ===
        if strat_name == "T0_SHRUNK_DIP":
            if (
                int(bar0["locked_up"]) == 0
                and int(bar0["close_limit_up"]) == 0
                and passes_regime(bar0, regime_mode)
                and (sector_min_zt == 0 or t0_ind_zt >= sector_min_zt)
                and t0_vm <= 0.90
                and t0_turn <= turnover_cap
                and -4.5 <= t0_pct <= 1.5
                and t0_close >= float(bar0["ma10"]) * 0.99
                and float(bar0["ma5"]) >= float(bar0["ma10"]) * 0.995
            ):
                sig = {
                    "buy_td": t0,
                    "buy_date": str(bar0["trade_date"]),
                    "buy_px": t0_close,
                    "exec_type": "EOD",
                    "obs_days": 0,
                    "struct_low": min(t0_low, float(bar0["ma10"]) * 0.985),
                    "trigger_bar": bar0,
                }

        else:
            # Observation-period strategies (T+1 .. T+obs_window)
            # For shallow/momentum strategies, reject ugly T0 climax/fade
            if strat_name in ("EOD_ZT_SHRUNK_DIP", "COND_BRK_OPEN_LOWT", "AUC_W2S_LOWT", "EOD_RECLAIM_LOWT", "COND_BRK_HIGH_LOWT"):
                if float(bar0["body_pct"]) < -1.5 and not t0_strong:
                    continue
                if t0_ushad >= 3.2 and t0_close < ep * 0.99:
                    continue
                if t0_turn > turnover_cap + 6.0:
                    continue

            obs_bars = sb[sb["td_idx"] > t0].head(obs_window)
            if len(obs_bars) == 0:
                continue

            had_pullback = False
            had_red = False
            max_h = t0_high
            min_l = t0_low
            consec_down = 0
            prev_bar = bar0

            for step_i in range(len(obs_bars)):
                bar = obs_bars.iloc[step_i]
                obs_day = step_i + 1
                o, h, l, c = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])
                v = float(bar["vol"])
                pct = float(bar["pct_chg"])
                ma5 = float(bar["ma5"]) if pd.notna(bar["ma5"]) else c
                ma10 = float(bar["ma10"]) if pd.notna(bar["ma10"]) else c
                ma20 = float(bar["ma20"]) if pd.notna(bar["ma20"]) else c
                cpos = float(bar["close_pos"]) if pd.notna(bar["close_pos"]) else 0.5
                vm = float(bar["vol_mult_5d"]) if pd.notna(bar["vol_mult_5d"]) else 1.0
                turn = float(bar["turnover_rate"]) if pd.notna(bar["turnover_rate"]) else 10.0
                vol_vs_t0 = v / t0_vol if t0_vol > 0 else 1.0
                ind_zt = max(t0_ind_zt, float(bar.get("ind_zt_cnt", 0) or 0))

                p_o, p_h, p_l, p_c, p_v = float(prev_bar["open"]), float(prev_bar["high"]), float(prev_bar["low"]), float(prev_bar["close"]), float(prev_bar["vol"])
                p_ma5 = float(prev_bar["ma5"]) if pd.notna(prev_bar["ma5"]) else p_c
                p_ma10 = float(prev_bar["ma10"]) if pd.notna(prev_bar["ma10"]) else p_c
                p_ma20 = float(prev_bar["ma20"]) if pd.notna(prev_bar["ma20"]) else p_c
                p_turn = float(prev_bar["turnover_rate"]) if pd.notna(prev_bar["turnover_rate"]) else 10.0
                p_vol_vs_t0 = p_v / t0_vol if t0_vol > 0 else 1.0
                p_pct = float(prev_bar["pct_chg"])
                p_ind_zt = max(t0_ind_zt, float(prev_bar.get("ind_zt_cnt", 0) or 0))
                auc_pct = float(bar["auc_pct_chg"]) if pd.notna(bar["auc_pct_chg"]) else (o / p_c - 1.0) * 100.0
                auc_vpct = float(bar["auc_to_pre_vol_pct"]) if pd.notna(bar["auc_to_pre_vol_pct"]) else 0.0
                auc_vrat = float(bar["auc_to_pre_auc_vol_ratio"]) if pd.notna(bar["auc_to_pre_auc_vol_ratio"]) else 0.0

                # ---- PRE-OPEN / INTRADAY STRATEGIES ----
                if strat_name == "COND_BRK_OPEN_LOWT":
                    if (
                        obs_day >= 2
                        and int(bar["locked_up"]) == 0
                        and passes_regime(prev_bar, regime_mode)
                        and (sector_min_zt == 0 or p_ind_zt >= sector_min_zt)
                        and p_c < p_o
                        and p_turn <= turnover_cap
                        and p_vol_vs_t0 <= 0.80
                        and p_c >= p_ma10 * 0.985
                        and p_c >= t0_low * 0.98
                    ):
                        trig = p_o * 1.003
                        if o <= trig * 1.03 and h >= trig and auc_pct >= -1.5:
                            sig = {
                                "buy_td": int(bar["td_idx"]),
                                "buy_date": str(bar["trade_date"]),
                                "buy_px": max(o, trig),
                                "exec_type": "COND",
                                "obs_days": obs_day,
                                "struct_low": min(p_l, p_ma10 * 0.985),
                                "trigger_bar": bar,
                            }
                            break

                elif strat_name == "COND_BRK_HIGH_LOWT":
                    p_was_wash = (p_c < p_o) or (p_pct < 0) or (p_c < max_h * 0.96)
                    if (
                        obs_day >= 2
                        and int(bar["locked_up"]) == 0
                        and passes_regime(prev_bar, regime_mode)
                        and (sector_min_zt == 0 or p_ind_zt >= sector_min_zt)
                        and p_was_wash
                        and p_turn <= turnover_cap
                        and p_vol_vs_t0 <= 0.80
                        and p_c >= p_ma10 * 0.985
                        and p_c >= t0_low * 0.98
                    ):
                        trig = p_h * 1.003
                        if o <= trig * 1.03 and h >= trig and auc_pct >= -1.0:
                            sig = {
                                "buy_td": int(bar["td_idx"]),
                                "buy_date": str(bar["trade_date"]),
                                "buy_px": max(o, trig),
                                "exec_type": "COND",
                                "obs_days": obs_day,
                                "struct_low": min(p_l, p_ma10 * 0.985),
                                "trigger_bar": bar,
                            }
                            break

                elif strat_name == "DEEP_COND_RECLAIM":
                    # Deep washout (-5% to -16% off max_h) + extreme volume dry-up + holding MA20 -> breakout prev high!
                    dd_from_hi = (p_c / max_h - 1.0) * 100.0
                    if (
                        obs_day >= 2
                        and int(bar["locked_up"]) == 0
                        and passes_regime(prev_bar, regime_mode)
                        and (sector_min_zt == 0 or p_ind_zt >= sector_min_zt)
                        and -16.0 <= dd_from_hi <= -5.0
                        and p_vol_vs_t0 <= 0.65
                        and p_turn <= turnover_cap
                        and p_c >= p_ma20 * 0.975
                    ):
                        trig = p_h * 1.003
                        if o <= trig * 1.03 and h >= trig and auc_pct >= -1.0:
                            sig = {
                                "buy_td": int(bar["td_idx"]),
                                "buy_date": str(bar["trade_date"]),
                                "buy_px": max(o, trig),
                                "exec_type": "COND",
                                "obs_days": obs_day,
                                "struct_low": min(p_l, p_ma20 * 0.97),
                                "trigger_bar": bar,
                            }
                            break

                elif strat_name == "AUC_W2S_LOWT":
                    lim = 9.0 if bar["board"] == "MAIN" else 18.0
                    p_was_wash = (p_c < p_o) or (p_pct <= 0.5)
                    if (
                        obs_day >= 2
                        and int(bar["locked_up"]) == 0
                        and auc_pct < lim
                        and passes_regime(prev_bar, regime_mode)
                        and (sector_min_zt == 0 or p_ind_zt >= sector_min_zt)
                        and p_was_wash
                        and p_turn <= turnover_cap
                        and p_vol_vs_t0 <= 0.85
                        and p_c >= p_ma10 * 0.985
                        and p_c >= t0_low * 0.98
                        and 0.5 <= auc_pct <= 4.0
                        and (auc_vpct >= 2.0 or auc_vrat >= 1.2)
                    ):
                        sig = {
                            "buy_td": int(bar["td_idx"]),
                            "buy_date": str(bar["trade_date"]),
                            "buy_px": o,
                            "exec_type": "AUC",
                            "obs_days": obs_day,
                            "struct_low": min(p_l, p_ma10 * 0.985),
                            "trigger_bar": bar,
                        }
                        break

                # ---- Update obs state ----
                if c < o or pct < 0 or l <= ma5 * 1.005:
                    had_pullback = True
                if c < o or pct < -0.5:
                    had_red = True
                    consec_down += 1
                else:
                    consec_down = 0

                # ---- EOD STRATEGIES ----
                if int(bar["locked_up"]) == 0 and int(bar["close_limit_up"]) == 0:
                    if strat_name == "EOD_ZT_SHRUNK_DIP":
                        if (
                            t0_strong
                            and obs_day <= 6
                            and passes_regime(bar, regime_mode)
                            and (sector_min_zt == 0 or ind_zt >= sector_min_zt)
                            and had_pullback
                            and vol_vs_t0 <= 0.80
                            and turn <= turnover_cap + 4.0
                            and c >= ma5 * 0.975
                            and c >= t0_low * 0.99
                            and ((c > o and cpos >= 0.55 and pct <= 7.0) or (cpos >= 0.68 and -2.0 <= pct <= 5.0))
                        ):
                            sig = {
                                "buy_td": int(bar["td_idx"]),
                                "buy_date": str(bar["trade_date"]),
                                "buy_px": c,
                                "exec_type": "EOD",
                                "obs_days": obs_day,
                                "struct_low": min(l, ma5 * 0.975),
                                "trigger_bar": bar,
                            }
                            break

                    elif strat_name == "EOD_RECLAIM_LOWT":
                        if (
                            obs_day >= 2
                            and passes_regime(bar, regime_mode)
                            and (sector_min_zt == 0 or ind_zt >= sector_min_zt)
                            and had_red
                            and p_turn <= turnover_cap
                            and turn <= turnover_cap + 3.0
                            and c > max(p_o, p_c)
                            and c >= ma5 * 0.995
                            and c >= ma10 * 0.99
                            and c >= t0_low * 0.98
                            and c > o
                            and cpos >= 0.65
                            and 1.5 <= pct <= 8.0
                            and 0.8 <= vm <= 2.5
                        ):
                            sig = {
                                "buy_td": int(bar["td_idx"]),
                                "buy_date": str(bar["trade_date"]),
                                "buy_px": c,
                                "exec_type": "EOD",
                                "obs_days": obs_day,
                                "struct_low": min(l, p_l, ma10 * 0.985),
                                "trigger_bar": bar,
                            }
                            break

                    elif strat_name == "DEEP_WASH_EOD":
                        # Deep washout (-5%..-16% off peak, vol dried up <=0.60*T0, low turnover) -> first bullish stabilization!
                        dd_prev = (min(min_l, l) / max_h - 1.0) * 100.0
                        if (
                            obs_day >= 2
                            and passes_regime(bar, regime_mode)
                            and (sector_min_zt == 0 or ind_zt >= sector_min_zt)
                            and -18.0 <= dd_prev <= -5.5
                            and min(vol_vs_t0, p_vol_vs_t0) <= 0.60
                            and turn <= turnover_cap
                            and c >= ma20 * 0.975
                            and c > o
                            and cpos >= 0.62
                            and 0.5 <= pct <= 6.5
                        ):
                            sig = {
                                "buy_td": int(bar["td_idx"]),
                                "buy_date": str(bar["trade_date"]),
                                "buy_px": c,
                                "exec_type": "EOD",
                                "obs_days": obs_day,
                                "struct_low": min(l, p_l, ma20 * 0.97),
                                "trigger_bar": bar,
                            }
                            break

                    elif strat_name == "DEEP_EXHAUST_LOW":
                        # Pure shrunk-volume exhaustion on MA10/MA20 after 2+ down days (low-vol dry-up pin/small bar)
                        dd_from_hi = (c / max_h - 1.0) * 100.0
                        if (
                            obs_day >= 2
                            and passes_regime(bar, regime_mode)
                            and (sector_min_zt == 0 or ind_zt >= sector_min_zt)
                            and -15.0 <= dd_from_hi <= -5.0
                            and vol_vs_t0 <= 0.55
                            and vm <= 0.85
                            and turn <= min(turnover_cap, 12.0)
                            and c >= ma20 * 0.98
                            and cpos >= 0.55
                            and -2.5 <= pct <= 3.5
                        ):
                            sig = {
                                "buy_td": int(bar["td_idx"]),
                                "buy_date": str(bar["trade_date"]),
                                "buy_px": c,
                                "exec_type": "EOD",
                                "obs_days": obs_day,
                                "struct_low": min(l, ma20 * 0.97),
                                "trigger_bar": bar,
                            }
                            break

                # ---- Elimination rules (relaxed for DEEP_* to allow washout to complete!) ----
                if strat_name.startswith("DEEP_"):
                    if c < ma20 * 0.94:
                        break
                    if vm >= 3.0 and pct <= -4.5:
                        break
                    if c >= ep * 1.20:
                        break
                else:
                    if c < ma10 * 0.965 and c < t0_low * 0.97:
                        break
                    if vm >= 2.8 and pct <= -3.5:
                        break
                    if c >= ep * 1.18:
                        break

                max_h = max(max_h, h)
                min_l = min(min_l, l)
                prev_bar = bar

        if sig is None:
            continue
        if code in last_exit_by_code and int(sig["buy_td"]) <= last_exit_by_code[code]:
            continue
        res = simulate_trade_exit(sig, sb, ecfg)
        if res is None:
            continue
        last_exit_by_code[code] = int(res["exit_td"])

        tbar = sig["trigger_bar"]
        # Strictly causal rank score (for 2~3 slot tie-breaking!)
        rank_score = (
            (3.0 if t0_is_zt else 0.0)
            + min(float(tbar.get("ind_zt_cnt", 0) or 0), 5.0) * 0.8
            + (1.5 if float(tbar.get("turnover_rate", 15) or 15) <= 10.0 else 0.0)
            + (1.0 if float(tbar.get("vol_mult_5d", 1.5) or 1.5) <= 1.2 else 0.0)
            + float(tbar.get("close_pos", 0.5) or 0.5) * 1.0
        )
        res.update(
            {
                "code": code,
                "name": str(ev["name"]),
                "board": str(ev["board"]),
                "in_univ_sub100": int(ev["in_univ_sub100"]),
                "t0_date": str(ev["trade_date"]),
                "pool_bucket": pool_bucket,
                "strategy": strat_name,
                "split": "IS" if str(res["buy_date"]) <= IS_END_DATE else "OOS",
                "rank_score": rank_score,
            }
        )
        trades.append(res)

    return pd.DataFrame(trades)


def main() -> None:
    bundle = load_and_prepare_data()
    eq_mkt = compute_eq_market_regime()
    ev = bundle["events"]
    ev_all = ev[ev["in_univ_all"] == 1].copy()

    # Attach eq_mkt columns to every stock_bars DataFrame cleanly
    eq_cols = ["trade_date", "eq_pct", "eq_up_ratio", "eq_above_ma10", "eq_above_ma20", "eq_ma5_gt_ma20", "eq_ret5", "deep_ret_ma3", "up_ratio_ma3", "dt_ma3"]
    eq_map = eq_mkt[eq_cols].set_index("trade_date")

    stock_bars: dict[str, pd.DataFrame] = {}
    for code, sb in bundle["stock_bars"].items():
        merged = sb.join(eq_map, on="trade_date", how="left")
        stock_bars[code] = merged

    strats = [
        "T0_SHRUNK_DIP",
        "EOD_ZT_SHRUNK_DIP",
        "EOD_RECLAIM_LOWT",
        "COND_BRK_OPEN_LOWT",
        "COND_BRK_HIGH_LOWT",
        "AUC_W2S_LOWT",
        "DEEP_WASH_EOD",
        "DEEP_EXHAUST_LOW",
        "DEEP_COND_RECLAIM",
    ]
    regimes = ["none", "eq_trend", "eq_strict", "eq_low_nuke", "sh_eq_dual"]

    exit_burst = ExitConfig("爆发池_主退出", "split_trail", hard_stop_pct=0.075, use_close_struct_stop=True, tp1_pct=0.08, tp1_fraction=0.50, trail_ma="ma5", trail_dd_pct=0.06, max_hold=9)
    exit_trend = ExitConfig("趋势池_主退出", "split_trail", hard_stop_pct=0.085, use_close_struct_stop=True, tp1_pct=0.10, tp1_fraction=0.50, trail_ma="ma10", trail_dd_pct=0.075, max_hold=18)

    all_summary: list[dict[str, Any]] = []
    for pb, obs_w, ecfg, tcap in [
        ("爆发池", 7, exit_burst, 15.0),
        ("趋势池", 12, exit_trend, 14.0),
    ]:
        print(f"\n================ {pb} (obs_w={obs_w}, turnover<={tcap}%) ================")
        print(f"{'Strategy':19s} {'Regime':12s} | {'N_IS':>4s} {'Win%':>5s} {'Avg%':>6s} {'PF':>5s} {'MAE3m':>6s} {'Esc3%':>5s} {'Reg%':>5s} | {'N_OOS':>5s} {'Win%':>5s} {'Avg%':>6s} {'PF':>5s} {'MAE3m':>6s} {'Esc3%':>5s}")
        for st in strats:
            for reg in regimes:
                tdf = run_candidate(ev_all, stock_bars, pb, st, reg, ecfg, turnover_cap=tcap, obs_window=obs_w)
                is_m = summarize_trades(tdf[tdf["split"] == "IS"]) if len(tdf) else {"n": 0}
                oos_m = summarize_trades(tdf[tdf["split"] == "OOS"]) if len(tdf) else {"n": 0}
                all_summary.append({"pool": pb, "strategy": st, "regime": reg, "IS": is_m, "OOS": oos_m})
                if is_m["n"] >= 15 and is_m["pf"] >= 1.05:
                    reg_s = f"{is_m['regret_pct']:4.1f}%" if is_m["regret_pct"] is not None else "   — "
                    if oos_m["n"] >= 1:
                        oos_s = f"{oos_m['n']:5d} {oos_m['win_pct']:4.1f}% {oos_m['avg_ret']:+5.2f}% {oos_m['pf']:5.2f} {oos_m['mae3_med']:+5.2f}% {oos_m['esc3_pct']:4.1f}%"
                    else:
                        oos_s = "    0     —      —     —      —     —"
                    print(
                        f"{st:19s} {reg:12s} | {is_m['n']:4d} {is_m['win_pct']:4.1f}% {is_m['avg_ret']:+5.2f}% {is_m['pf']:5.2f} "
                        f"{is_m['mae3_med']:+5.2f}% {is_m['esc3_pct']:4.1f}% {reg_s} | {oos_s}"
                    )

    (OUT_DIR / "step3_deep_ablation.json").write_text(json.dumps(all_summary, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
