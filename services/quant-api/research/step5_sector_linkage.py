"""Step 5: Deep Sector & Curated Theme Linkage Analysis (IS Discovery + OOS Consistency).

Covers 6 core empirical dimensions:
  1. Top & Worst Industries / Curated Themes (Mainline Winners vs 1-Day Traps)
  2. Pool-Internal Sector/Theme Clustering & Hot-Streak Lifecycle (孤苗 vs 集群 vs 过热)
  3. Intra-Sector Leader vs Follower Ranking (同板块多只入池买哪一只: 先手/容量/强势/低换手/低位)
  4. Cross-Pool Sector Linkage (同板块不同票: 爆发池点火 <-> 趋势池主升 领先/共振效应)
  5. Sector Trend x Stock Pullback 4-Quadrant Linkage during Observation Window
  6. Co-Occurrence Network (兄弟共振板块/重仓相关性风险) & Capital Seesaw (抽血跷跷板对)
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from itertools import combinations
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


def build_theme_intelligence(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """Compute strictly causal curated-theme daily indices, MA trends, hot streaks & member graph."""
    th_daily = con.execute(
        """
        SELECT c.td_idx, t.trade_date, t.theme_symbol, t.theme_name,
               t.strength, t.pct_chg, t.chg_speed,
               t.amount / 1e8 AS amt_yi,
               t.main_net_amount / 1e8 AS net_yi,
               t.big_order_net_amount / 1e8 AS big_net_yi
        FROM theme_jx_daily t
        JOIN trade_calendar c ON t.trade_date = c.trade_date
        ORDER BY t.theme_symbol, c.td_idx
        """
    ).df()

    # Membership (use latest snapshot '2026-11' since snapshots are consistent; also check count per theme)
    th_mem = con.execute(
        """
        SELECT theme_symbol, code
        FROM theme_jx_members
        WHERE snap_ym = (SELECT MAX(snap_ym) FROM theme_jx_members)
        """
    ).df()
    theme_sizes = th_mem.groupby("theme_symbol")["code"].nunique().to_dict()

    # Also compute daily theme limit-up count from limit_pool + theme_jx_members
    th_zt = con.execute(
        """
        WITH mem AS (
            SELECT theme_symbol, code FROM theme_jx_members
            WHERE snap_ym = (SELECT MAX(snap_ym) FROM theme_jx_members)
        ),
        lp AS (
            SELECT trade_date, code,
                   CASE WHEN limit_type = 'u' AND NOT is_break THEN 1 ELSE 0 END AS is_zt,
                   CASE WHEN limit_type = 'd' AND NOT is_break THEN 1 ELSE 0 END AS is_dt
            FROM limit_pool
        )
        SELECT lp.trade_date, mem.theme_symbol,
               SUM(lp.is_zt) AS th_zt_cnt,
               SUM(lp.is_dt) AS th_dt_cnt
        FROM lp
        JOIN mem ON lp.code = mem.code
        GROUP BY 1, 2
        """
    ).df()

    th_daily = th_daily.merge(th_zt, on=["trade_date", "theme_symbol"], how="left")
    th_daily["th_zt_cnt"] = th_daily["th_zt_cnt"].fillna(0).astype(int)
    th_daily["th_dt_cnt"] = th_daily["th_dt_cnt"].fillna(0).astype(int)
    th_daily["member_cnt"] = th_daily["theme_symbol"].map(theme_sizes).fillna(0).astype(int)

    # Compute causal synthetic theme price index & MA5 / MA10 / MA20 + hot-rank streak
    th_daily = th_daily.sort_values(["theme_symbol", "td_idx"]).reset_index(drop=True)
    g = th_daily.groupby("theme_symbol", sort=False)
    th_daily["th_idx"] = g["pct_chg"].transform(lambda s: (1.0 + s.fillna(0.0) / 100.0).cumprod() * 1000.0)
    th_daily["th_ma5"] = th_daily.groupby("theme_symbol", sort=False)["th_idx"].transform(lambda s: s.rolling(5, min_periods=3).mean())
    th_daily["th_ma10"] = th_daily.groupby("theme_symbol", sort=False)["th_idx"].transform(lambda s: s.rolling(10, min_periods=5).mean())
    th_daily["th_ma20"] = th_daily.groupby("theme_symbol", sort=False)["th_idx"].transform(lambda s: s.rolling(20, min_periods=10).mean())
    th_daily["th_above_ma5"] = (th_daily["th_idx"] >= th_daily["th_ma5"]).astype(int)
    th_daily["th_above_ma10"] = (th_daily["th_idx"] >= th_daily["th_ma10"]).astype(int)
    th_daily["th_above_ma20"] = (th_daily["th_idx"] >= th_daily["th_ma20"]).astype(int)
    th_daily["th_ret3"] = th_daily.groupby("theme_symbol", sort=False)["th_idx"].pct_change(3) * 100.0
    th_daily["th_ret5"] = th_daily.groupby("theme_symbol", sort=False)["th_idx"].pct_change(5) * 100.0
    th_daily["th_ret10"] = th_daily.groupby("theme_symbol", sort=False)["th_idx"].pct_change(10) * 100.0

    # Daily rank by strength (among specific themes <= 250 members)
    th_daily["daily_str_rank"] = th_daily.groupby("trade_date")["strength"].rank(ascending=False, method="min")
    th_daily["is_top15_hot"] = (th_daily["daily_str_rank"] <= 15).astype(int)
    th_daily["th_hot_5d"] = th_daily.groupby("theme_symbol", sort=False)["is_top15_hot"].transform(lambda s: s.rolling(5, min_periods=1).sum())
    th_daily["th_hot_10d"] = th_daily.groupby("theme_symbol", sort=False)["is_top15_hot"].transform(lambda s: s.rolling(10, min_periods=1).sum())

    # Build code -> list of theme_symbols (separate specific <= 180 and all)
    code_to_spec_themes: dict[str, list[str]] = defaultdict(list)
    code_to_all_themes: dict[str, list[str]] = defaultdict(list)
    for ts, code in zip(th_mem["theme_symbol"], th_mem["code"]):
        code_to_all_themes[code].append(ts)
        if 8 <= theme_sizes.get(ts, 0) <= 200:
            code_to_spec_themes[code].append(ts)

    # Index th_daily by (trade_date, theme_symbol) for instant lookup
    th_lookup = th_daily.set_index(["trade_date", "theme_symbol"])
    th_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for td, grp in th_daily.groupby("trade_date"):
        th_by_date[str(td)] = grp.set_index("theme_symbol").to_dict("index")

    return {
        "th_daily": th_daily,
        "th_mem": th_mem,
        "theme_sizes": theme_sizes,
        "code_to_spec_themes": code_to_spec_themes,
        "code_to_all_themes": code_to_all_themes,
        "th_by_date": th_by_date,
        "th_lookup": th_lookup,
    }


def enrich_events_with_themes(ev: pd.DataFrame, th_bundle: dict[str, Any]) -> pd.DataFrame:
    """Attach each event's Primary Active Theme (causally strongest specific theme on T0) + cluster & cross-pool metrics."""
    th_by_date = th_bundle["th_by_date"]
    spec_map = th_bundle["code_to_spec_themes"]
    all_map = th_bundle["code_to_all_themes"]

    lead_syms, lead_names, lead_str, lead_pct, lead_net, lead_zt = [], [], [], [], [], []
    lead_m5, lead_m10, lead_m20, lead_r5, lead_hot5, lead_size = [], [], [], [], [], []
    max_th_pct_list, n_hot_themes_list = [], []

    for _, r in ev.iterrows():
        td = str(r["trade_date"])
        code = str(r["code"]).zfill(6)
        day_dict = th_by_date.get(td, {})
        cand_ts = spec_map.get(code) or all_map.get(code) or []
        valid = [(ts, day_dict[ts]) for ts in cand_ts if ts in day_dict]
        if not valid:
            lead_syms.append("")
            lead_names.append("无匹配题材")
            lead_str.append(np.nan)
            lead_pct.append(np.nan)
            lead_net.append(np.nan)
            lead_zt.append(0)
            lead_m5.append(np.nan)
            lead_m10.append(np.nan)
            lead_m20.append(np.nan)
            lead_r5.append(np.nan)
            lead_hot5.append(0)
            lead_size.append(0)
            max_th_pct_list.append(np.nan)
            n_hot_themes_list.append(0)
            continue

        # Pick strongest active theme on T0 (strictly causal at T0!)
        best_ts, best_info = max(valid, key=lambda x: (x[1]["strength"], x[1]["pct_chg"]))
        lead_syms.append(best_ts)
        lead_names.append(best_info["theme_name"])
        lead_str.append(best_info["strength"])
        lead_pct.append(best_info["pct_chg"])
        lead_net.append(best_info["net_yi"])
        lead_zt.append(best_info["th_zt_cnt"])
        lead_m5.append(best_info["th_above_ma5"])
        lead_m10.append(best_info["th_above_ma10"])
        lead_m20.append(best_info["th_above_ma20"])
        lead_r5.append(best_info["th_ret5"])
        lead_hot5.append(best_info["th_hot_5d"])
        lead_size.append(best_info["member_cnt"])
        max_th_pct_list.append(max(info["pct_chg"] for _, info in valid))
        n_hot_themes_list.append(sum(1 for _, info in valid if info["is_top15_hot"] == 1))

    ev = ev.copy()
    ev["lead_th_sym"] = lead_syms
    ev["lead_th_name"] = lead_names
    ev["lead_th_str"] = lead_str
    ev["lead_th_pct"] = lead_pct
    ev["lead_th_net_yi"] = lead_net
    ev["lead_th_zt"] = lead_zt
    ev["lead_th_above_ma5"] = lead_m5
    ev["lead_th_above_ma10"] = lead_m10
    ev["lead_th_above_ma20"] = lead_m20
    ev["lead_th_ret5"] = lead_r5
    ev["lead_th_hot5"] = lead_hot5
    ev["lead_th_size"] = lead_size
    ev["n_hot_themes"] = n_hot_themes_list

    # Pool-internal curated theme cluster counts (same day & 3-day rolling, causal!)
    ev["day_th_pool_cnt"] = ev.groupby(["trade_date", "lead_th_sym"])["code"].transform("count")
    ev["day_th_same_bucket_cnt"] = ev.groupby(["trade_date", "pool_bucket", "lead_th_sym"])["code"].transform("count")

    # Cross-pool sector/theme linkage (STRICTLY DIFFERENT STOCKS in same industry / same theme!)
    # For each (td_idx, industry) and (td_idx, lead_th_sym), count burst stocks & trend stocks
    ind_burst_by_td = ev[ev["pool_bucket"].isin(["爆发池", "双池共振"])].groupby(["td_idx", "industry"])["code"].apply(set).to_dict()
    ind_trend_by_td = ev[ev["pool_bucket"].isin(["趋势池", "双池共振"])].groupby(["td_idx", "industry"])["code"].apply(set).to_dict()
    th_burst_by_td = ev[ev["pool_bucket"].isin(["爆发池", "双池共振"])].groupby(["td_idx", "lead_th_sym"])["code"].apply(set).to_dict()
    th_trend_by_td = ev[ev["pool_bucket"].isin(["趋势池", "双池共振"])].groupby(["td_idx", "lead_th_sym"])["code"].apply(set).to_dict()

    # Also 3-day rolling pool counts per industry & theme
    ind_all_by_td = ev.groupby(["td_idx", "industry"])["code"].apply(set).to_dict()
    th_all_by_td = ev.groupby(["td_idx", "lead_th_sym"])["code"].apply(set).to_dict()

    ind_3d_cnt, th_3d_cnt = [], []
    other_burst_same_ind_t0, other_burst_same_ind_3d = [], []
    other_trend_same_ind_t0, other_trend_same_ind_3d = [], []
    other_burst_same_th_t0, other_trend_same_th_t0 = [], []
    ind_consec_days = []

    for _, r in ev.iterrows():
        ti = int(r["td_idx"])
        c = str(r["code"]).zfill(6)
        ind = str(r["industry"])
        th = str(r["lead_th_sym"])

        # 3d cluster (T-2 .. T0)
        s_ind_3d = set()
        s_th_3d = set()
        b_ind_3d = set()
        t_ind_3d = set()
        days_hit = 0
        for d in range(ti - 2, ti + 1):
            ss = ind_all_by_td.get((d, ind), set())
            if ss:
                days_hit += 1
            s_ind_3d |= ss
            if th:
                s_th_3d |= th_all_by_td.get((d, th), set())
            b_ind_3d |= ind_burst_by_td.get((d, ind), set())
            t_ind_3d |= ind_trend_by_td.get((d, ind), set())

        ind_3d_cnt.append(len(s_ind_3d))
        th_3d_cnt.append(len(s_th_3d))
        ind_consec_days.append(days_hit)
        other_burst_same_ind_t0.append(len(ind_burst_by_td.get((ti, ind), set()) - {c}))
        other_burst_same_ind_3d.append(len(b_ind_3d - {c}))
        other_trend_same_ind_t0.append(len(ind_trend_by_td.get((ti, ind), set()) - {c}))
        other_trend_same_ind_3d.append(len(t_ind_3d - {c}))
        other_burst_same_th_t0.append(len(th_burst_by_td.get((ti, th), set()) - {c}) if th else 0)
        other_trend_same_th_t0.append(len(th_trend_by_td.get((ti, th), set()) - {c}) if th else 0)

    ev["ind_3d_cnt"] = ind_3d_cnt
    ev["th_3d_cnt"] = th_3d_cnt
    ev["ind_3d_days"] = ind_consec_days
    ev["other_burst_ind_t0"] = other_burst_same_ind_t0
    ev["other_burst_ind_3d"] = other_burst_same_ind_3d
    ev["other_trend_ind_t0"] = other_trend_same_ind_t0
    ev["other_trend_ind_3d"] = other_trend_same_ind_3d
    ev["other_burst_th_t0"] = other_burst_same_th_t0
    ev["other_trend_th_t0"] = other_trend_same_th_t0

    # Industry synthetic trend (compute from ind_avg_pct in daily panel)
    return ev


