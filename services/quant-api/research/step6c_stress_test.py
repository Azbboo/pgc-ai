"""Step 6c: Brutal Stress Test of the Winning Sector-Enhanced Strategy (eq_ma10_theme_strong).

Checks:
  1. Exact trade log (IS + OOS), monthly P&L curve, pool split (趋势池 vs 爆发池).
  2. Outlier sensitivity: what happens if we remove Top-1 and Top-2 best trades?
  3. Execution realism: EOD 14:55 close buy vs Next-Day Open (T+1 open) buy!
  4. Threshold & ablation sensitivity:
     - Without theme_ma10? Without theme_net>0? Without eq_ma10?
     - Theme net inflow threshold: >0 vs >0.5亿 vs >1.0亿.
     - Cap variants: No cap vs Industry cap=1 vs Cluster cap=1.
     - Rank variants: Sector-aware rank vs Naive rank vs Random-order Monte Carlo (100 seeds)!
  5. Strict OOS standalone simulation (fresh 100万 starting on 2026-09-01) vs FULL-continuous OOS.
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
from step2_backtest_engine import ExitConfig, simulate_trade_exit, summarize_trades
from step3_deep_ablation import compute_eq_market_regime
from step5_sector_linkage import build_theme_intelligence
from step6b_deep_diagnostics import simulate_with_log


def build_trades_parametric(
    ev: pd.DataFrame,
    stock_bars: dict[str, pd.DataFrame],
    th_by_date: dict[str, dict[str, dict[str, Any]]],
    ind_lookup: dict[tuple[str, str], dict[str, Any]],
    *,
    require_eq_ma10: bool = True,
    require_eq_ma20: bool = False,
    require_stock_ma20: bool = True,
    require_theme_ma10: bool = True,
    min_theme_net_yi: float | None = 0.0,
    exec_mode: str = "EOD",  # "EOD" or "T1_OPEN"
    use_sector_rank: bool = True,
    include_burst: bool = True,
) -> pd.DataFrame:
    ex_b = ExitConfig("b", "split_trail", hard_stop_pct=0.075, use_close_struct_stop=True, tp1_pct=0.08, tp1_fraction=0.50, trail_ma="ma5", trail_dd_pct=0.06, max_hold=9)
    ex_t = ExitConfig("t", "split_trail", hard_stop_pct=0.085, use_close_struct_stop=True, tp1_pct=0.10, tp1_fraction=0.50, trail_ma="ma10", trail_dd_pct=0.075, max_hold=18)

    rows = []
    last_exit: dict[str, int] = {}

    for _, r in ev.sort_values(["td_idx", "code"]).iterrows():
        code = str(r["code"]).zfill(6)
        pb = str(r["pool_bucket"])
        if pb == "双池共振" or code not in stock_bars:
            continue
        if pb == "爆发池" and not include_burst:
            continue
        if int(r.get("repeat_10d", 0)) >= 2 or float(r.get("day_pool_total", 0)) > 34:
            continue

        ind = str(r.get("industry", "其他"))
        lead_th = str(r.get("lead_th_sym", ""))
        cross_pool_hit = (pb == "趋势池" and int(r.get("other_burst_th_t0", 0)) >= 1) or (
            pb == "爆发池" and int(r.get("other_trend_th_t0", 0)) >= 2
        )

        t0 = int(r["td_idx"])
        sb = stock_bars[code]
        if t0 not in sb.index:
            continue
        bar0 = sb.loc[t0]
        t0_l, t0_c, t0_v = float(bar0["low"]), float(bar0["close"]), float(bar0["vol"])
        t0_pct = float(bar0["pct_chg"])
        t0_turn = float(bar0["turnover_rate"]) if pd.notna(bar0["turnover_rate"]) else 10.0
        t0_vm = float(bar0["vol_mult_5d"]) if pd.notna(bar0["vol_mult_5d"]) else 1.0
        t0_is_zt = int(bar0["close_limit_up"]) == 1
        ep = float(r["entry_price_qfq"]) if pd.notna(r["entry_price_qfq"]) else t0_c

        def _gate(b: pd.Series) -> tuple[bool, float, float, int]:
            td_str = str(b["trade_date"])
            th_st = th_by_date.get(td_str, {}).get(lead_th, {}) if lead_th else {}
            ind_st = ind_lookup.get((td_str, ind), {})
            th_net = float(th_st.get("net_yi", 0.0)) if th_st else -999.0
            th_m10 = int(th_st.get("th_above_ma10", 0)) if th_st else 0
            th_zt = int(th_st.get("th_zt_cnt", 0)) if th_st else 0
            ind_pct = float(ind_st.get("ind_pct", 0.0)) if ind_st else 0.0

            if require_eq_ma10 and int(b.get("eq_above_ma10", 0) or 0) != 1:
                return False, th_net, ind_pct, th_zt
            if require_eq_ma20 and int(b.get("eq_above_ma20", 0) or 0) != 1:
                return False, th_net, ind_pct, th_zt
            if require_stock_ma20 and pd.notna(b["ma20"]) and float(b["close"]) < float(b["ma20"]):
                return False, th_net, ind_pct, th_zt
            if require_theme_ma10 and th_m10 != 1:
                return False, th_net, ind_pct, th_zt
            if min_theme_net_yi is not None and th_net <= min_theme_net_yi:
                return False, th_net, ind_pct, th_zt
            return True, th_net, ind_pct, th_zt

        def _make_sig(b: pd.Series, obs_days: int, struct_low: float, th_net: float, ind_pct: float, th_zt: int) -> dict[str, Any] | None:
            if exec_mode == "EOD":
                return {
                    "buy_td": int(b["td_idx"]),
                    "buy_date": str(b["trade_date"]),
                    "buy_px": float(b["close"]),
                    "obs_days": obs_days,
                    "struct_low": struct_low,
                    "trigger_bar": b,
                    "th_net": th_net,
                    "ind_pct": ind_pct,
                    "th_zt": th_zt,
                }
            # T1_OPEN execution: enter at next trading day open if not locked up & gap <= +5%
            nxt = sb[sb["td_idx"] > int(b["td_idx"])].head(1)
            if len(nxt) == 0:
                return None
            nb = nxt.iloc[0]
            if int(nb["locked_up"]) == 1:
                return None
            gap = (float(nb["open"]) / float(b["close"]) - 1.0) * 100.0
            if gap > 5.0 or gap < -5.0:
                return None
            return {
                "buy_td": int(nb["td_idx"]),
                "buy_date": str(nb["trade_date"]),
                "buy_px": float(nb["open"]),
                "obs_days": obs_days + 1,
                "struct_low": struct_low,
                "trigger_bar": b,
                "th_net": th_net,
                "ind_pct": ind_pct,
                "th_zt": th_zt,
            }

        sig = None
        ecfg = ex_b if pb == "爆发池" else ex_t

        if pb == "趋势池":
            if (
                int(bar0["locked_up"]) == 0
                and int(bar0["close_limit_up"]) == 0
                and t0_vm <= 0.90
                and t0_turn <= 13.0
                and -4.0 <= t0_pct <= 1.5
                and t0_c >= float(bar0["ma10"]) * 0.99
            ):
                ok_g, th_net, ind_pct, th_zt = _gate(bar0)
                if ok_g:
                    sig = _make_sig(bar0, 0, min(t0_l, float(bar0["ma10"]) * 0.985), th_net, ind_pct, th_zt)

            if sig is None:
                obs = sb[sb["td_idx"] > t0].head(8)
                had_pb = False
                for i in range(len(obs)):
                    b = obs.iloc[i]
                    o, l, c, v, pct = float(b["open"]), float(b["low"]), float(b["close"]), float(b["vol"]), float(b["pct_chg"])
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
                        and v_vs_t0 <= 0.80
                        and turn <= 15.0
                        and c >= ma10 * 0.985
                        and c >= t0_l * 0.985
                        and c > o
                        and cpos >= 0.60
                        and 0.5 <= pct <= 7.0
                    ):
                        ok_g, th_net, ind_pct, th_zt = _gate(b)
                        if ok_g:
                            sig = _make_sig(b, i + 1, min(l, ma10 * 0.985), th_net, ind_pct, th_zt)
                            break
                    if c < ma10 * 0.96 and c < t0_l * 0.97:
                        break
                    if vm >= 2.8 and pct <= -3.5:
                        break
                    if c >= ep * 1.18:
                        break

        elif pb == "爆发池":
            obs = sb[sb["td_idx"] > t0].head(7)
            had_red = False
            prev_bar = bar0
            for i in range(len(obs)):
                b = obs.iloc[i]
                o, l, c, pct = float(b["open"]), float(b["low"]), float(b["close"]), float(b["pct_chg"])
                ma5 = float(b["ma5"]) if pd.notna(b["ma5"]) else c
                ma10 = float(b["ma10"]) if pd.notna(b["ma10"]) else c
                cpos = float(b["close_pos"]) if pd.notna(b["close_pos"]) else 0.5
                vm = float(b["vol_mult_5d"]) if pd.notna(b["vol_mult_5d"]) else 1.0
                turn = float(b["turnover_rate"]) if pd.notna(b["turnover_rate"]) else 10.0
                p_o, p_c, p_l = float(prev_bar["open"]), float(prev_bar["close"]), float(prev_bar["low"])
                if c < o or pct < -0.5:
                    had_red = True
                if (
                    i >= 1
                    and had_red
                    and int(b["locked_up"]) == 0
                    and int(b["close_limit_up"]) == 0
                    and turn <= 16.0
                    and c > max(p_o, p_c)
                    and c >= ma5 * 0.995
                    and c >= ma10 * 0.99
                    and c > o
                    and cpos >= 0.65
                    and 1.5 <= pct <= 8.0
                    and 0.8 <= vm <= 2.5
                ):
                    ok_g, th_net, ind_pct, th_zt = _gate(b)
                    if ok_g:
                        sig = _make_sig(b, i + 1, min(l, p_l, ma10 * 0.985), th_net, ind_pct, th_zt)
                        break
                if c < ma10 * 0.965 and c < t0_l * 0.97:
                    break
                prev_bar = b

        if sig is None:
            continue
        if code in last_exit and int(sig["buy_td"]) <= last_exit[code]:
            continue
        res = simulate_trade_exit(sig, sb, ecfg)
        if res is None:
            continue
        last_exit[code] = int(res["exit_td"])

        tbar = sig["trigger_bar"]
        turn_val = float(tbar.get("turnover_rate", 12.0) or 12.0)
        if use_sector_rank:
            rk = (
                (3.0 if cross_pool_hit else 0.0)
                + (2.0 if t0_is_zt else 0.0)
                + (2.0 if 2 <= sig["th_zt"] <= 5 else 0.0)
                + (1.5 if sig["th_net"] > 0 else 0.0)
                + max(0.0, 15.0 - turn_val) * 0.35
            )
        else:
            rk = max(0.0, 15.0 - turn_val) * 0.25 + float(tbar.get("close_pos", 0.5) or 0.5)

        res.update(
            {
                "code": code,
                "name": str(r["name"]),
                "industry": ind,
                "lead_th_name": str(r.get("lead_th_name", "")),
                "in_univ_sub100": int(r["in_univ_sub100"]),
                "pool_bucket": pb,
                "cross_pool_hit": int(cross_pool_hit),
                "th_net": round(float(sig["th_net"]), 2),
                "th_zt": int(sig["th_zt"]),
                "split": "IS" if str(res["buy_date"]) <= IS_END_DATE else "OOS",
                "rank_score": rk,
            }
        )
        rows.append(res)

    return pd.DataFrame(rows)


def main() -> None:
    bundle = load_and_prepare_data()
    eq_mkt = compute_eq_market_regime()
    eq_map = eq_mkt[["trade_date", "eq_pct", "eq_above_ma10", "eq_above_ma20", "eq_ma5_gt_ma20", "deep_ret_ma3"]].set_index("trade_date")
    stock_bars = {c: sb.join(eq_map, on="trade_date", how="left") for c, sb in bundle["stock_bars"].items()}
    cal_df = bundle["cal_df"]

    con = duckdb.connect(str(DB_PATH), read_only=True)
    th_bundle = build_theme_intelligence(con)
    ind_daily = con.execute(
        """
        SELECT c.td_idx, b.trade_date, COALESCE(NULLIF(s.industry, ''), '其他') AS industry, AVG(b.pct_chg) AS ind_pct
        FROM daily_bars b JOIN trade_calendar c ON b.trade_date = c.trade_date LEFT JOIN stock_basic s ON b.code = s.code
        GROUP BY 1, 2, 3
        """
    ).df()
    con.close()
    ind_lookup = ind_daily.set_index(["trade_date", "industry"])[["ind_pct"]].to_dict("index")
    ev = pd.read_csv(OUT_DIR / "enriched_pool_events_with_themes.csv")

    print("=== 1. ABLATION & SENSITIVITY MATRIX OF SECTOR-ENHANCED ENGINE (全A 3槽 / 主创<100 3槽 / 主创<100 2槽) ===")
    variants = [
        ("V0_对照组: 仅eq_ma10+个股MA20(无板块过滤)", dict(require_eq_ma10=True, require_theme_ma10=False, min_theme_net_yi=None, use_sector_rank=False), 1, 99),
        ("V1_+主题材MA10(不限净流入)", dict(require_eq_ma10=True, require_theme_ma10=True, min_theme_net_yi=None, use_sector_rank=True), 1, 99),
        ("V2_+题材主力净流入>0(不限题材MA10)", dict(require_eq_ma10=True, require_theme_ma10=False, min_theme_net_yi=0.0, use_sector_rank=True), 1, 99),
        ("V3_核心版: eq_ma10+主题材MA10+净流入>0(行业限1)", dict(require_eq_ma10=True, require_theme_ma10=True, min_theme_net_yi=0.0, use_sector_rank=True), 1, 99),
        ("V4_净流入严一点: >0.5亿", dict(require_eq_ma10=True, require_theme_ma10=True, min_theme_net_yi=0.5, use_sector_rank=True), 1, 99),
        ("V5_净流入严一点: >1.0亿", dict(require_eq_ma10=True, require_theme_ma10=True, min_theme_net_yi=1.0, use_sector_rank=True), 1, 99),
        ("V6_核心版_无大盘eq_ma10门控(纯题材门控!)", dict(require_eq_ma10=False, require_theme_ma10=True, min_theme_net_yi=0.0, use_sector_rank=True), 1, 99),
        ("V7_核心版_仅趋势池(不含爆发池)", dict(require_eq_ma10=True, require_theme_ma10=True, min_theme_net_yi=0.0, use_sector_rank=True, include_burst=False), 1, 99),
        ("V8_核心版_次日开盘买(T+1 Open防尾盘滑点)", dict(require_eq_ma10=True, require_theme_ma10=True, min_theme_net_yi=0.0, use_sector_rank=True, exec_mode="T1_OPEN"), 1, 99),
        ("V9_核心版_兄弟板块限1", dict(require_eq_ma10=True, require_theme_ma10=True, min_theme_net_yi=0.0, use_sector_rank=True), 1, 1),
        ("V10_核心版_无行业去重", dict(require_eq_ma10=True, require_theme_ma10=True, min_theme_net_yi=0.0, use_sector_rank=True), 99, 99),
        ("V11_核心版_普通排序(去板块排序)", dict(require_eq_ma10=True, require_theme_ma10=True, min_theme_net_yi=0.0, use_sector_rank=False), 1, 99),
    ]

    out: dict[str, Any] = {"ablation": []}
    for name, kw, mi, mc in variants:
        tdf = build_trades_parametric(ev, stock_bars, th_bundle["th_by_date"], ind_lookup, **kw)
        tdf_sub = tdf[tdf["in_univ_sub100"] == 1].copy() if len(tdf) else tdf
        fa, log_a = simulate_with_log(tdf, stock_bars, cal_df, max_slots=3, max_per_industry=mi, max_per_cluster=mc)
        # Also standalone OOS (fresh 100w on 2026-09-01)
        fa_oos_fresh, _ = simulate_with_log(tdf, stock_bars, cal_df, max_slots=3, max_per_industry=mi, max_per_cluster=mc, start_date=OOS_START_DATE, end_date="2026-11-30")
        fb3, _ = simulate_with_log(tdf_sub, stock_bars, cal_df, max_slots=3, max_per_industry=mi, max_per_cluster=mc)
        fb3_oos_fresh, _ = simulate_with_log(tdf_sub, stock_bars, cal_df, max_slots=3, max_per_industry=mi, max_per_cluster=mc, start_date=OOS_START_DATE, end_date="2026-11-30")
        fb2, _ = simulate_with_log(tdf_sub, stock_bars, cal_df, max_slots=2, max_new_per_day=1, max_per_industry=mi, max_per_cluster=mc)
        fb2_oos_fresh, _ = simulate_with_log(tdf_sub, stock_bars, cal_df, max_slots=2, max_new_per_day=1, max_per_industry=mi, max_per_cluster=mc, start_date=OOS_START_DATE, end_date="2026-11-30")

        rec = {
            "variant": name,
            "raw_sigs": len(tdf),
            "A3_is": fa["cont_is_pct"], "A3_oos_cont": fa["cont_oos_pct"], "A3_oos_fresh": fa_oos_fresh["ret_pct"],
            "A3_full": fa["ret_pct"], "A3_dd": fa["max_dd_pct"], "A3_cal": fa["calmar"], "A3_n": fa["n"], "A3_win": fa["win_pct"], "A3_m3": fa["mae3_med"], "A3_e3": fa["esc3_pct"],
            "B3_is": fb3["cont_is_pct"], "B3_oos_cont": fb3["cont_oos_pct"], "B3_oos_fresh": fb3_oos_fresh["ret_pct"],
            "B3_full": fb3["ret_pct"], "B3_dd": fb3["max_dd_pct"], "B3_cal": fb3["calmar"], "B3_n": fb3["n"],
            "B2_is": fb2["cont_is_pct"], "B2_oos_cont": fb2["cont_oos_pct"], "B2_oos_fresh": fb2_oos_fresh["ret_pct"],
            "B2_full": fb2["ret_pct"], "B2_dd": fb2["max_dd_pct"], "B2_cal": fb2["calmar"], "B2_n": fb2["n"],
        }
        out["ablation"].append(rec)
        print(
            f"{name:38s} | A3 IS:{fa['cont_is_pct']:+6.1f}% OOS:{fa['cont_oos_pct']:+5.1f}%(独立{fa_oos_fresh['ret_pct']:+5.1f}%) FULL:{fa['ret_pct']:+6.1f}% DD:{fa['max_dd_pct']:+6.1f}% Cal:{fa['calmar']:5.2f} n={fa['n']:2d} W:{fa['win_pct']:4.1f}% M3:{fa['mae3_med']:+5.2f}% | "
            f"B3:{fb3['ret_pct']:+6.1f}%(DD{fb3['max_dd_pct']:+5.1f}%,OOS{fb3_oos_fresh['ret_pct']:+5.1f}%) | B2:{fb2['ret_pct']:+6.1f}%(DD{fb2['max_dd_pct']:+5.1f}%,OOS{fb2_oos_fresh['ret_pct']:+5.1f}%)"
        )

    # 2. Deep audit of V3 (核心版)
    t_v3 = build_trades_parametric(ev, stock_bars, th_bundle["th_by_date"], ind_lookup, require_eq_ma10=True, require_theme_ma10=True, min_theme_net_yi=0.0, use_sector_rank=True)
    _, log_v3_a = simulate_with_log(t_v3, stock_bars, cal_df, max_slots=3, max_per_industry=1, max_per_cluster=99)
    t_v3_sub = t_v3[t_v3["in_univ_sub100"] == 1].copy()
    _, log_v3_b2 = simulate_with_log(t_v3_sub, stock_bars, cal_df, max_slots=2, max_new_per_day=1, max_per_industry=1, max_per_cluster=99)

    print("\n=== 2. V3 核心版 (Universe A, 3-Slot) FULL TRADE LOG ===")
    cols = ["buy_date", "exit_date", "code", "name", "pool_bucket", "industry", "lead_th_name", "th_net", "buy_px", "net_ret", "mae_3d", "exit_reason", "split"]
    print(log_v3_a[cols].to_string(index=False))

    # Outlier check: remove top 1 and top 2 trades from V3 A3 and B2
    print("\n=== 3. OUTLIER & MONTE CARLO RANK SENSITIVITY (V3 核心版) ===")
    for lbl, lg in [("V3_UnivA_3Slot", log_v3_a), ("V3_UnivB_2Slot", log_v3_b2)]:
        s_ret = lg["net_ret"].sort_values(ascending=False)
        top1, top2 = float(s_ret.iloc[0]), float(s_ret.iloc[1])
        avg_all = float(lg["net_ret"].mean())
        avg_ex1 = float(s_ret.iloc[1:].mean())
        avg_ex2 = float(s_ret.iloc[2:].mean())
        sum_ex2_eq = float(((1.0 + s_ret.iloc[2:] / 100.0 * (1/3 if "3Slot" in lbl else 1/2)).prod() - 1.0) * 100.0)
        print(f"  {lbl}: n={len(lg)}, top1={top1:+.2f}%, top2={top2:+.2f}% | avg_all={avg_all:+.2f}%, ex_top1={avg_ex1:+.2f}%, ex_top2={avg_ex2:+.2f}%, approx_comp_ex2={sum_ex2_eq:+.2f}%")

    # Random tie-breaking / random rank across 50 seeds on V3 (proving edge isn't lucky tie-break!)
    rng = np.random.default_rng(42)
    mc_a3, mc_a3_oos, mc_b3, mc_b2 = [], [], [], []
    for seed in range(50):
        tv = t_v3.copy()
        tv["rand_rk"] = rng.random(len(tv))
        tvs = tv[tv["in_univ_sub100"] == 1].copy()
        fa_r, _ = simulate_with_log(tv, stock_bars, cal_df, max_slots=3, max_per_industry=1, max_per_cluster=99, rank_col="rand_rk")
        fb3_r, _ = simulate_with_log(tvs, stock_bars, cal_df, max_slots=3, max_per_industry=1, max_per_cluster=99, rank_col="rand_rk")
        fb2_r, _ = simulate_with_log(tvs, stock_bars, cal_df, max_slots=2, max_new_per_day=1, max_per_industry=1, max_per_cluster=99, rank_col="rand_rk")
        mc_a3.append(fa_r["ret_pct"])
        mc_a3_oos.append(fa_r["cont_oos_pct"])
        mc_b3.append(fb3_r["ret_pct"])
        mc_b2.append(fb2_r["ret_pct"])
    print(f"  50-Seed Random Rank MC (V3): A3 FULL med={np.median(mc_a3):+.2f}% [p25={np.percentile(mc_a3,25):+.2f}%, p75={np.percentile(mc_a3,75):+.2f}%], OOS med={np.median(mc_a3_oos):+.2f}%")
    print(f"  50-Seed Random Rank MC (V3): B3 FULL med={np.median(mc_b3):+.2f}% [p25={np.percentile(mc_b3,25):+.2f}%, p75={np.percentile(mc_b3,75):+.2f}%]")
    print(f"  50-Seed Random Rank MC (V3): B2 FULL med={np.median(mc_b2):+.2f}% [p25={np.percentile(mc_b2,25):+.2f}%, p75={np.percentile(mc_b2,75):+.2f}%]")

    # Pool breakdown of V3 A3
    print("\n=== 4. V3 POOL & SPLIT BREAKDOWN ===")
    for (sp, pb), g in log_v3_a.groupby(["split", "pool_bucket"]):
        s = summarize_trades(g)
        print(f"  {sp:3s} | {pb:4s}: n={s['n']:2d}, win={s['win_pct']:4.1f}%, avg={s['avg_ret']:+5.2f}%, PF={s['pf']:4.2f}, MAE3={s['mae3_med']:+5.2f}%, Esc3={s['esc3_pct']:4.1f}%")

    # Monthly P&L of V3 A3
    print("\n=== 5. V3 MONTHLY TRADE BREAKDOWN (Univ A, 3-Slot) ===")
    log_v3_a["ym"] = log_v3_a["buy_date"].str.slice(0, 7)
    for ym, g in log_v3_a.groupby("ym"):
        print(f"  {ym}: n={len(g):2d}, wins={(g['net_ret']>0).sum():2d}, avg={g['net_ret'].mean():+6.2f}%, sum_slot_contrib={(g['net_ret']/3.0).sum():+6.2f}%")

    out["v3_a3_trades"] = log_v3_a[cols].to_dict("records")
    out["v3_b2_trades"] = log_v3_b2[cols].to_dict("records")
    out["mc_50_seeds"] = {
        "A3_med": round(float(np.median(mc_a3)), 2),
        "A3_p25": round(float(np.percentile(mc_a3, 25)), 2),
        "A3_p75": round(float(np.percentile(mc_a3, 75)), 2),
        "A3_oos_med": round(float(np.median(mc_a3_oos)), 2),
        "B3_med": round(float(np.median(mc_b3)), 2),
        "B3_p25": round(float(np.percentile(mc_b3, 25)), 2),
        "B3_p75": round(float(np.percentile(mc_b3, 75)), 2),
        "B2_med": round(float(np.median(mc_b2)), 2),
        "B2_p25": round(float(np.percentile(mc_b2, 25)), 2),
        "B2_p75": round(float(np.percentile(mc_b2, 75)), 2),
    }
    (OUT_DIR / "step6c_stress_test.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
