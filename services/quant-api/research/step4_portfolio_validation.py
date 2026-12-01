"""Step 4: Concentrated 2~3 Slot Portfolio Validation (IS vs OOS, Universe A vs Universe B).

Compares:
  0. Naive Pain-Mirror Baselines (Chase T0 -6% stop, First-Red -6% stop) in 2~3 slots
  1. Burst Pool Upgraded State Machine (Low-Dist MA20 + Low-Turnover + EOD Reclaim / Deep Wash + Dual-MA20 Gate)
  2. Trend Pool Upgraded State Machine (T0 Shrunk Dip / T0-ZT Shrunk Dip / EOD Reclaim + Dual-MA20 Gate)
  3. Unified Multi-Pool Concentrated System (2-slot & 3-slot with strict Top-1/Top-2 ranking & exit comparison)

All outputs saved cleanly to services/quant-api/data/research_cache/step4_portfolio_validation.json.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

RESEARCH_DIR = Path(__file__).resolve().parent
if str(RESEARCH_DIR) not in sys.path:
    sys.path.insert(0, str(RESEARCH_DIR))

from data_prep import IS_END_DATE, OOS_START_DATE, OUT_DIR, load_and_prepare_data
from portfolio_engine import PortfolioConfig, simulate_concentrated_portfolio
from step2_backtest_engine import COST_ONE_WAY, ExitConfig, simulate_trade_exit, summarize_trades
from step3_deep_ablation import compute_eq_market_regime


def passes_dual_ma20_gate(ref: pd.Series, mode: str) -> bool:
    """Strictly causal macro + equal-weight market gate."""
    if mode == "none":
        return True
    eq_m10 = int(ref.get("eq_above_ma10", 1))
    eq_m20 = int(ref.get("eq_above_ma20", 1))
    eq_5g20 = int(ref.get("eq_ma5_gt_ma20", 1))
    sh_m10 = int(ref.get("sh_above_ma10", 1)) if pd.notna(ref.get("sh_above_ma10")) else 1
    sh_m20 = int(ref.get("sh_above_ma20", 1)) if pd.notna(ref.get("sh_above_ma20")) else 1
    cy_m10 = int(ref.get("cy_above_ma10", 1)) if pd.notna(ref.get("cy_above_ma10")) else 1
    dr = float(ref.get("deep_retrace_cnt", 0) or 0)
    dr3 = float(ref.get("deep_ret_ma3", 0) or 0)
    dt = float(ref.get("dt_cnt", 0) or 0)

    if mode == "eq_strict":
        return eq_5g20 == 1 and eq_m10 == 1 and dr3 <= 10 and dt < 20
    if mode == "dual_ma20":
        # Textbook macro gate: both equal-weight full market AND Shanghai index in 20d uptrend + low nuke
        return eq_m20 == 1 and eq_5g20 == 1 and sh_m20 == 1 and dr3 <= 8 and dt < 18
    if mode == "triple_gate":
        # Equal-weight MA20 + SH MA20 + CY MA10 + calm nuke (<8)
        return eq_m20 == 1 and eq_5g20 == 1 and sh_m20 == 1 and cy_m10 == 1 and dr <= 8 and dr3 <= 8 and dt < 15
    return True


def generate_baseline_trades(
    events: pd.DataFrame,
    stock_bars: dict[str, pd.DataFrame],
    mode: str,
    pool_filter: list[str],
    stop_pct: float = 0.06,
    tp_pct: float = 0.18,
    max_hold: int = 12,
) -> pd.DataFrame:
    """Generate trade list for pain-mirror baselines so they run through the EXACT same 2~3 slot portfolio engine!"""
    sub = events[events["pool_bucket"].isin(pool_filter)].sort_values(["td_idx", "entry_hhmm", "code"])
    ecfg = ExitConfig(f"baseline_{mode}", "fixed", hard_stop_pct=stop_pct, use_close_struct_stop=False, fixed_tp_pct=tp_pct, max_hold=max_hold)
    rows = []
    last_exit: dict[str, int] = {}

    for _, ev in sub.iterrows():
        code = str(ev["code"])
        if code not in stock_bars:
            continue
        sb = stock_bars[code]
        t0 = int(ev["td_idx"])
        if t0 not in sb.index:
            continue
        bar0 = sb.loc[t0]

        if mode == "chase_t0":
            if int(bar0["locked_up"]) == 1:
                continue
            ep = float(ev["entry_price_qfq"]) if pd.notna(ev["entry_price_qfq"]) else float(bar0["close"])
            sig = {"buy_td": t0, "buy_date": str(bar0["trade_date"]), "buy_px": ep, "exec_type": "T0", "obs_days": 0, "struct_low": float(bar0["low"]), "trigger_bar": bar0}
        elif mode == "first_red":
            obs = sb[sb["td_idx"] > t0].head(3)
            sig = None
            for idx_i in range(len(obs)):
                b = obs.iloc[idx_i]
                if int(b["locked_up"]) == 1 or int(b["locked_down"]) == 1:
                    continue
                if float(b["close"]) < float(b["open"]) or float(b["pct_chg"]) < 0:
                    sig = {"buy_td": int(b["td_idx"]), "buy_date": str(b["trade_date"]), "buy_px": float(b["close"]), "exec_type": "EOD", "obs_days": idx_i + 1, "struct_low": float(b["low"]), "trigger_bar": b}
                    break
            if sig is None:
                continue
        else:
            raise ValueError(mode)

        if code in last_exit and int(sig["buy_td"]) <= last_exit[code]:
            continue
        res = simulate_trade_exit(sig, sb, ecfg)
        if res is None:
            continue
        last_exit[code] = int(res["exit_td"])
        if mode == "chase_t0":
            # Strictly causal at entry moment: earliest entry first (or intraday surge at entry_price)
            rk = float(ev.get("entry_vs_preclose_pct", 0.0) or 0.0)
        else:
            # Known at EOD of first red day: buy biggest dip or earliest
            rk = -float(sig["trigger_bar"].get("pct_chg", 0.0) or 0.0)
        res.update(
            {
                "code": code,
                "name": str(ev["name"]),
                "board": str(ev["board"]),
                "in_univ_sub100": int(ev["in_univ_sub100"]),
                "pool_bucket": str(ev["pool_bucket"]),
                "split": "IS" if str(res["buy_date"]) <= IS_END_DATE else "OOS",
                "rank_score": rk,
            }
        )
        rows.append(res)
    return pd.DataFrame(rows)


def generate_upgraded_trades(
    events: pd.DataFrame,
    stock_bars: dict[str, pd.DataFrame],
    system_name: str,
    gate_mode: str,
    ecfg_burst: ExitConfig,
    ecfg_trend: ExitConfig,
) -> pd.DataFrame:
    """Generate causal trades for our upgraded IS-discovered state-machine systems."""
    rows = []
    last_exit: dict[str, int] = {}

    ev_sorted = events.sort_values(["td_idx", "code"])
    for _, ev in ev_sorted.iterrows():
        code = str(ev["code"])
        pb = str(ev["pool_bucket"])
        if code not in stock_bars:
            continue
        if pb == "双池共振":
            # Step 1 proved 双池共振 is climax trap (51.7% dead); exclude unless specifically tested
            continue
        if system_name.startswith("BURST_") and pb != "爆发池":
            continue
        if system_name.startswith("TREND_") and pb != "趋势池":
            continue

        # Anti-overheat / anti-repeat T0 elimination
        if int(ev.get("repeat_10d", 0)) >= 2:
            continue
        if float(ev.get("day_pool_total", 0)) > 34:
            continue

        t0 = int(ev["td_idx"])
        sb = stock_bars[code]
        if t0 not in sb.index:
            continue
        bar0 = sb.loc[t0]

        t0_o, t0_h, t0_l, t0_c, t0_v = float(bar0["open"]), float(bar0["high"]), float(bar0["low"]), float(bar0["close"]), float(bar0["vol"])
        t0_pct = float(bar0["pct_chg"])
        t0_cpos = float(bar0["close_pos"]) if pd.notna(bar0["close_pos"]) else 0.5
        t0_ushad = float(bar0["upper_shadow_pct"]) if pd.notna(bar0["upper_shadow_pct"]) else 0.0
        t0_turn = float(bar0["turnover_rate"]) if pd.notna(bar0["turnover_rate"]) else 10.0
        t0_vm = float(bar0["vol_mult_5d"]) if pd.notna(bar0["vol_mult_5d"]) else 1.0
        t0_ma20 = float(bar0["ma20"]) if pd.notna(bar0["ma20"]) else t0_c
        t0_dist_ma20 = (t0_c / t0_ma20 - 1.0) * 100.0 if t0_ma20 > 0 else 0.0
        t0_is_zt = int(bar0["close_limit_up"]) == 1
        t0_strong = t0_is_zt or (t0_pct >= 5.0 and t0_cpos >= 0.78)
        ep = float(ev["entry_price_qfq"]) if pd.notna(ev["entry_price_qfq"]) else t0_c

        sig = None
        ecfg = ecfg_burst if pb == "爆发池" else ecfg_trend

        # ==================== BURST POOL SYSTEM (IS-discovered: low dist_ma20 + low turnover + right-side reclaim) ====================
        if pb == "爆发池" and system_name in ("BURST_LOWDIST_RECLAIM", "UNIFIED_PRO"):
            # Reject high-extension / high-turnover / ugly-fade T0 entries
            if t0_dist_ma20 > 12.0 or t0_turn > 18.0:
                continue
            if float(bar0["body_pct"]) < -1.5 and not t0_strong:
                continue
            if t0_ushad >= 3.2 and t0_c < ep * 0.99:
                continue

            obs = sb[sb["td_idx"] > t0].head(7)
            had_red = False
            prev_bar = bar0
            for i in range(len(obs)):
                b = obs.iloc[i]
                o, h, l, c, v = float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"]), float(b["vol"])
                pct = float(b["pct_chg"])
                ma5 = float(b["ma5"]) if pd.notna(b["ma5"]) else c
                ma10 = float(b["ma10"]) if pd.notna(b["ma10"]) else c
                cpos = float(b["close_pos"]) if pd.notna(b["close_pos"]) else 0.5
                vm = float(b["vol_mult_5d"]) if pd.notna(b["vol_mult_5d"]) else 1.0
                turn = float(b["turnover_rate"]) if pd.notna(b["turnover_rate"]) else 10.0
                p_o, p_c, p_l = float(prev_bar["open"]), float(prev_bar["close"]), float(prev_bar["low"])
                p_turn = float(prev_bar["turnover_rate"]) if pd.notna(prev_bar["turnover_rate"]) else 10.0

                if c < o or pct < -0.5:
                    had_red = True

                # Right-side bullish reclaim at EOD after shrunk washout
                if (
                    i >= 1
                    and had_red
                    and int(b["locked_up"]) == 0
                    and int(b["close_limit_up"]) == 0
                    and passes_dual_ma20_gate(b, gate_mode)
                    and p_turn <= 15.0
                    and turn <= 16.0
                    and c > max(p_o, p_c)
                    and c >= ma5 * 0.995
                    and c >= ma10 * 0.99
                    and c >= t0_l * 0.98
                    and c > o
                    and cpos >= 0.65
                    and 1.5 <= pct <= 8.0
                    and 0.8 <= vm <= 2.5
                ):
                    sig = {
                        "buy_td": int(b["td_idx"]),
                        "buy_date": str(b["trade_date"]),
                        "buy_px": c,
                        "exec_type": "EOD",
                        "obs_days": i + 1,
                        "struct_low": min(l, p_l, ma10 * 0.985),
                        "trigger_bar": b,
                        "sub_tag": "爆发低位反包",
                    }
                    break

                # Elimination
                if c < ma10 * 0.965 and c < t0_l * 0.97:
                    break
                if vm >= 2.8 and pct <= -3.5:
                    break
                if c >= ep * 1.18:
                    break
                prev_bar = b

        # ==================== TREND POOL SYSTEMS ====================
        elif pb == "趋势池" and system_name in ("TREND_SHRUNK_DIP", "TREND_ZT_DIP", "TREND_HYBRID", "UNIFIED_PRO"):
            # Sub-channel 1: T0 itself is low-turnover shrunk dip in strong trend (only for SHRUNK_DIP / HYBRID / UNIFIED)
            if system_name in ("TREND_SHRUNK_DIP", "TREND_HYBRID", "UNIFIED_PRO"):
                if (
                    int(bar0["locked_up"]) == 0
                    and int(bar0["close_limit_up"]) == 0
                    and passes_dual_ma20_gate(bar0, gate_mode)
                    and t0_vm <= 0.88
                    and t0_turn <= 13.0
                    and -4.0 <= t0_pct <= 1.2
                    and t0_c >= float(bar0["ma10"]) * 0.99
                    and float(bar0["ma5"]) >= float(bar0["ma10"]) * 0.995
                ):
                    sig = {
                        "buy_td": t0,
                        "buy_date": str(bar0["trade_date"]),
                        "buy_px": t0_c,
                        "exec_type": "EOD",
                        "obs_days": 0,
                        "struct_low": min(t0_l, float(bar0["ma10"]) * 0.985),
                        "trigger_bar": bar0,
                        "sub_tag": "趋势T0缩量回踩",
                    }

            # Sub-channel 2: T0 strong/ZT -> shrunk dip stabilization in T+1..T+6
            if sig is None and t0_strong and system_name in ("TREND_ZT_DIP", "TREND_HYBRID", "UNIFIED_PRO"):
                obs = sb[sb["td_idx"] > t0].head(6)
                had_pb = False
                for i in range(len(obs)):
                    b = obs.iloc[i]
                    o, h, l, c, v = float(b["open"]), float(b["high"]), float(b["low"]), float(b["close"]), float(b["vol"])
                    pct = float(b["pct_chg"])
                    ma5 = float(b["ma5"]) if pd.notna(b["ma5"]) else c
                    ma10 = float(b["ma10"]) if pd.notna(b["ma10"]) else c
                    cpos = float(b["close_pos"]) if pd.notna(b["close_pos"]) else 0.5
                    vm = float(b["vol_mult_5d"]) if pd.notna(b["vol_mult_5d"]) else 1.0
                    turn = float(b["turnover_rate"]) if pd.notna(b["turnover_rate"]) else 10.0
                    v_vs_t0 = v / t0_v if t0_v > 0 else 1.0

                    if c < o or pct < 0 or l <= ma5 * 1.005:
                        had_pb = True

                    if (
                        had_pb
                        and int(b["locked_up"]) == 0
                        and int(b["close_limit_up"]) == 0
                        and passes_dual_ma20_gate(b, gate_mode)
                        and v_vs_t0 <= 0.78
                        and turn <= 16.0
                        and c >= ma5 * 0.975
                        and c >= t0_l * 0.99
                        and ((c > o and cpos >= 0.55 and pct <= 7.0) or (cpos >= 0.68 and -2.0 <= pct <= 5.0))
                    ):
                        sig = {
                            "buy_td": int(b["td_idx"]),
                            "buy_date": str(b["trade_date"]),
                            "buy_px": c,
                            "exec_type": "EOD",
                            "obs_days": i + 1,
                            "struct_low": min(l, ma5 * 0.975),
                            "trigger_bar": b,
                            "sub_tag": "强标首板后缩量承接",
                        }
                        break

                    if c < ma10 * 0.965 and c < t0_l * 0.97:
                        break
                    if vm >= 2.8 and pct <= -3.5:
                        break
                    if c >= ep * 1.18:
                        break

        if sig is None:
            continue
        if code in last_exit and int(sig["buy_td"]) <= last_exit[code]:
            continue
        res = simulate_trade_exit(sig, sb, ecfg)
        if res is None:
            continue
        last_exit[code] = int(res["exit_td"])

        tbar = sig["trigger_bar"]
        # Strictly causal Top-1/Top-2 ranking score for 2~3 slot tie-breaking:
        # Rewards: low turnover (less crowded), strong sector protection (ind_zt >= 2), T0-ZT leadership, clean bar close, low volume shrink
        turn_val = float(tbar.get("turnover_rate", 12.0) or 12.0)
        ind_zt = max(float(bar0.get("ind_zt_cnt", 0.0) or 0.0), float(tbar.get("ind_zt_cnt", 0.0) or 0.0))
        rank_score = (
            (3.0 if t0_is_zt else 0.0)
            + (2.0 if sig.get("sub_tag") == "爆发低位反包" else 0.0)
            + min(ind_zt, 6.0) * 0.6
            + max(0.0, (15.0 - turn_val)) * 0.25
            + float(tbar.get("close_pos", 0.5) or 0.5) * 1.2
        )
        res.update(
            {
                "code": code,
                "name": str(ev["name"]),
                "board": str(ev["board"]),
                "in_univ_sub100": int(ev["in_univ_sub100"]),
                "t0_date": str(ev["trade_date"]),
                "pool_bucket": pb,
                "sub_tag": sig.get("sub_tag", ""),
                "split": "IS" if str(res["buy_date"]) <= IS_END_DATE else "OOS",
                "rank_score": rank_score,
            }
        )
        rows.append(res)

    return pd.DataFrame(rows)


def eval_system_portfolio(
    tdf: pd.DataFrame,
    stock_bars: dict[str, pd.DataFrame],
    cal_df: pd.DataFrame,
    label: str,
    slots: int = 3,
    max_new: int = 2,
) -> dict[str, Any]:
    out: dict[str, Any] = {"label": label, "slots": slots}
    for sp, sd, ed in [
        ("FULL", "2025-11-10", "2026-11-30"),
        ("IS", "2025-11-10", IS_END_DATE),
        ("OOS", OOS_START_DATE, "2026-11-30"),
    ]:
        # Single-trade equal-weight stats
        sub_t = tdf if sp == "FULL" else tdf[tdf["split"] == sp]
        st_m = summarize_trades(sub_t) if len(sub_t) else {"n": 0}
        # Portfolio sim
        pcfg = PortfolioConfig(name=f"{label}_{sp}", max_slots=slots, max_new_per_day=max_new, start_date=sd, end_date=ed)
        pres = simulate_concentrated_portfolio(tdf, stock_bars, cal_df, pcfg)
        out[sp] = {
            "single_trade": st_m,
            "portfolio": {k: v for k, v in pres.items() if k not in ("equity_curve", "executed_trades")},
        }
    return out


def main() -> None:
    bundle = load_and_prepare_data()
    eq_mkt = compute_eq_market_regime()
    eq_map = eq_mkt[
        ["trade_date", "eq_pct", "eq_up_ratio", "eq_above_ma10", "eq_above_ma20", "eq_ma5_gt_ma20", "eq_ret5", "deep_ret_ma3", "up_ratio_ma3", "dt_ma3"]
    ].set_index("trade_date")
    stock_bars = {c: sb.join(eq_map, on="trade_date", how="left") for c, sb in bundle["stock_bars"].items()}
    cal_df = bundle["cal_df"]
    ev_all = bundle["events"][bundle["events"]["in_univ_all"] == 1].copy()

    # Exit configs
    ex_b_split = ExitConfig("爆发_结构+分批移动", "split_trail", hard_stop_pct=0.075, use_close_struct_stop=True, tp1_pct=0.08, tp1_fraction=0.50, trail_ma="ma5", trail_dd_pct=0.06, max_hold=9)
    ex_t_split = ExitConfig("趋势_结构+分批移动", "split_trail", hard_stop_pct=0.085, use_close_struct_stop=True, tp1_pct=0.10, tp1_fraction=0.50, trail_ma="ma10", trail_dd_pct=0.075, max_hold=18)

    ex_b_time = ExitConfig("爆发_结构+分批+3日时间止损", "split_trail", hard_stop_pct=0.075, use_close_struct_stop=True, tp1_pct=0.08, tp1_fraction=0.50, trail_ma="ma5", trail_dd_pct=0.06, time_stop_days=3, max_hold=9)
    ex_t_time = ExitConfig("趋势_结构+分批+4日时间止损", "split_trail", hard_stop_pct=0.085, use_close_struct_stop=True, tp1_pct=0.10, tp1_fraction=0.50, trail_ma="ma10", trail_dd_pct=0.075, time_stop_days=4, max_hold=18)

    ex_b_trail = ExitConfig("爆发_纯结构+均线移动", "struct_trail", hard_stop_pct=0.075, use_close_struct_stop=True, trail_ma="ma5", trail_dd_pct=0.065, max_hold=9)
    ex_t_trail = ExitConfig("趋势_纯结构+均线移动", "struct_trail", hard_stop_pct=0.085, use_close_struct_stop=True, trail_ma="ma10", trail_dd_pct=0.08, max_hold=18)

    # 1. Generate trade tables
    systems = {
        "BASE_追高入池即买_固定止损6%": generate_baseline_trades(ev_all, stock_bars, "chase_t0", ["爆发池", "趋势池", "双池共振"], stop_pct=0.06, tp_pct=0.18, max_hold=12),
        "BASE_首阴盲目抄底_固定止损6%": generate_baseline_trades(ev_all, stock_bars, "first_red", ["爆发池", "趋势池", "双池共振"], stop_pct=0.06, tp_pct=0.18, max_hold=12),
        "BURST_低位反包_eq_strict": generate_upgraded_trades(ev_all, stock_bars, "BURST_LOWDIST_RECLAIM", "eq_strict", ex_b_split, ex_t_split),
        "BURST_低位反包_dual_ma20": generate_upgraded_trades(ev_all, stock_bars, "BURST_LOWDIST_RECLAIM", "dual_ma20", ex_b_split, ex_t_split),
        "TREND_缩量低吸+强标承接_eq_strict": generate_upgraded_trades(ev_all, stock_bars, "TREND_HYBRID", "eq_strict", ex_b_split, ex_t_split),
        "TREND_缩量低吸+强标承接_dual_ma20": generate_upgraded_trades(ev_all, stock_bars, "TREND_HYBRID", "dual_ma20", ex_b_split, ex_t_split),
        "TREND_缩量低吸+强标承接_triple_gate": generate_upgraded_trades(ev_all, stock_bars, "TREND_HYBRID", "triple_gate", ex_b_split, ex_t_split),
        "UNIFIED_双池择优_dual_ma20_分批止盈": generate_upgraded_trades(ev_all, stock_bars, "UNIFIED_PRO", "dual_ma20", ex_b_split, ex_t_split),
        "UNIFIED_双池择优_dual_ma20_加时间止损": generate_upgraded_trades(ev_all, stock_bars, "UNIFIED_PRO", "dual_ma20", ex_b_time, ex_t_time),
        "UNIFIED_双池择优_dual_ma20_纯移动止盈": generate_upgraded_trades(ev_all, stock_bars, "UNIFIED_PRO", "dual_ma20", ex_b_trail, ex_t_trail),
        "UNIFIED_双池择优_triple_gate_分批止盈": generate_upgraded_trades(ev_all, stock_bars, "UNIFIED_PRO", "triple_gate", ex_b_split, ex_t_split),
    }

    results: dict[str, Any] = {"universe_all_3slot": {}, "universe_all_2slot": {}, "universe_sub100_3slot": {}, "universe_sub100_2slot": {}}

    print("=== CONCENTRATED PORTFOLIO BENCHMARK (UNIVERSE A: 全A除ST北交, 3 SLOTS = 33.3%/SLOT) ===")
    print(f"{'System':36s} | {'IS_Ret':>7s} {'IS_DD':>7s} {'IS_N':>4s} {'IS_W%':>5s} {'IS_M3':>6s} {'IS_E3':>5s} | {'OOS_Ret':>7s} {'OOS_DD':>7s} {'OOS_N':>5s} {'OOS_W%':>6s} | {'FULL_Ret':>8s} {'FULL_DD':>7s} {'Calmar':>6s}")
    for name, tdf in systems.items():
        r3_all = eval_system_portfolio(tdf, stock_bars, cal_df, name, slots=3, max_new=2)
        r2_all = eval_system_portfolio(tdf, stock_bars, cal_df, name, slots=2, max_new=1)
        tdf_sub = tdf[tdf["in_univ_sub100"] == 1].copy() if len(tdf) else tdf
        r3_sub = eval_system_portfolio(tdf_sub, stock_bars, cal_df, name + "_sub100", slots=3, max_new=2)
        r2_sub = eval_system_portfolio(tdf_sub, stock_bars, cal_df, name + "_sub100", slots=2, max_new=1)

        results["universe_all_3slot"][name] = r3_all
        results["universe_all_2slot"][name] = r2_all
        results["universe_sub100_3slot"][name] = r3_sub
        results["universe_sub100_2slot"][name] = r2_sub

        ip = r3_all["IS"]["portfolio"]
        its = ip["trade_stats"]
        op = r3_all["OOS"]["portfolio"]
        ots = op["trade_stats"]
        fp = r3_all["FULL"]["portfolio"]
        print(
            f"{name:36s} | {ip['total_ret_pct']:+6.1f}% {ip['max_dd_pct']:+6.1f}% {its.get('n_trades',0):4d} {its.get('win_pct',0):4.1f}% {its.get('mae3_med',0):+5.2f}% {its.get('esc3_pct',0):4.1f}% | "
            f"{op['total_ret_pct']:+6.1f}% {op['max_dd_pct']:+6.1f}% {ots.get('n_trades',0):5d} {ots.get('win_pct',0):5.1f}% | "
            f"{fp['total_ret_pct']:+7.1f}% {fp['max_dd_pct']:+6.1f}% {fp['calmar']:6.2f}"
        )

    print("\n=== CONCENTRATED PORTFOLIO BENCHMARK (UNIVERSE B: 主板+创业板 <100元, 3 SLOTS vs 2 SLOTS) ===")
    print(f"{'System (Sub100, 3-Slot)':36s} | {'IS_Ret':>7s} {'IS_DD':>7s} {'IS_N':>4s} {'IS_W%':>5s} {'IS_M3':>6s} | {'OOS_Ret':>7s} {'OOS_DD':>7s} {'OOS_N':>5s} | {'FULL_Ret':>8s} {'FULL_DD':>7s} {'Calmar':>6s}")
    for name in systems:
        r3 = results["universe_sub100_3slot"][name]
        ip, op, fp = r3["IS"]["portfolio"], r3["OOS"]["portfolio"], r3["FULL"]["portfolio"]
        its, ots = ip["trade_stats"], op["trade_stats"]
        print(
            f"{name:36s} | {ip['total_ret_pct']:+6.1f}% {ip['max_dd_pct']:+6.1f}% {its.get('n_trades',0):4d} {its.get('win_pct',0):4.1f}% {its.get('mae3_med',0):+5.2f}% | "
            f"{op['total_ret_pct']:+6.1f}% {op['max_dd_pct']:+6.1f}% {ots.get('n_trades',0):5d} | "
            f"{fp['total_ret_pct']:+7.1f}% {fp['max_dd_pct']:+6.1f}% {fp['calmar']:6.2f}"
        )

    print("\n=== 2-SLOT ULTRA-CONCENTRATED (50%/SLOT, MAX 1 NEW/DAY, UNIVERSE B 主创<100元) ===")
    for name in [
        "BASE_追高入池即买_固定止损6%",
        "BASE_首阴盲目抄底_固定止损6%",
        "BURST_低位反包_dual_ma20",
        "UNIFIED_双池择优_dual_ma20_分批止盈",
        "UNIFIED_双池择优_dual_ma20_加时间止损",
        "UNIFIED_双池择优_dual_ma20_纯移动止盈",
        "UNIFIED_双池择优_triple_gate_分批止盈",
    ]:
        r2 = results["universe_sub100_2slot"][name]
        ip, op, fp = r2["IS"]["portfolio"], r2["OOS"]["portfolio"], r2["FULL"]["portfolio"]
        print(
            f"  {name:36s} | IS: {ip['total_ret_pct']:+6.1f}% (DD {ip['max_dd_pct']:+5.1f}%, n={ip['trade_stats'].get('n_trades',0)}) | "
            f"OOS: {op['total_ret_pct']:+6.1f}% (DD {op['max_dd_pct']:+5.1f}%, n={op['trade_stats'].get('n_trades',0)}) | "
            f"FULL: {fp['total_ret_pct']:+6.1f}% (DD {fp['max_dd_pct']:+5.1f}%, Calmar={fp['calmar']:.2f})"
        )

    print("\n=== MONTHLY BREAKDOWN OF TOP UNIFIED SYSTEMS vs BASELINE (3-SLOT, UNIVERSE B) ===")
    for name in [
        "BASE_追高入池即买_固定止损6%",
        "UNIFIED_双池择优_dual_ma20_分批止盈",
        "UNIFIED_双池择优_dual_ma20_纯移动止盈",
        "UNIFIED_双池择优_triple_gate_分批止盈",
    ]:
        m = results["universe_sub100_3slot"][name]["FULL"]["portfolio"]["monthly_ret_pct"]
        print(f"  {name:36s}: " + " | ".join(f"{k}:{v:+.1f}%" for k, v in m.items()))

    # Compute exact market benchmarks (000001.SH, 399006.SZ, Equal-Weight A-share) for IS / OOS / FULL
    mkt_df = bundle["mkt_df"].merge(eq_mkt[["trade_date", "eq_idx"]], on="trade_date", how="left")
    benchmarks: dict[str, Any] = {}
    for sp, sd, ed in [("FULL", "2025-11-10", "2026-11-30"), ("IS", "2025-11-10", IS_END_DATE), ("OOS", OOS_START_DATE, "2026-11-30")]:
        sub_m = mkt_df[(mkt_df["trade_date"] >= sd) & (mkt_df["trade_date"] <= ed)].sort_values("trade_date")
        b_rec: dict[str, Any] = {}
        for col, lbl in [("sh_close", "上证指数"), ("cy_close", "创业板指"), ("eq_idx", "全A等权指数")]:
            s = sub_m[col].dropna()
            if len(s) >= 2:
                ret = (float(s.iloc[-1]) / float(s.iloc[0]) - 1.0) * 100.0
                dd = float(((s / s.cummax()) - 1.0).min() * 100.0)
                b_rec[lbl] = {"ret_pct": round(ret, 2), "max_dd_pct": round(dd, 2)}
        benchmarks[sp] = b_rec
    results["market_benchmarks"] = benchmarks
    print("\n=== MARKET BENCHMARKS (IS / OOS / FULL) ===")
    print(json.dumps(benchmarks, ensure_ascii=False, indent=2))

    # Save top executed trades for auditability
    top_tdf = systems["UNIFIED_双池择优_triple_gate_分批止盈"]
    top_tdf.to_csv(OUT_DIR / "unified_pro_trades.csv", index=False)
    (OUT_DIR / "step4_portfolio_validation.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