def analyze_intra_sector_leaders(ev: pd.DataFrame, group_col: str, pool_bucket: str) -> dict[str, Any]:
    """When >=2 stocks from the SAME sector/theme enter on the SAME day, compare Rank #1 vs Rank #Last across 5 rules."""
    sub = ev[(ev["pool_bucket"] == pool_bucket) & (ev["archetype"] != "尾部未满")].copy()
    if group_col == "lead_th_sym":
        sub = sub[sub["lead_th_sym"] != ""]
    # Keep only cluster days with >= 2 stocks in same sector
    cnts = sub.groupby(["trade_date", group_col])["code"].transform("count")
    sub = sub[cnts >= 2].copy()
    if len(sub) == 0:
        return {}

    # Time rank helper (convert HH:MM to minutes; missing -> 9999)
    def hhmm_min(s: Any) -> int:
        txt = str(s or "").strip()
        if ":" in txt:
            p = txt.split(":")
            if p[0].isdigit() and p[1].isdigit():
                return int(p[0]) * 60 + int(p[1])
        return 9999

    sub["entry_min"] = sub["entry_hhmm"].map(hhmm_min)
    sub["dist_ma20"] = (sub["close"] / sub["ma20"] - 1.0) * 100.0

    # 5 ranking criteria (all strictly causal at T0 close; time & entry_pct causal intraday!)
    rules = [
        ("1_先手最早入池", "entry_min", True),
        ("2_容量中军(成交额最大)", "amount_yi", False),
        ("3_涨幅最强(T0最强龙一)", "pct_chg", False),
        ("4_换手最低(筹码最锁仓)", "turnover_rate", True),
        ("5_位置最低(距MA20最近)", "dist_ma20", True),
        ("6_低位首启(前5日涨幅最小)", "pre_ret_5d", True),
    ]

    out = {}
    for split in ("IS", "OOS"):
        sp_df = sub[sub["split"] == split]
        out[split] = {}
        for label, col, asc in rules:
            s = sp_df.dropna(subset=[col, "ret_c0_t5"]).copy()
            if len(s) < 20:
                continue
            # Ensure group still has >=2 after dropna
            gc = s.groupby(["trade_date", group_col])["code"].transform("count")
            s = s[gc >= 2].copy()
            s["rk"] = s.groupby(["trade_date", group_col])[col].rank(ascending=asc, method="first")
            s["rk_max"] = s.groupby(["trade_date", group_col])["rk"].transform("max")
            top1 = s[s["rk"] == 1]
            last1 = s[s["rk"] == s["rk_max"]]
            out[split][label] = {
                "n_groups": int(len(top1)),
                "top1_r5": round(float(top1["ret_c0_t5"].mean()), 2),
                "last1_r5": round(float(last1["ret_c0_t5"].mean()), 2),
                "spread_r5": round(float(top1["ret_c0_t5"].mean() - last1["ret_c0_t5"].mean()), 2),
                "top1_r10": round(float(top1["ret_c0_t10"].dropna().mean()), 2),
                "last1_r10": round(float(last1["ret_c0_t10"].dropna().mean()), 2),
                "top1_mae3": round(float(top1["mae_c0_t3"].dropna().median()), 2),
                "last1_mae3": round(float(last1["mae_c0_t3"].dropna().median()), 2),
                "top1_dead_pct": round(float((top1["archetype"] == "真死破位型").mean() * 100.0), 1),
                "last1_dead_pct": round(float((last1["archetype"] == "真死破位型").mean() * 100.0), 1),
            }
    return out


