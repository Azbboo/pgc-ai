"""Step 6b: Deep Diagnostics, Granular Cap Ablation, Sector-Native Strategies & Case Studies.

Answers 4 scientific follow-ups from Step 5 & Step 6:
  1. Why did S1 (brother-cluster cap=1) hurt Universe A while helping Universe B?
     Compare max_ind=99/max_clu=99 vs max_ind=1/max_clu=99 vs max_ind=1/max_clu=1.
  2. Inspect exact Aug->Sep cross-boundary trades explaining FULL vs IS*OOS.
  3. Test Sector-Native higher-frequency configs (Cross-Pool Resonance, 4-Quadrant Sector Reversal,
     Relaxed eq_above_ma10 + Theme MA10 + Net Inflow > 0).
  4. Audit theme_jx_members snapshot invariance + IS vs OOS industry stability + concrete stock cases.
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
from portfolio_engine import COST_ONE_WAY
from step2_backtest_engine import ExitConfig, simulate_trade_exit, summarize_trades
from step3_deep_ablation import compute_eq_market_regime
from step4_portfolio_validation import passes_dual_ma20_gate
from step5_sector_linkage import build_theme_intelligence
from step6_sector_strategy_validation import (
    BROTHER_CLUSTER,
    generate_sector_enhanced_trades,
)


def simulate_with_log(
    trades_df: pd.DataFrame,
    stock_bars: dict[str, pd.DataFrame],
    cal_df: pd.DataFrame,
    *,
    max_slots: int = 3,
    max_new_per_day: int = 2,
    max_per_industry: int = 99,
    max_per_cluster: int = 99,
    rank_col: str = "rank_score",
    start_date: str = "2025-11-10",
    end_date: str = "2026-11-30",
    initial_capital: float = 1_000_000.0,
) -> tuple[dict[str, Any], pd.DataFrame]:
    cal = cal_df[(cal_df["trade_date"] >= start_date) & (cal_df["trade_date"] <= end_date)].sort_values("td_idx")
    td_list = cal["td_idx"].tolist()
    td_to_date = dict(zip(cal["td_idx"], cal["trade_date"]))
    min_td, max_td = td_list[0], td_list[-1]

    cand = trades_df[(trades_df["buy_td"] >= min_td) & (trades_df["buy_td"] <= max_td)].copy() if len(trades_df) else pd.DataFrame()
    cands_by_td = {int(td): grp.sort_values(rank_col, ascending=False) for td, grp in cand.groupby("buy_td")} if len(cand) else {}

    cash = initial_capital
    positions: dict[str, dict[str, Any]] = {}
    executed: list[dict[str, Any]] = []
    daily_eq: list[dict[str, Any]] = []

    for td in td_list:
        dt_str = td_to_date[td]
        for code in [c for c, p in positions.items() if p["exit_td"] <= td]:
            pos = positions.pop(code)
            proceeds = pos["alloc"] * (1.0 + pos["net_ret"] / 100.0)
            cash += proceeds
            executed.append({**pos["row"], "alloc": pos["alloc"], "pnl": proceeds - pos["alloc"]})

        pv = 0.0
        for code, pos in positions.items():
            sb = stock_bars.get(code)
            if sb is not None and td in sb.index:
                pos["last_px"] = float(sb.loc[td, "close"])
            pv += pos["alloc"] * (pos["last_px"] / pos["buy_px"])
        cur_eq = cash + pv

        free = max_slots - len(positions)
        if free > 0 and td in cands_by_td:
            opened = 0
            for _, row in cands_by_td[td].iterrows():
                if free <= 0 or opened >= max_new_per_day:
                    break
                code = str(row["code"])
                if code in positions:
                    continue
                ind = str(row.get("industry", "其他"))
                clu = BROTHER_CLUSTER.get(ind, ind)
                cur_ind_cnt = sum(1 for p in positions.values() if p["industry"] == ind)
                cur_clu_cnt = sum(1 for p in positions.values() if p["cluster"] == clu)
                if cur_ind_cnt >= max_per_industry or cur_clu_cnt >= max_per_cluster:
                    continue
                alloc = min(cash, cur_eq / max_slots)
                if alloc < cur_eq * 0.15:
                    break
                cash -= alloc
                positions[code] = {
                    "code": code,
                    "industry": ind,
                    "cluster": clu,
                    "buy_td": int(row["buy_td"]),
                    "exit_td": int(row["exit_td"]),
                    "buy_px": float(row["buy_px"]),
                    "last_px": float(row["buy_px"]),
                    "net_ret": float(row["net_ret"]),
                    "alloc": alloc,
                    "row": row.to_dict(),
                }
                free -= 1
                opened += 1

        eod_pv = 0.0
        for code, pos in positions.items():
            sb = stock_bars.get(code)
            if sb is not None and td in sb.index:
                pos["last_px"] = float(sb.loc[td, "close"])
            eod_pv += pos["alloc"] * (pos["last_px"] / pos["buy_px"])
        daily_eq.append({"trade_date": dt_str, "equity": cash + eod_pv, "n_pos": len(positions)})

    for code, pos in list(positions.items()):
        mtm_ret = ((pos["last_px"] * (1.0 - COST_ONE_WAY)) / (pos["buy_px"] * (1.0 + COST_ONE_WAY)) - 1.0) * 100.0
        executed.append({**pos["row"], "net_ret": mtm_ret, "exit_reason": "OPEN_MTM", "alloc": pos["alloc"]})

    eq_df = pd.DataFrame(daily_eq)
    eq_df["dd"] = (eq_df["equity"] / eq_df["equity"].cummax() - 1.0) * 100.0
    tot = (float(eq_df["equity"].iloc[-1]) / initial_capital - 1.0) * 100.0
    mdd = float(eq_df["dd"].min())
    ann = ((float(eq_df["equity"].iloc[-1]) / initial_capital) ** (242.0 / max(len(eq_df), 1)) - 1.0) * 100.0 if len(eq_df) >= 10 else tot
    calmar = ann / abs(mdd) if mdd < -1e-6 else 99.0

    # Also compute true FULL-continuity IS and OOS period returns directly from FULL equity curve!
    eq_is = eq_df[eq_df["trade_date"] <= IS_END_DATE]
    eq_oos = eq_df[eq_df["trade_date"] >= OOS_START_DATE]
    cont_is = (float(eq_is["equity"].iloc[-1]) / initial_capital - 1.0) * 100.0 if len(eq_is) else 0.0
    cont_oos = (float(eq_oos["equity"].iloc[-1]) / float(eq_is["equity"].iloc[-1]) - 1.0) * 100.0 if (len(eq_is) and len(eq_oos)) else 0.0

    et = pd.DataFrame(executed)
    ts = summarize_trades(et) if len(et) else {"n": 0}
    stats = {
        "ret_pct": round(tot, 2),
        "max_dd_pct": round(mdd, 2),
        "calmar": round(calmar, 2),
        "cont_is_pct": round(cont_is, 2),
        "cont_oos_pct": round(cont_oos, 2),
        "n": ts.get("n", 0),
        "win_pct": ts.get("win_pct", 0.0),
        "avg_ret": ts.get("avg_ret", 0.0),
        "pf": ts.get("pf", 0.0),
        "mae3_med": ts.get("mae3_med", 0.0),
        "esc3_pct": ts.get("esc3_pct", 0.0),
    }
    return stats, et


def generate_sector_native_trades(
    ev: pd.DataFrame,
    stock_bars: dict[str, pd.DataFrame],
    th_by_date: dict[str, dict[str, dict[str, Any]]],
    ind_lookup: dict[tuple[str, str], dict[str, Any]],
    *,
    mode: str,
) -> pd.DataFrame:
    """Test higher-frequency sector-native strategies (100% causal)."""
    ex_b = ExitConfig("b", "split_trail", hard_stop_pct=0.075, use_close_struct_stop=True, tp1_pct=0.08, tp1_fraction=0.50, trail_ma="ma5", trail_dd_pct=0.06, max_hold=9)
    ex_t = ExitConfig("t", "split_trail", hard_stop_pct=0.085, use_close_struct_stop=True, tp1_pct=0.10, tp1_fraction=0.50, trail_ma="ma10", trail_dd_pct=0.075, max_hold=18)

    rows = []
    last_exit: dict[str, int] = {}

    for _, r in ev.sort_values(["td_idx", "code"]).iterrows():
        code = str(r["code"]).zfill(6)
        pb = str(r["pool_bucket"])
        if pb == "双池共振" or code not in stock_bars:
            continue
        if int(r.get("repeat_10d", 0)) >= 2 or float(r.get("day_pool_total", 0)) > 34:
            continue

        ind = str(r.get("industry", "其他"))
        lead_th = str(r.get("lead_th_sym", ""))
        cross_pool_hit = (pb == "趋势池" and int(r.get("other_burst_th_t0", 0)) >= 1) or (
            pb == "爆发池" and int(r.get("other_trend_th_t0", 0)) >= 2
        )
        if mode == "cross_pool_only" and not cross_pool_hit:
            continue

        t0 = int(r["td_idx"])
        sb = stock_bars[code]
        if t0 not in sb.index:
            continue
        bar0 = sb.loc[t0]
        t0_o, t0_l, t0_c, t0_v = float(bar0["open"]), float(bar0["low"]), float(bar0["close"]), float(bar0["vol"])
        t0_pct = float(bar0["pct_chg"])
        t0_cpos = float(bar0["close_pos"]) if pd.notna(bar0["close_pos"]) else 0.5
        t0_turn = float(bar0["turnover_rate"]) if pd.notna(bar0["turnover_rate"]) else 10.0
        t0_vm = float(bar0["vol_mult_5d"]) if pd.notna(bar0["vol_mult_5d"]) else 1.0
        t0_is_zt = int(bar0["close_limit_up"]) == 1
        t0_strong = t0_is_zt or (t0_pct >= 5.0 and t0_cpos >= 0.78)
        ep = float(r["entry_price_qfq"]) if pd.notna(r["entry_price_qfq"]) else t0_c

        def _gate(b: pd.Series) -> tuple[bool, float, float, int]:
            td_str = str(b["trade_date"])
            th_st = th_by_date.get(td_str, {}).get(lead_th, {}) if lead_th else {}
            ind_st = ind_lookup.get((td_str, ind), {})
            th_net = float(th_st.get("net_yi", 0.0)) if th_st else 0.0
            th_m10 = int(th_st.get("th_above_ma10", 0)) if th_st else 0
            th_zt = int(th_st.get("th_zt_cnt", 0)) if th_st else 0
            ind_pct = float(ind_st.get("ind_pct", 0.0)) if ind_st else 0.0
            ind_m10 = int(ind_st.get("ind_above_ma10", 0)) if ind_st else 0

            eq_m10 = int(b.get("eq_above_ma10", 0) or 0) == 1
            eq_m20 = int(b.get("eq_above_ma20", 0) or 0) == 1
            s_m20 = float(b["close"]) >= float(b["ma20"]) if pd.notna(b["ma20"]) else True

            if mode == "cross_pool_only":
                ok = eq_m10 and s_m20 and (th_net > 0 or ind_pct > 0.2)
            elif mode == "quadrant_reversal":
                # 4-Quadrant winner: 行业前期调整(跌破MA10) x 当日板块共振翻红 + 题材净流入>0 + 个股站MA20 + 全A站MA10
                ok = (ind_m10 == 0) and (ind_pct > 0.3) and (th_net > 0) and s_m20 and eq_m10
            elif mode == "eq_ma10_theme_strong":
                # Relaxed market gate (eq_above_ma10 instead of eq_above_ma20) + Theme MA10 + Theme Net Inflow > 0!
                ok = eq_m10 and s_m20 and (th_m10 == 1) and (th_net > 0)
            elif mode == "dual_ma20_low_turn_theme":
                # dual_ma20 + Theme MA10 + Theme Net Inflow > 0 (same as S3, plus relaxed path2 for all Trend stocks)
                ok = eq_m20 and s_m20 and (th_m10 == 1) and (th_net > 0)
            else:
                ok = False
            return ok, th_net, ind_pct, th_zt

        sig = None
        ecfg = ex_b if pb == "爆发池" else ex_t

        if pb == "趋势池":
            # Path 1: T0 shrunk dip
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
                    sig = {"buy_td": t0, "buy_date": str(bar0["trade_date"]), "buy_px": t0_c, "obs_days": 0, "struct_low": min(t0_l, float(bar0["ma10"]) * 0.985), "trigger_bar": bar0, "th_net": th_net, "ind_pct": ind_pct, "th_zt": th_zt}

            # Path 2: T+1..T+8 shrunk pullback & confirmation (open to ALL trend stocks when mode != dual_ma20_low_turn_theme or t0_strong)
            if sig is None and (t0_strong or mode in ("cross_pool_only", "quadrant_reversal", "eq_ma10_theme_strong")):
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
                            sig = {"buy_td": int(b["td_idx"]), "buy_date": str(b["trade_date"]), "buy_px": c, "obs_days": i + 1, "struct_low": min(l, ma10 * 0.985), "trigger_bar": b, "th_net": th_net, "ind_pct": ind_pct, "th_zt": th_zt}
                            break
                    if c < ma10 * 0.96 and c < t0_l * 0.97:
                        break
                    if vm >= 2.8 and pct <= -3.5:
                        break
                    if c >= ep * 1.18:
                        break

        elif pb == "爆发池" and mode in ("cross_pool_only", "eq_ma10_theme_strong"):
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
                        sig = {"buy_td": int(b["td_idx"]), "buy_date": str(b["trade_date"]), "buy_px": c, "obs_days": i + 1, "struct_low": min(l, p_l, ma10 * 0.985), "trigger_bar": b, "th_net": th_net, "ind_pct": ind_pct, "th_zt": th_zt}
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
        rk = (
            (3.0 if cross_pool_hit else 0.0)
            + (2.0 if t0_is_zt else 0.0)
            + (2.0 if 2 <= sig["th_zt"] <= 5 else 0.0)
            + (1.5 if sig["th_net"] > 0 else 0.0)
            + max(0.0, 15.0 - turn_val) * 0.35
        )
        res.update(
            {
                "code": code,
                "name": str(r["name"]),
                "industry": ind,
                "lead_th_name": str(r.get("lead_th_name", "")),
                "in_univ_sub100": int(r["in_univ_sub100"]),
                "pool_bucket": pb,
                "cross_pool_hit": int(cross_pool_hit),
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
    # 0. Check theme_jx_members snapshot invariance
    snap_check = con.execute(
        """
        SELECT COUNT(DISTINCT snap_ym) AS n_snaps,
               MIN(cnt) AS min_edges, MAX(cnt) AS max_edges,
               (SELECT COUNT(*) FROM (SELECT DISTINCT theme_symbol, code FROM theme_jx_members)) AS distinct_edges
        FROM (SELECT snap_ym, COUNT(*) AS cnt FROM theme_jx_members GROUP BY 1)
        """
    ).df()
    print("=== 0. THEME MEMBERSHIP SNAPSHOT AUDIT ===")
    print(snap_check.to_string(index=False))

    th_bundle = build_theme_intelligence(con)
    ind_daily = con.execute(
        """
        SELECT c.td_idx, b.trade_date, COALESCE(NULLIF(s.industry, ''), '其他') AS industry,
               AVG(b.pct_chg) AS ind_pct
        FROM daily_bars b
        JOIN trade_calendar c ON b.trade_date = c.trade_date
        LEFT JOIN stock_basic s ON b.code = s.code
        GROUP BY 1, 2, 3
        ORDER BY 3, 1
        """
    ).df()
    con.close()

    ind_daily["ind_idx"] = ind_daily.groupby("industry")["ind_pct"].transform(lambda s: (1.0 + s.fillna(0.0) / 100.0).cumprod() * 1000.0)
    ind_daily["ind_ma10"] = ind_daily.groupby("industry")["ind_idx"].transform(lambda s: s.rolling(10, min_periods=5).mean())
    ind_daily["ind_above_ma10"] = (ind_daily["ind_idx"] >= ind_daily["ind_ma10"]).astype(int)
    ind_lookup = ind_daily.set_index(["trade_date", "industry"])[["ind_pct", "ind_above_ma10"]].to_dict("index")

    ev = pd.read_csv(OUT_DIR / "enriched_pool_events_with_themes.csv")
    out: dict[str, Any] = {}

    # 1. IS vs OOS Industry Stability
    print("\n=== 1. TOP & WORST INDUSTRIES: IS vs OOS BREAKDOWN (N>=50) ===")
    ev_valid = ev[ev["archetype"] != "尾部未满"].copy()
    ind_rows = []
    for ind, g in ev_valid.groupby("industry"):
        if len(g) < 50:
            continue
        gis = g[g["split"] == "IS"]
        goos = g[g["split"] == "OOS"]
        ind_rows.append(
            {
                "industry": ind,
                "n": len(g),
                "is_n": len(gis),
                "is_r5": round(float(gis["ret_c0_t5"].dropna().mean()), 2),
                "is_dead": round(float((gis["archetype"] == "真死破位型").mean() * 100), 1),
                "oos_n": len(goos),
                "oos_r5": round(float(goos["ret_c0_t5"].dropna().mean()), 2) if len(goos) else None,
                "oos_dead": round(float((goos["archetype"] == "真死破位型").mean() * 100), 1) if len(goos) else None,
                "full_r5": round(float(g["ret_c0_t5"].dropna().mean()), 2),
            }
        )
    ind_df = pd.DataFrame(ind_rows).sort_values("full_r5", ascending=False)
    print(ind_df.to_string(index=False))
    out["industry_is_oos"] = ind_df.to_dict("records")

    # 2. Granular Cap Ablation (No Cap vs Industry Cap=1 vs Cluster Cap=1)
    print("\n=== 2. GRANULAR CAP ABLATION (无去重 vs 仅同行业限1 vs 兄弟板块限1) ===")
    cap_rows = []
    for label, gm, sc, tm10, tnet, srk in [
        ("dual_ma20_基线", "dual_ma20", False, False, False, False),
        ("dual_ma20_S2_板块确认+排序", "dual_ma20", True, False, False, True),
        ("dual_ma20_S3_题材MA10+净流入+排序", "dual_ma20", False, True, True, True),
        ("triple_gate_基线", "triple_gate", False, False, False, False),
        ("triple_gate_T2_板块确认+排序", "triple_gate", True, False, False, True),
        ("triple_gate_T3_题材MA10+净流入+排序", "triple_gate", False, True, True, True),
    ]:
        tdf = generate_sector_enhanced_trades(
            ev, stock_bars, th_bundle["th_by_date"], ind_lookup,
            gate_mode=gm, require_sector_confirm=sc, require_theme_ma10=tm10,
            require_theme_net_pos=tnet, use_sector_rank=srk,
        )
        tdf_sub = tdf[tdf["in_univ_sub100"] == 1].copy() if len(tdf) else tdf
        for cap_name, mi, mc in [("无去重", 99, 99), ("仅同行业限1", 1, 99), ("兄弟板块限1", 1, 1)]:
            fa, log_a = simulate_with_log(tdf, stock_bars, cal_df, max_slots=3, max_per_industry=mi, max_per_cluster=mc)
            fb3, _ = simulate_with_log(tdf_sub, stock_bars, cal_df, max_slots=3, max_per_industry=mi, max_per_cluster=mc)
            fb2, _ = simulate_with_log(tdf_sub, stock_bars, cal_df, max_slots=2, max_new_per_day=1, max_per_industry=mi, max_per_cluster=mc)
            cap_rows.append(
                {
                    "strategy": label,
                    "cap": cap_name,
                    "A3_full": fa["ret_pct"], "A3_dd": fa["max_dd_pct"], "A3_cal": fa["calmar"], "A3_is": fa["cont_is_pct"], "A3_oos": fa["cont_oos_pct"], "A3_n": fa["n"], "A3_m3": fa["mae3_med"],
                    "B3_full": fb3["ret_pct"], "B3_dd": fb3["max_dd_pct"], "B3_cal": fb3["calmar"], "B3_is": fb3["cont_is_pct"], "B3_oos": fb3["cont_oos_pct"], "B3_n": fb3["n"], "B3_m3": fb3["mae3_med"],
                    "B2_full": fb2["ret_pct"], "B2_dd": fb2["max_dd_pct"], "B2_cal": fb2["calmar"], "B2_is": fb2["cont_is_pct"], "B2_oos": fb2["cont_oos_pct"], "B2_n": fb2["n"],
                }
            )
    cap_df = pd.DataFrame(cap_rows)
    print(cap_df.to_string(index=False))
    out["cap_ablation"] = cap_rows

    # 3. Inspect exact trade diffs explaining Universe A S1 vs Baseline & S3 boundary trade
    print("\n=== 3. EXACT TRADE LOG AUDIT: dual_ma20 基线 vs 兄弟板块限1 (Universe A) & S3 FULL ===")
    t_base = generate_sector_enhanced_trades(ev, stock_bars, th_bundle["th_by_date"], ind_lookup, gate_mode="dual_ma20")
    _, log_base = simulate_with_log(t_base, stock_bars, cal_df, max_slots=3, max_per_industry=99, max_per_cluster=99)
    _, log_s1 = simulate_with_log(t_base, stock_bars, cal_df, max_slots=3, max_per_industry=1, max_per_cluster=1)
    b_keys = set(zip(log_base["buy_date"], log_base["code"]))
    s1_keys = set(zip(log_s1["buy_date"], log_s1["code"]))
    print("Blocked by Cluster Cap=1 (in Base but not S1):")
    blocked = log_base[log_base.apply(lambda r: (r["buy_date"], r["code"]) not in s1_keys, axis=1)]
    print(blocked[["buy_date", "exit_date", "code", "name", "industry", "lead_th_name", "buy_px", "net_ret", "mae_3d", "in_univ_sub100"]].to_string(index=False))
    print("\nReplaced in by Cluster Cap=1 (in S1 but not Base):")
    added = log_s1[log_s1.apply(lambda r: (r["buy_date"], r["code"]) not in b_keys, axis=1)]
    print(added[["buy_date", "exit_date", "code", "name", "industry", "lead_th_name", "buy_px", "net_ret", "mae_3d", "in_univ_sub100"]].to_string(index=False))

    t_s3 = generate_sector_enhanced_trades(ev, stock_bars, th_bundle["th_by_date"], ind_lookup, gate_mode="dual_ma20", require_theme_ma10=True, require_theme_net_pos=True, use_sector_rank=True)
    _, log_s3 = simulate_with_log(t_s3, stock_bars, cal_df, max_slots=3, max_per_industry=1, max_per_cluster=99)
    print("\nFull Trade Log of S3 (dual_ma20 + 主题材MA10 + 主力净流入>0 + 仅同行业限1, Univ A):")
    print(log_s3[["buy_date", "exit_date", "code", "name", "pool_bucket", "industry", "lead_th_name", "buy_px", "net_ret", "mae_3d", "exit_reason", "in_univ_sub100"]].to_string(index=False))
    out["s3_trade_log"] = log_s3[["buy_date", "exit_date", "code", "name", "pool_bucket", "industry", "lead_th_name", "buy_px", "net_ret", "mae_3d", "exit_reason", "in_univ_sub100"]].to_dict("records")

    t_t2 = generate_sector_enhanced_trades(ev, stock_bars, th_bundle["th_by_date"], ind_lookup, gate_mode="triple_gate", require_sector_confirm=True, use_sector_rank=True)
    _, log_t2 = simulate_with_log(t_t2, stock_bars, cal_df, max_slots=3, max_per_industry=1, max_per_cluster=1)
    print("\nFull Trade Log of T2 (triple_gate + 买点当日板块确认 + 板块排序 + 兄弟限1, Univ A):")
    print(log_t2[["buy_date", "exit_date", "code", "name", "pool_bucket", "industry", "lead_th_name", "buy_px", "net_ret", "mae_3d", "exit_reason", "in_univ_sub100"]].to_string(index=False))
    out["t2_trade_log"] = log_t2[["buy_date", "exit_date", "code", "name", "pool_bucket", "industry", "lead_th_name", "buy_px", "net_ret", "mae_3d", "exit_reason", "in_univ_sub100"]].to_dict("records")

    # 4. Higher-frequency Sector-Native Strategies
    print("\n=== 4. SECTOR-NATIVE HIGHER-FREQUENCY STRATEGIES (3-SLOT, 仅同行业限1) ===")
    nat_rows = []
    for mode_lbl, mode_key in [
        ("跨池题材共振(eq_ma10+板块确认)", "cross_pool_only"),
        ("四象限冠军_弱势行业共振翻红+净流入", "quadrant_reversal"),
        ("放宽全A站MA10+主题材MA10+净流入>0", "eq_ma10_theme_strong"),
        ("双MA20+全趋势回踩+主题材MA10+净流入", "dual_ma20_low_turn_theme"),
    ]:
        ntdf = generate_sector_native_trades(ev, stock_bars, th_bundle["th_by_date"], ind_lookup, mode=mode_key)
        ntdf_sub = ntdf[ntdf["in_univ_sub100"] == 1].copy() if len(ntdf) else ntdf
        fa, _ = simulate_with_log(ntdf, stock_bars, cal_df, max_slots=3, max_per_industry=1, max_per_cluster=99)
        fb3, _ = simulate_with_log(ntdf_sub, stock_bars, cal_df, max_slots=3, max_per_industry=1, max_per_cluster=99)
        fb2, _ = simulate_with_log(ntdf_sub, stock_bars, cal_df, max_slots=2, max_new_per_day=1, max_per_industry=1, max_per_cluster=99)
        nat_rows.append(
            {
                "mode": mode_lbl,
                "sig_cnt": len(ntdf),
                "A3_is": fa["cont_is_pct"], "A3_oos": fa["cont_oos_pct"], "A3_full": fa["ret_pct"], "A3_dd": fa["max_dd_pct"], "A3_cal": fa["calmar"], "A3_n": fa["n"], "A3_w": fa["win_pct"], "A3_m3": fa["mae3_med"], "A3_e3": fa["esc3_pct"],
                "B3_is": fb3["cont_is_pct"], "B3_oos": fb3["cont_oos_pct"], "B3_full": fb3["ret_pct"], "B3_dd": fb3["max_dd_pct"], "B3_n": fb3["n"],
                "B2_full": fb2["ret_pct"], "B2_dd": fb2["max_dd_pct"],
            }
        )
    nat_df = pd.DataFrame(nat_rows)
    print(nat_df.to_string(index=False))
    out["sector_native_strategies"] = nat_rows

    # 5. Concrete Case Studies: Cross-Pool Resonance & Seesaw Bleed Days
    print("\n=== 5. CASE STUDIES: CROSS-POOL RESONANCE EXAMPLES (TOP DAYS) ===")
    cp_days = (
        ev[(ev["pool_bucket"] == "趋势池") & (ev["other_burst_th_t0"] >= 1)]
        .groupby(["trade_date", "lead_th_name"])
        .agg(
            trend_cnt=("code", "count"),
            trend_r5=("ret_c0_t5", "mean"),
            trend_r10=("ret_c0_t10", "mean"),
            trend_names=("name", lambda s: ",".join(list(s)[:3])),
        )
        .reset_index()
        .sort_values(["trend_cnt", "trend_r10"], ascending=[False, False])
    )
    # Attach matching burst stocks on same day & theme
    burst_map = (
        ev[ev["pool_bucket"].isin(["爆发池", "双池共振"])]
        .groupby(["trade_date", "lead_th_name"])["name"]
        .apply(lambda s: ",".join(list(s)[:3]))
        .to_dict()
    )
    cp_days["burst_names"] = cp_days.apply(lambda r: burst_map.get((r["trade_date"], r["lead_th_name"]), ""), axis=1)
    print(cp_days.head(15).to_string(index=False))
    out["cross_pool_cases"] = cp_days.head(15).to_dict("records")

    # Seesaw real days: when 酿酒 or 食品饮料 excess > +2.0%, what did 通信 & 芯片 do?
    th_d = th_bundle["th_daily"]
    piv = th_d.pivot_table(index="trade_date", columns="theme_name", values="pct_chg")
    mkt_avg = piv.mean(axis=1)
    exc = piv.sub(mkt_avg, axis=0)
    if "酿酒" in exc.columns and "通信" in piv.columns and "芯片" in piv.columns:
        saw_days = exc[exc["酿酒"] >= 2.0].index.tolist()
        saw_tbl = pd.DataFrame(
            {
                "trade_date": saw_days,
                "酿酒_pct": piv.loc[saw_days, "酿酒"].round(2).values,
                "食品饮料_pct": piv.loc[saw_days, "食品饮料"].round(2).values if "食品饮料" in piv.columns else np.nan,
                "通信_pct": piv.loc[saw_days, "通信"].round(2).values,
                "芯片_pct": piv.loc[saw_days, "芯片"].round(2).values,
                "消费电子_pct": piv.loc[saw_days, "消费电子"].round(2).values if "消费电子" in piv.columns else np.nan,
            }
        )
        print("\n=== 6. REAL CAPITAL SEESAW DAYS (酿酒超额 >= +2.0%) ===")
        print(saw_tbl.to_string(index=False))
        out["seesaw_days"] = saw_tbl.to_dict("records")

    (OUT_DIR / "step6b_diagnostics.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
