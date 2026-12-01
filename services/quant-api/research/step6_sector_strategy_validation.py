"""Step 6: Validate Sector-Linkage Enhancements in 2~3 Slot Concentrated Portfolios (IS vs OOS).

Tests incremental sector upgrades on top of our validated Step 4 state-machine systems:
  - Base: Step 4 UNIFIED_PRO (dual_ma20 & triple_gate) without sector linkage upgrades
  - +S1:  Max-1-per-industry & brother-cluster slot diversification (prevents 3-slot single-theme blowup)
  - +S2:  Trigger-day sector confirmation (theme main_net_amount > 0 OR industry positive resonance)
  - +S3:  Cross-pool theme resonance priority & burst-pool unlocking (only when same theme has >=2 trend stocks OR low-dist reclaim)
  - +S4:  Intra-sector Leader+Lockup ranking (low turnover + T0 leadership + theme net inflow)
  - +S5:  Full Sector-Enhanced System (S1 + S2 + S3 + S4)
  - +S6:  Dedicated Cross-Pool Resonance & Mainline Sector Rotation Strategy (testing if strong-theme filter improves OOS!)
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
from step5_sector_linkage import build_theme_intelligence, enrich_events_with_themes

# Brother-industry macro clusters (derived from Step 5 high-correlation pairs!)
BROTHER_CLUSTER = {
    "半导体": "泛科技硬件",
    "元器件": "泛科技硬件",
    "通信设备": "泛科技硬件",
    "IT设备": "泛科技硬件",
    "消费电子": "泛科技硬件",
    "软件服务": "AI软件互联网",
    "互联网": "AI软件互联网",
    "生物制药": "医药医疗",
    "化学制药": "医药医疗",
    "医疗保健": "医药医疗",
    "中成药": "医药医疗",
    "专用机械": "机械制造",
    "机械基件": "机械制造",
    "汽车配件": "机械制造",
    "电气设备": "新能源电力",
    "化工原料": "周期材料",
    "小金属": "周期材料",
    "有色": "周期材料",
}


def simulate_sector_aware_portfolio(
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
) -> dict[str, Any]:
    """Portfolio simulator supporting industry & brother-cluster slot diversification caps."""
    cal = cal_df[(cal_df["trade_date"] >= start_date) & (cal_df["trade_date"] <= end_date)].sort_values("td_idx")
    td_list = cal["td_idx"].tolist()
    td_to_date = dict(zip(cal["td_idx"], cal["trade_date"]))
    min_td, max_td = td_list[0], td_list[-1]

    cand = trades_df[(trades_df["buy_td"] >= min_td) & (trades_df["buy_td"] <= max_td)].copy()
    cands_by_td = {int(td): grp.sort_values(rank_col, ascending=False) for td, grp in cand.groupby("buy_td")}

    cash = initial_capital
    positions: dict[str, dict[str, Any]] = {}
    executed: list[dict[str, Any]] = []
    daily_eq: list[dict[str, Any]] = []

    for td in td_list:
        dt_str = td_to_date[td]

        # Exits
        for code in [c for c, p in positions.items() if p["exit_td"] <= td]:
            pos = positions.pop(code)
            proceeds = pos["alloc"] * (1.0 + pos["net_ret"] / 100.0)
            cash += proceeds
            executed.append({**pos["row"], "alloc": pos["alloc"], "pnl": proceeds - pos["alloc"]})

        # Pre-entry equity
        pv = 0.0
        for code, pos in positions.items():
            sb = stock_bars.get(code)
            if sb is not None and td in sb.index:
                pos["last_px"] = float(sb.loc[td, "close"])
            pv += pos["alloc"] * (pos["last_px"] / pos["buy_px"])
        cur_eq = cash + pv

        # Entries with industry / brother-cluster cap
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

        # EOD MTM
        eod_pv = 0.0
        for code, pos in positions.items():
            sb = stock_bars.get(code)
            if sb is not None and td in sb.index:
                pos["last_px"] = float(sb.loc[td, "close"])
            eod_pv += pos["alloc"] * (pos["last_px"] / pos["buy_px"])
        daily_eq.append({"trade_date": dt_str, "equity": cash + eod_pv, "n_pos": len(positions)})

    for code, pos in list(positions.items()):
        mtm_ret = ((pos["last_px"] * (1.0 - COST_ONE_WAY)) / (pos["buy_px"] * (1.0 + COST_ONE_WAY)) - 1.0) * 100.0
        executed.append({**pos["row"], "net_ret": mtm_ret, "exit_reason": "OPEN_MTM"})

    eq_df = pd.DataFrame(daily_eq)
    eq_df["ret"] = eq_df["equity"].pct_change().fillna(0.0)
    eq_df["dd"] = (eq_df["equity"] / eq_df["equity"].cummax() - 1.0) * 100.0
    tot = (float(eq_df["equity"].iloc[-1]) / initial_capital - 1.0) * 100.0
    mdd = float(eq_df["dd"].min())
    ann = ((float(eq_df["equity"].iloc[-1]) / initial_capital) ** (242.0 / max(len(eq_df), 1)) - 1.0) * 100.0 if len(eq_df) >= 10 else tot
    calmar = ann / abs(mdd) if mdd < -1e-6 else 99.0

    et = pd.DataFrame(executed)
    ts = summarize_trades(et) if len(et) else {"n": 0}
    return {
        "ret_pct": round(tot, 2),
        "max_dd_pct": round(mdd, 2),
        "calmar": round(calmar, 2),
        "n": ts.get("n", 0),
        "win_pct": ts.get("win_pct", 0.0),
        "avg_ret": ts.get("avg_ret", 0.0),
        "pf": ts.get("pf", 0.0),
        "mae3_med": ts.get("mae3_med", 0.0),
        "esc3_pct": ts.get("esc3_pct", 0.0),
    }


def generate_sector_enhanced_trades(
    ev: pd.DataFrame,
    stock_bars: dict[str, pd.DataFrame],
    th_by_date: dict[str, dict[str, dict[str, Any]]],
    ind_lookup: dict[tuple[str, str], dict[str, Any]],
    *,
    gate_mode: str,
    require_sector_confirm: bool = False,
    require_theme_ma10: bool = False,
    require_theme_net_pos: bool = False,
    require_cross_pool_or_mainline: bool = False,
    exclude_weak_industries: bool = False,
    use_sector_rank: bool = False,
) -> pd.DataFrame:
    """Generate trades with modular sector-linkage toggles (100% causal)."""
    ex_b = ExitConfig("b", "split_trail", hard_stop_pct=0.075, use_close_struct_stop=True, tp1_pct=0.08, tp1_fraction=0.50, trail_ma="ma5", trail_dd_pct=0.06, max_hold=9)
    ex_t = ExitConfig("t", "split_trail", hard_stop_pct=0.085, use_close_struct_stop=True, tp1_pct=0.10, tp1_fraction=0.50, trail_ma="ma10", trail_dd_pct=0.075, max_hold=18)

    # Weak industries identified STRICTLY from IS_EX_APRIL / IS diagnostics (optional ablation!)
    # Note: we check if dynamic causal theme/industry rules outperform static industry lists!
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
        t0_th_zt = int(r.get("lead_th_zt", 0) or 0)
        t0_th_sweet = 2 <= t0_th_zt <= 5  # Avoid isolated 0-zt AND climax 6+ zt!

        if require_cross_pool_or_mainline and not (cross_pool_hit or t0_th_sweet):
            continue

        t0 = int(r["td_idx"])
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
        ep = float(r["entry_price_qfq"]) if pd.notna(r["entry_price_qfq"]) else t0_c

        def _sec_ok(td_str: str) -> tuple[bool, float, float, int]:
            th_st = th_by_date.get(td_str, {}).get(lead_th, {}) if lead_th else {}
            ind_st = ind_lookup.get((td_str, ind), {})
            th_net = float(th_st.get("net_yi", 0.0)) if th_st else 0.0
            th_m10 = int(th_st.get("th_above_ma10", 0)) if th_st else 0
            th_zt = int(th_st.get("th_zt_cnt", 0)) if th_st else 0
            ind_pct = float(ind_st.get("ind_pct", 0.0)) if ind_st else 0.0
            ok = True
            if require_theme_ma10 and th_m10 == 0:
                ok = False
            if require_theme_net_pos and th_net <= 0:
                ok = False
            if require_sector_confirm and not (th_net > 0 or ind_pct > 0.2):
                ok = False
            return ok, th_net, ind_pct, th_zt

        sig = None
        ecfg = ex_b if pb == "爆发池" else ex_t

        if pb == "爆发池":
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
                o, l, c, pct = float(b["open"]), float(b["low"]), float(b["close"]), float(b["pct_chg"])
                ma5 = float(b["ma5"]) if pd.notna(b["ma5"]) else c
                ma10 = float(b["ma10"]) if pd.notna(b["ma10"]) else c
                cpos = float(b["close_pos"]) if pd.notna(b["close_pos"]) else 0.5
                vm = float(b["vol_mult_5d"]) if pd.notna(b["vol_mult_5d"]) else 1.0
                turn = float(b["turnover_rate"]) if pd.notna(b["turnover_rate"]) else 10.0
                p_o, p_c, p_l = float(prev_bar["open"]), float(prev_bar["close"]), float(prev_bar["low"])
                p_turn = float(prev_bar["turnover_rate"]) if pd.notna(prev_bar["turnover_rate"]) else 10.0
                if c < o or pct < -0.5:
                    had_red = True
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
                    ok_s, th_net, ind_pct, th_zt = _sec_ok(str(b["trade_date"]))
                    if ok_s:
                        sig = {"buy_td": int(b["td_idx"]), "buy_date": str(b["trade_date"]), "buy_px": c, "obs_days": i + 1, "struct_low": min(l, p_l, ma10 * 0.985), "trigger_bar": b, "th_net": th_net, "ind_pct": ind_pct, "th_zt": th_zt}
                        break
                if c < ma10 * 0.965 and c < t0_l * 0.97:
                    break
                if vm >= 2.8 and pct <= -3.5:
                    break
                if c >= ep * 1.18:
                    break
                prev_bar = b

        elif pb == "趋势池":
            # Path 1: T0 shrunk dip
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
                ok_s, th_net, ind_pct, th_zt = _sec_ok(str(bar0["trade_date"]))
                if ok_s:
                    sig = {"buy_td": t0, "buy_date": str(bar0["trade_date"]), "buy_px": t0_c, "obs_days": 0, "struct_low": min(t0_l, float(bar0["ma10"]) * 0.985), "trigger_bar": bar0, "th_net": th_net, "ind_pct": ind_pct, "th_zt": th_zt}

            # Path 2: T0 strong/ZT shrunk dip
            if sig is None and t0_strong:
                obs = sb[sb["td_idx"] > t0].head(6)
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
                        and passes_dual_ma20_gate(b, gate_mode)
                        and v_vs_t0 <= 0.78
                        and turn <= 16.0
                        and c >= ma5 * 0.975
                        and c >= t0_l * 0.99
                        and ((c > o and cpos >= 0.55 and pct <= 7.0) or (cpos >= 0.68 and -2.0 <= pct <= 5.0))
                    ):
                        ok_s, th_net, ind_pct, th_zt = _sec_ok(str(b["trade_date"]))
                        if ok_s:
                            sig = {"buy_td": int(b["td_idx"]), "buy_date": str(b["trade_date"]), "buy_px": c, "obs_days": i + 1, "struct_low": min(l, ma5 * 0.975), "trigger_bar": b, "th_net": th_net, "ind_pct": ind_pct, "th_zt": th_zt}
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
        turn_val = float(tbar.get("turnover_rate", 12.0) or 12.0)
        ind_zt = max(float(bar0.get("ind_zt_cnt", 0.0) or 0.0), float(tbar.get("ind_zt_cnt", 0.0) or 0.0))

        if use_sector_rank:
            # Sector-enhanced causal rank: Cross-pool theme resonance + theme sweet-spot (2~5 ZT) + theme net inflow + low turnover lockup + T0 leader!
            rk = (
                (3.0 if cross_pool_hit else 0.0)
                + (2.5 if t0_is_zt else 0.0)
                + (2.0 if 2 <= sig["th_zt"] <= 5 else (-1.0 if sig["th_zt"] == 0 else 0.5))
                + (1.5 if sig["th_net"] > 0 else 0.0)
                + (1.0 if sig["ind_pct"] > 0.2 else 0.0)
                + max(0.0, 15.0 - turn_val) * 0.3
            )
        else:
            rk = (
                (3.0 if t0_is_zt else 0.0)
                + min(ind_zt, 6.0) * 0.6
                + max(0.0, 15.0 - turn_val) * 0.25
                + float(tbar.get("close_pos", 0.5) or 0.5) * 1.2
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
    th_bundle = build_theme_intelligence(con)
    ind_daily = con.execute(
        """
        SELECT c.td_idx, b.trade_date, COALESCE(NULLIF(s.industry, ''), '其他') AS industry,
               AVG(b.pct_chg) AS ind_pct
        FROM daily_bars b
        JOIN trade_calendar c ON b.trade_date = c.trade_date
        LEFT JOIN stock_basic s ON b.code = s.code
        GROUP BY 1, 2, 3
        """
    ).df()
    con.close()
    ind_lookup = ind_daily.set_index(["trade_date", "industry"])[["ind_pct"]].to_dict("index")

    ev = pd.read_csv(OUT_DIR / "enriched_pool_events_with_themes.csv")

    configs = [
        # (Label, gate, sec_confirm, th_ma10, th_net, cross_or_main, sec_rank, max_ind, max_clu)
        ("0_基线_UNIFIED_dual_ma20(无板块增强)", "dual_ma20", False, False, False, False, False, 99, 99),
        ("S1_+单行业/兄弟板块限1槽(去重风控)", "dual_ma20", False, False, False, False, False, 1, 1),
        ("S2_+买点当日板块转强/净流入确认", "dual_ma20", True, False, False, False, False, 1, 1),
        ("S3_+主题材MA10+主力净流入>0", "dual_ma20", False, True, True, False, True, 1, 1),
        ("S4_+跨池共振/甜区(2~5板)+板块排序", "dual_ma20", True, False, False, True, True, 1, 1),
        ("S5_全套板块增强(S1+S2+S4)_dual_ma20", "dual_ma20", True, True, False, True, True, 1, 1),
        ("0_基线_UNIFIED_triple_gate(无板块增强)", "triple_gate", False, False, False, False, False, 99, 99),
        ("T1_+单行业/兄弟板块限1槽(triple_gate)", "triple_gate", False, False, False, False, False, 1, 1),
        ("T2_+买点当日板块确认+板块排序(triple)", "triple_gate", True, False, False, False, True, 1, 1),
        ("T3_+题材MA10+净流入+去重(triple)", "triple_gate", False, True, True, False, True, 1, 1),
        ("T4_+跨池/甜区+板块确认+去重(triple)", "triple_gate", True, False, False, True, True, 1, 1),
    ]

    results: dict[str, Any] = {"univ_all_3slot": {}, "univ_sub100_3slot": {}, "univ_sub100_2slot": {}}
    print("=== SECTOR-ENHANCED 3-SLOT PORTFOLIO ABLATION (UNIVERSE A: 全A除ST北交) ===")
    print(f"{'Config':38s} | {'IS_Ret':>7s} {'IS_DD':>7s} {'IS_N':>4s} {'IS_W%':>5s} {'IS_M3':>6s} | {'OOS_Ret':>7s} {'OOS_DD':>7s} {'OOS_N':>5s} | {'FULL_Ret':>8s} {'FULL_DD':>7s} {'Calmar':>6s}")

    for lbl, gm, sc, tm10, tnet, cpm, srk, mi, mc in configs:
        tdf = generate_sector_enhanced_trades(
            ev, stock_bars, th_bundle["th_by_date"], ind_lookup,
            gate_mode=gm,
            require_sector_confirm=sc,
            require_theme_ma10=tm10,
            require_theme_net_pos=tnet,
            require_cross_pool_or_mainline=cpm,
            use_sector_rank=srk,
        )
        tdf_sub = tdf[tdf["in_univ_sub100"] == 1].copy() if len(tdf) else tdf

        rec_all = {}
        rec_sub3 = {}
        rec_sub2 = {}
        for sp, sd, ed in [("IS", "2025-11-10", IS_END_DATE), ("OOS", OOS_START_DATE, "2026-11-30"), ("FULL", "2025-11-10", "2026-11-30")]:
            rec_all[sp] = simulate_sector_aware_portfolio(tdf, stock_bars, cal_df, max_slots=3, max_new_per_day=2, max_per_industry=mi, max_per_cluster=mc, start_date=sd, end_date=ed)
            rec_sub3[sp] = simulate_sector_aware_portfolio(tdf_sub, stock_bars, cal_df, max_slots=3, max_new_per_day=2, max_per_industry=mi, max_per_cluster=mc, start_date=sd, end_date=ed)
            rec_sub2[sp] = simulate_sector_aware_portfolio(tdf_sub, stock_bars, cal_df, max_slots=2, max_new_per_day=1, max_per_industry=mi, max_per_cluster=mc, start_date=sd, end_date=ed)

        results["univ_all_3slot"][lbl] = rec_all
        results["univ_sub100_3slot"][lbl] = rec_sub3
        results["univ_sub100_2slot"][lbl] = rec_sub2

        ip, op, fp = rec_all["IS"], rec_all["OOS"], rec_all["FULL"]
        print(
            f"{lbl:38s} | {ip['ret_pct']:+6.1f}% {ip['max_dd_pct']:+6.1f}% {ip['n']:4d} {ip['win_pct']:4.1f}% {ip['mae3_med']:+5.2f}% | "
            f"{op['ret_pct']:+6.1f}% {op['max_dd_pct']:+6.1f}% {op['n']:5d} | "
            f"{fp['ret_pct']:+7.1f}% {fp['max_dd_pct']:+6.1f}% {fp['calmar']:6.2f}"
        )

    print("\n=== SECTOR-ENHANCED 3-SLOT PORTFOLIO ABLATION (UNIVERSE B: 主板+创业板 <100元) ===")
    print(f"{'Config (Sub100, 3-Slot)':38s} | {'IS_Ret':>7s} {'IS_DD':>7s} {'IS_N':>4s} {'IS_W%':>5s} {'IS_M3':>6s} | {'OOS_Ret':>7s} {'OOS_DD':>7s} {'OOS_N':>5s} | {'FULL_Ret':>8s} {'FULL_DD':>7s} {'Calmar':>6s}")
    for lbl, *_ in configs:
        r = results["univ_sub100_3slot"][lbl]
        ip, op, fp = r["IS"], r["OOS"], r["FULL"]
        print(
            f"{lbl:38s} | {ip['ret_pct']:+6.1f}% {ip['max_dd_pct']:+6.1f}% {ip['n']:4d} {ip['win_pct']:4.1f}% {ip['mae3_med']:+5.2f}% | "
            f"{op['ret_pct']:+6.1f}% {op['max_dd_pct']:+6.1f}% {op['n']:5d} | "
            f"{fp['ret_pct']:+7.1f}% {fp['max_dd_pct']:+6.1f}% {fp['calmar']:6.2f}"
        )

    print("\n=== SECTOR-ENHANCED 2-SLOT ULTRA-CONCENTRATED (UNIVERSE B: 主创<100元, 50%/槽) ===")
    for lbl, *_ in configs:
        r = results["univ_sub100_2slot"][lbl]
        ip, op, fp = r["IS"], r["OOS"], r["FULL"]
        print(
            f"  {lbl:38s} | IS:{ip['ret_pct']:+6.1f}% (DD {ip['max_dd_pct']:+5.1f}%, n={ip['n']:2d}) | "
            f"OOS:{op['ret_pct']:+6.1f}% (DD {op['max_dd_pct']:+5.1f}%, n={op['n']:2d}) | "
            f"FULL:{fp['ret_pct']:+6.1f}% (DD {fp['max_dd_pct']:+5.1f}%, Calmar={fp['calmar']:5.2f})"
        )

    (OUT_DIR / "step6_sector_validation.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