def analyze_sector_stock_quadrants(
    ev: pd.DataFrame,
    stock_bars: dict[str, pd.DataFrame],
    th_bundle: dict[str, Any],
) -> dict[str, Any]:
    """During observation window (T+1..T+10), test 4 quadrants of (Theme/Industry Trend x Stock Pullback/Rebound)."""
    th_by_date = th_bundle["th_by_date"]
    ecfg = ExitConfig("quad_eval", "split_trail", hard_stop_pct=0.08, use_close_struct_stop=True, tp1_pct=0.09, tp1_fraction=0.50, trail_ma="ma10", trail_dd_pct=0.07, max_hold=15)

    # Also build industry synthetic MA10 causally from panel's ind_avg_pct
    # Quick industry daily series
    con = duckdb.connect(str(DB_PATH), read_only=True)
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
    ind_daily["ind_idx"] = ind_daily.groupby("industry")["ind_pct"].transform(lambda s: (1.0 + s / 100.0).cumprod() * 1000.0)
    ind_daily["ind_ma5"] = ind_daily.groupby("industry")["ind_idx"].transform(lambda s: s.rolling(5, min_periods=3).mean())
    ind_daily["ind_ma10"] = ind_daily.groupby("industry")["ind_idx"].transform(lambda s: s.rolling(10, min_periods=5).mean())
    ind_daily["ind_ma20"] = ind_daily.groupby("industry")["ind_idx"].transform(lambda s: s.rolling(20, min_periods=10).mean())
    ind_daily["ind_above_ma10"] = (ind_daily["ind_idx"] >= ind_daily["ind_ma10"]).astype(int)
    ind_daily["ind_above_ma20"] = (ind_daily["ind_idx"] >= ind_daily["ind_ma20"]).astype(int)
    ind_daily["ind_ma5_gt_ma20"] = (ind_daily["ind_ma5"] >= ind_daily["ind_ma20"]).astype(int)
    ind_lookup = ind_daily.set_index(["trade_date", "industry"])[["ind_pct", "ind_above_ma10", "ind_above_ma20", "ind_ma5_gt_ma20"]].to_dict("index")

    # Test on ALL pullback-stabilization & reclaim buy triggers across both pools!
    records = []
    for _, r in ev[ev["pool_bucket"].isin(["爆发池", "趋势池"])].iterrows():
        code = str(r["code"]).zfill(6)
        if code not in stock_bars:
            continue
        sb = stock_bars[code]
        t0 = int(r["td_idx"])
        if t0 not in sb.index:
            continue
        bar0 = sb.loc[t0]
        t0_vol = float(bar0["vol"])
        t0_low = float(bar0["low"])
        ind = str(r["industry"])
        lead_th = str(r["lead_th_sym"])

        obs = sb[sb["td_idx"] > t0].head(8)
        had_pb = False
        for i in range(len(obs)):
            b = obs.iloc[i]
            o, l, c, v, pct = float(b["open"]), float(b["low"]), float(b["close"]), float(b["vol"]), float(b["pct_chg"])
            ma5 = float(b["ma5"]) if pd.notna(b["ma5"]) else c
            ma10 = float(b["ma10"]) if pd.notna(b["ma10"]) else c
            cpos = float(b["close_pos"]) if pd.notna(b["close_pos"]) else 0.5
            turn = float(b["turnover_rate"]) if pd.notna(b["turnover_rate"]) else 10.0
            td_str = str(b["trade_date"])

            if c < o or pct < 0 or l <= ma5 * 1.005:
                had_pb = True

            # Clean shrunk stabilization / turn-strong buy candidate (EOD)
            if (
                had_pb
                and int(b["locked_up"]) == 0
                and int(b["close_limit_up"]) == 0
                and c >= ma10 * 0.985
                and c >= t0_low * 0.98
                and v <= t0_vol * 0.85
                and turn <= 16.0
                and c > o
                and cpos >= 0.60
                and 0.5 <= pct <= 7.5
            ):
                ind_st = ind_lookup.get((td_str, ind), {})
                th_st = th_by_date.get(td_str, {}).get(lead_th, {}) if lead_th else {}

                ind_strong = int(ind_st.get("ind_above_ma10", 0) == 1 and ind_st.get("ind_ma5_gt_ma20", 0) == 1)
                ind_up_today = int(float(ind_st.get("ind_pct", 0.0)) > 0.3)
                th_strong = int(th_st.get("th_above_ma10", 0) == 1 and th_st.get("th_zt_cnt", 0) >= 2) if th_st else 0
                th_net_pos = int(float(th_st.get("net_yi", 0.0)) > 0) if th_st else 0

                sig = {"buy_td": int(b["td_idx"]), "buy_date": td_str, "buy_px": c, "struct_low": min(l, ma10 * 0.985), "obs_days": i + 1, "trigger_bar": b}
                res = simulate_trade_exit(sig, sb, ecfg)
                if res:
                    res.update(
                        {
                            "pool_bucket": str(r["pool_bucket"]),
                            "split": "IS" if td_str <= IS_END_DATE else "OOS",
                            "ind_strong": ind_strong,
                            "ind_up_today": ind_up_today,
                            "th_strong": th_strong,
                            "th_net_pos": th_net_pos,
                            "stock_strong_vs_ind": int(pct - float(ind_st.get("ind_pct", 0.0)) >= 2.0),
                            "ind_zt_today": int(float(b.get("ind_zt_cnt", 0) or 0)),
                            "eq_ma5_gt_ma20": int(b.get("eq_ma5_gt_ma20", 0) or 0),
                        }
                    )
                    records.append(res)
                break

            if c < ma10 * 0.96 and c < t0_low * 0.96:
                break

    rdf = pd.DataFrame(records)
    out = {}
    for split in ("IS", "OOS"):
        s = rdf[rdf["split"] == split]
        out[split] = {}
        # Quadrant by (ind_strong, ind_up_today)
        for col_name, mapping in [
            ("行业趋势(MA10+多头)", {1: "行业多头强势", 0: "行业弱势/退潮"}),
            ("精选主驱动题材(MA10+>=2板)", {1: "主线题材护盘", 0: "题材无护盘/退潮"}),
            ("题材主力净流入", {1: "题材主力净流入>0", 0: "题材主力净流出<=0"}),
            ("行业当日涨停保护", {1: "行业当日>=2涨停", 0: "行业当日<2涨停"}),
        ]:
            if col_name == "行业趋势(MA10+多头)":
                key = s["ind_strong"]
            elif col_name == "精选主驱动题材(MA10+>=2板)":
                key = s["th_strong"]
            elif col_name == "题材主力净流入":
                key = s["th_net_pos"]
            else:
                key = (s["ind_zt_today"] >= 2).astype(int)
            out[split][col_name] = {}
            for k, lbl in mapping.items():
                out[split][col_name][lbl] = summarize_trades(s[key == k])

        # 4-Quadrant: (行业多头趋势 x 当日板块红/绿分化)
        q4 = {}
        for is_s, s_lbl in [(1, "行业多头"), (0, "行业弱势")]:
            for is_u, u_lbl in [(1, "当日板块共振红"), (0, "当日板块分歧绿")]:
                q4[f"{s_lbl} × {u_lbl}"] = summarize_trades(s[(s["ind_strong"] == is_s) & (s["ind_up_today"] == is_u)])
        out[split]["四象限_行业趋势x当日板块分歧"] = q4
    return out


def analyze_cooccurrence_and_seesaw(ev: pd.DataFrame, th_daily: pd.DataFrame) -> dict[str, Any]:
    """Find top co-occurring sector pairs inside the pool + top negative-correlation seesaw theme pairs."""
    # 1. Pool co-occurrence by industry (same day)
    ind_day_sets = ev.groupby("trade_date")["industry"].apply(lambda s: sorted(set(x for x in s if x and x != "其他")))
    pair_cnt = Counter()
    ind_cnt = Counter()
    n_days = len(ind_day_sets)
    for inds in ind_day_sets:
        for a in inds:
            ind_cnt[a] += 1
        for a, b in combinations(inds, 2):
            pair_cnt[(a, b)] += 1

    co_pairs = []
    for (a, b), cnt in pair_cnt.most_common(40):
        if cnt < 15 or ind_cnt[a] < 25 or ind_cnt[b] < 25:
            continue
        # Lift = P(A and B) / (P(A) * P(B))
        lift = (cnt / n_days) / ((ind_cnt[a] / n_days) * (ind_cnt[b] / n_days))
        jaccard = cnt / (ind_cnt[a] + ind_cnt[b] - cnt)
        co_pairs.append({"pair": f"{a} ↔ {b}", "co_days": cnt, "jaccard": round(jaccard, 3), "lift": round(lift, 2)})
    co_pairs.sort(key=lambda x: (x["lift"], x["co_days"]), reverse=True)

    # 2. Curated theme daily return correlation matrix (full 279d) -> find strongest POSITIVE resonance & NEGATIVE seesaw pairs!
    # Keep active curated themes with >= 200 days of data & non-trivial turnover
    th_stats = th_daily.groupby(["theme_symbol", "theme_name"]).agg(
        days=("pct_chg", "count"),
        avg_amt=("amt_yi", "mean"),
        hot_days=("is_top15_hot", "sum"),
    ).reset_index()
    active_th = th_stats[(th_stats["days"] >= 240) & (th_stats["hot_days"] >= 8) & (th_stats["avg_amt"] >= 30.0)]
    piv = th_daily[th_daily["theme_symbol"].isin(active_th["theme_symbol"])].pivot(index="trade_date", columns="theme_name", values="pct_chg")

    # Compute EXCESS return vs cross-sectional daily mean so we capture true RELATIVE capital seesaw (资金跷跷板)!
    mkt_mean = piv.mean(axis=1)
    excess = piv.sub(mkt_mean, axis=0)
    corr_raw = piv.corr()
    corr_ex = excess.corr()

    names = list(corr_ex.columns)
    pos_pairs = []
    neg_pairs = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            c_ex = corr_ex.iloc[i, j]
            c_raw = corr_raw.iloc[i, j]
            if pd.isna(c_ex):
                continue
            a, b = names[i], names[j]
            if c_ex >= 0.55:
                pos_pairs.append({"pair": f"{a} ↔ {b}", "excess_corr": round(float(c_ex), 3), "raw_corr": round(float(c_raw), 3)})
            elif c_ex <= -0.38:
                # Compute conditional drop: when A excess >= +1.5%, what is B avg raw & excess pct?
                mask_a = excess[a] >= 1.5
                mask_b = excess[b] >= 1.5
                b_when_a = float(piv.loc[mask_a, b].mean()) if mask_a.sum() >= 5 else np.nan
                a_when_b = float(piv.loc[mask_b, a].mean()) if mask_b.sum() >= 5 else np.nan
                neg_pairs.append(
                    {
                        "pair": f"{a} ⇄ {b}",
                        "excess_corr": round(float(c_ex), 3),
                        "raw_corr": round(float(c_raw), 3),
                        "when_A_surges_B_pct": round(b_when_a, 2) if pd.notna(b_when_a) else None,
                        "when_B_surges_A_pct": round(a_when_b, 2) if pd.notna(a_when_b) else None,
                    }
                )
    pos_pairs.sort(key=lambda x: x["excess_corr"], reverse=True)
    neg_pairs.sort(key=lambda x: x["excess_corr"])

    return {
        "pool_industry_cooccurrence": co_pairs[:15],
        "theme_brother_resonance": pos_pairs[:15],
        "theme_capital_seesaw": neg_pairs[:15],
    }


def main() -> None:
    bundle = load_and_prepare_data()
    eq_mkt = compute_eq_market_regime()
    eq_map = eq_mkt[["trade_date", "eq_pct", "eq_above_ma10", "eq_above_ma20", "eq_ma5_gt_ma20", "deep_ret_ma3"]].set_index("trade_date")
    stock_bars = {c: sb.join(eq_map, on="trade_date", how="left") for c, sb in bundle["stock_bars"].items()}

    con = duckdb.connect(str(DB_PATH), read_only=True)
    th_bundle = build_theme_intelligence(con)
    con.close()

    ev = pd.read_csv(OUT_DIR / "enriched_pool_events.csv")
    ev = ev[ev["in_univ_all"] == 1].copy()
    ev = enrich_events_with_themes(ev, th_bundle)
    ev.to_csv(OUT_DIR / "enriched_pool_events_with_themes.csv", index=False)

    full = ev[ev["archetype"] != "尾部未满"].copy()
    is_full = full[full["split"] == "IS"]
    oos_full = full[full["split"] == "OOS"]

    out: dict[str, Any] = {}

    # === 1. TOP & WORST INDUSTRIES / CURATED THEMES (FULL + IS) ===
    ind_tbl = (
        full.groupby("industry")
        .agg(
            n=("code", "count"),
            n_is=("split", lambda s: (s == "IS").sum()),
            n_oos=("split", lambda s: (s == "OOS").sum()),
            r5=("ret_c0_t5", "mean"),
            r10=("ret_c0_t10", "mean"),
            mfe15_pct=("mfe_h", lambda s: (s >= 15).mean() * 100),
            dead_pct=("archetype", lambda s: (s == "真死破位型").mean() * 100),
            mae3=("mae_c0_t3", "median"),
        )
        .reset_index()
    )
    ind_tbl_sig = ind_tbl[ind_tbl["n"] >= 35].sort_values("r5", ascending=False)
    out["top_industries"] = ind_tbl_sig.head(12).round(2).to_dict("records")
    out["worst_industries"] = ind_tbl_sig.tail(12).sort_values("r5").round(2).to_dict("records")

    th_tbl = (
        full[full["lead_th_name"] != "无匹配题材"]
        .groupby("lead_th_name")
        .agg(
            n=("code", "count"),
            n_is=("split", lambda s: (s == "IS").sum()),
            n_oos=("split", lambda s: (s == "OOS").sum()),
            r5=("ret_c0_t5", "mean"),
            r10=("ret_c0_t10", "mean"),
            mfe15_pct=("mfe_h", lambda s: (s >= 15).mean() * 100),
            dead_pct=("archetype", lambda s: (s == "真死破位型").mean() * 100),
            mae3=("mae_c0_t3", "median"),
        )
        .reset_index()
    )
    th_tbl_sig = th_tbl[th_tbl["n"] >= 20].sort_values("r5", ascending=False)
    out["top_themes"] = th_tbl_sig.head(15).round(2).to_dict("records")
    out["worst_themes"] = th_tbl_sig.tail(15).sort_values("r5").round(2).to_dict("records")

    # === 2. CLUSTER SIZE & LIFECYCLE SLICES (IS & OOS) ===
    def slice_stats(df_in: pd.DataFrame, col: str) -> list[dict[str, Any]]:
        rows = []
        for k, g in df_in.groupby(col, observed=False):
            if len(g) < 10:
                continue
            rows.append(
                {
                    "group": str(k),
                    "n": int(len(g)),
                    "r5": round(float(g["ret_c0_t5"].mean()), 2),
                    "r10": round(float(g["ret_c0_t10"].dropna().mean()), 2),
                    "mfe15_pct": round(float((g["mfe_h"] >= 15).mean() * 100), 1),
                    "dead_pct": round(float((g["archetype"] == "真死破位型").mean() * 100), 1),
                    "mae3": round(float(g["mae_c0_t3"].dropna().median()), 2),
                }
            )
        return rows

    for df_ref in (full,):
        df_ref["ind_day_bin"] = pd.cut(df_ref["day_ind_pool_cnt"], bins=[0, 1, 2, 4, 999], labels=["1只(行业孤苗)", "2只(双星联动)", "3~4只(集群共振)", "5只+(高潮扎堆)"])
        df_ref["ind_3d_days_bin"] = df_ref["ind_3d_days"].map({1: "近3日首日出现", 2: "近3日连续2日", 3: "近3日连续3日(主线持续)"})
        df_ref["th_hot5_bin"] = pd.cut(df_ref["lead_th_hot5"], bins=[-1, 0, 1, 3, 10], labels=["0天(冷门题材)", "1天(首日点火)", "2~3天(主线发酵)", "4~5天(连续高潮)"])
        df_ref["th_ma10_bin"] = df_ref["lead_th_above_ma10"].map({1: "主题材站上MA10", 0: "主题材跌破MA10"})
        df_ref["th_zt_bin"] = pd.cut(df_ref["lead_th_zt"], bins=[-1, 0, 2, 5, 999], labels=["题材0涨停", "题材1~2涨停", "题材3~5涨停", "题材6+涨停(高潮)"])
        df_ref["th_net_bin"] = np.where(df_ref["lead_th_net_yi"] > 1.0, "题材主力净流入>1亿", np.where(df_ref["lead_th_net_yi"] < -1.0, "题材主力净流出<-1亿", "题材资金平衡"))

    out["cluster_and_lifecycle"] = {}
    for pb in ["爆发池", "趋势池"]:
        out["cluster_and_lifecycle"][pb] = {}
        for sp_lbl, sp_val in [("IS", "IS"), ("OOS", "OOS")]:
            sub = full[(full["pool_bucket"] == pb) & (full["split"] == sp_val)]
            out["cluster_and_lifecycle"][pb][sp_lbl] = {
                dim: slice_stats(sub, dim)
                for dim in ["ind_day_bin", "ind_3d_days_bin", "th_hot5_bin", "th_ma10_bin", "th_zt_bin", "th_net_bin"]
            }

    # === 3. INTRA-SECTOR LEADER vs FOLLOWER RANKING ===
    out["leader_vs_follower"] = {
        "趋势池_同行业": analyze_intra_sector_leaders(full, "industry", "趋势池"),
        "趋势池_同精选主题材": analyze_intra_sector_leaders(full, "lead_th_sym", "趋势池"),
        "爆发池_同行业": analyze_intra_sector_leaders(full, "industry", "爆发池"),
    }

    # === 4. CROSS-POOL SECTOR LINKAGE (DIFFERENT STOCKS!) ===
    out["cross_pool_linkage"] = {}
    for sp in ("IS", "OOS"):
        # Case A: 趋势池 stock when SAME industry also has >=1 OTHER 爆发池 stock today / in 3d
        tr = full[(full["pool_bucket"] == "趋势池") & (full["split"] == sp)].copy()
        tr["has_burst_t0"] = np.where(tr["other_burst_ind_t0"] >= 1, "同行业当日有爆发股点火", "同行业当日无爆发股")
        tr["has_burst_3d"] = np.where(tr["other_burst_ind_3d"] >= 1, "同行业近3日有爆发股点火", "同行业近3日无爆发股")
        tr["has_burst_th_t0"] = np.where(tr["other_burst_th_t0"] >= 1, "同题材当日有爆发股点火", "同题材当日无爆发股")

        # Case B: 爆发池 stock when SAME industry also has >=2 OTHER 趋势池 stocks today / in 3d
        bu = full[(full["pool_bucket"] == "爆发池") & (full["split"] == sp)].copy()
        bu["has_trend_t0"] = np.where(bu["other_trend_ind_t0"] >= 2, "同行业当日有>=2只趋势主线", np.where(bu["other_trend_ind_t0"] == 1, "同行业当日有1只趋势股", "同行业无趋势股配合"))
        bu["has_trend_3d"] = np.where(bu["other_trend_ind_3d"] >= 3, "同行业近3日有>=3只趋势主线", "同行业近3日趋势股<3只")
        bu["has_trend_th_t0"] = np.where(bu["other_trend_th_t0"] >= 2, "同题材当日有>=2只趋势主线", "同题材趋势股<2只")

        out["cross_pool_linkage"][sp] = {
            "趋势池_受同行业爆发点火影响(T0)": slice_stats(tr, "has_burst_t0"),
            "趋势池_受同行业爆发点火影响(3日)": slice_stats(tr, "has_burst_3d"),
            "趋势池_受同题材爆发点火影响(T0)": slice_stats(tr, "has_burst_th_t0"),
            "爆发池_受同行业趋势主线带动(T0)": slice_stats(bu, "has_trend_t0"),
            "爆发池_受同行业趋势主线带动(3日)": slice_stats(bu, "has_trend_3d"),
            "爆发池_受同题材趋势主线带动(T0)": slice_stats(bu, "has_trend_th_t0"),
        }

    # === 5. SECTOR TREND x STOCK PULLBACK 4-QUADRANT LINKAGE ===
    out["sector_stock_quadrants"] = analyze_sector_stock_quadrants(ev, stock_bars, th_bundle)

    # === 6. CO-OCCURRENCE & CAPITAL SEESAW PAIRS ===
    out["cooccurrence_and_seesaw"] = analyze_cooccurrence_and_seesaw(ev, th_bundle["th_daily"])

    (OUT_DIR / "step5_sector_linkage.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # Print executive summary tables
    print("=== 1. TOP 10 & WORST 10 INDUSTRIES (N>=35) ===")
    print("-- TOP --")
    for r in out["top_industries"][:10]:
        print(f"  {r['industry']:10s} n={r['n']:3d} (IS:{r['n_is']:3d}/OOS:{r['n_oos']:2d}) | r5={r['r5']:+5.2f}% r10={r['r10']:+5.2f}% | MFE>=15%={r['mfe15_pct']:4.1f}% dead={r['dead_pct']:4.1f}% mae3={r['mae3']:+5.2f}%")
    print("-- WORST --")
    for r in out["worst_industries"][:10]:
        print(f"  {r['industry']:10s} n={r['n']:3d} (IS:{r['n_is']:3d}/OOS:{r['n_oos']:2d}) | r5={r['r5']:+5.2f}% r10={r['r10']:+5.2f}% | MFE>=15%={r['mfe15_pct']:4.1f}% dead={r['dead_pct']:4.1f}% mae3={r['mae3']:+5.2f}%")

    print("\n=== 1B. TOP 10 & WORST 10 CURATED THEMES (N>=20) ===")
    print("-- TOP --")
    for r in out["top_themes"][:10]:
        print(f"  {r['lead_th_name']:14s} n={r['n']:3d} | r5={r['r5']:+5.2f}% r10={r['r10']:+5.2f}% | MFE>=15%={r['mfe15_pct']:4.1f}% dead={r['dead_pct']:4.1f}%")
    print("-- WORST --")
    for r in out["worst_themes"][:10]:
        print(f"  {r['lead_th_name']:14s} n={r['n']:3d} | r5={r['r5']:+5.2f}% r10={r['r10']:+5.2f}% | MFE>=15%={r['mfe15_pct']:4.1f}% dead={r['dead_pct']:4.1f}%")

    print("\n=== 2. CLUSTER & LIFECYCLE (TREND POOL IS vs OOS) ===")
    for dim in ["ind_day_bin", "ind_3d_days_bin", "th_hot5_bin", "th_ma10_bin", "th_zt_bin", "th_net_bin"]:
        print(f"  [{dim}]")
        for sp in ("IS", "OOS"):
            rows = out["cluster_and_lifecycle"]["趋势池"][sp][dim]
            s_str = " | ".join(f"{r['group']}:{r['n']}({r['r5']:+.2f}%,d{r['dead_pct']:.0f}%)" for r in rows)
            print(f"    {sp}: {s_str}")

    print("\n=== 3. INTRA-SECTOR LEADER vs FOLLOWER (TREND POOL 同行业) ===")
    for sp in ("IS", "OOS"):
        print(f"  [{sp}]")
        for lbl, v in out["leader_vs_follower"]["趋势池_同行业"].get(sp, {}).items():
            print(f"    {lbl:22s} (n={v['n_groups']:3d}) | Top1 r5={v['top1_r5']:+5.2f}% vs Last1 r5={v['last1_r5']:+5.2f}% (Spread={v['spread_r5']:+5.2f}%) | Top1_dead={v['top1_dead_pct']:4.1f}% vs Last1_dead={v['last1_dead_pct']:4.1f}%")

    print("\n=== 4. CROSS-POOL LINKAGE (IS vs OOS) ===")
    for k in out["cross_pool_linkage"]["IS"]:
        print(f"  [{k}]")
        for sp in ("IS", "OOS"):
            rows = out["cross_pool_linkage"][sp][k]
            print(f"    {sp}: " + " | ".join(f"{r['group']}:{r['n']}(r5={r['r5']:+.2f}%,r10={r['r10']:+.2f}%,mae3={r['mae3']:+.2f}%)" for r in rows))

    print("\n=== 5. SECTOR TREND x STOCK PULLBACK LINKAGE (IS vs OOS) ===")
    for sp in ("IS", "OOS"):
        print(f"  [{sp}]")
        for dim, mp in out["sector_stock_quadrants"][sp].items():
            print(f"    <{dim}>")
            for lbl, m in mp.items():
                if m.get("n", 0) >= 5:
                    print(f"      {lbl:24s}: n={m['n']:3d}, win={m['win_pct']:4.1f}%, avg={m['avg_ret']:+5.2f}%, pf={m['pf']:4.2f}, mae3={m['mae3_med']:+5.2f}%, esc3={m['esc3_pct']:4.1f}%")

    print("\n=== 6. TOP CO-OCCURRING & CAPITAL SEESAW PAIRS ===")
    print("  [同日高频共现行业对 (Lift Top 8)]")
    for r in out["cooccurrence_and_seesaw"]["pool_industry_cooccurrence"][:8]:
        print("   ", r)
    print("  [最强共振兄弟题材 (Excess Corr Top 8)]")
    for r in out["cooccurrence_and_seesaw"]["theme_brother_resonance"][:8]:
        print("   ", r)
    print("  [最强资金跷跷板抽血题材对 (Negative Excess Corr Top 10)]")
    for r in out["cooccurrence_and_seesaw"]["theme_capital_seesaw"][:10]:
        print("   ", r)


if __name__ == "__main__":
    main()
