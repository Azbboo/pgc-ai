"""Step 1: Full Rearview Path Anatomy, Pain-Mirror Baseline Inversion & Pool Meta-Feature Audit.

Strictly analyzes feature patterns on In-Sample (IS: <= 2026-08-31) to prevent OOS leakage,
while reporting global/IS/OOS descriptive counts transparently.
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

from data_prep import OUT_DIR, load_and_prepare_data

COST_ONE_WAY = 0.0015  # 0.15% each way = 0.30% round trip


def compute_path_metrics(events: pd.DataFrame, stock_bars: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """For each pool event, compute forward price path metrics (MFE, MAE, washout depth, archetype)."""
    records = []
    for _, ev in events.iterrows():
        code = str(ev["code"])
        t0 = int(ev["td_idx"])
        ep = float(ev["entry_price_qfq"]) if pd.notna(ev["entry_price_qfq"]) else np.nan
        c0 = float(ev["close"]) if pd.notna(ev["close"]) else np.nan
        if pd.isna(ep) or ep <= 0 or pd.isna(c0) or c0 <= 0 or code not in stock_bars:
            records.append({"fwd_bars": 0})
            continue

        sb = stock_bars[code]
        fwd = sb[sb["td_idx"] > t0].head(20)
        n_fwd = len(fwd)
        if n_fwd == 0:
            records.append({"fwd_bars": 0})
            continue

        highs = fwd["high"].to_numpy(dtype=float)
        lows = fwd["low"].to_numpy(dtype=float)
        closes = fwd["close"].to_numpy(dtype=float)
        vols = fwd["vol"].to_numpy(dtype=float)
        ma5s = fwd["ma5"].to_numpy(dtype=float)
        ma10s = fwd["ma10"].to_numpy(dtype=float)

        rec: dict[str, Any] = {"fwd_bars": n_fwd}
        # Point returns from T0 entry_price and T0 close
        for k in (1, 2, 3, 5, 10, 15, 20):
            if n_fwd >= k:
                rec[f"ret_ep_t{k}"] = (closes[k - 1] / ep - 1.0) * 100.0
                rec[f"ret_c0_t{k}"] = (closes[k - 1] / c0 - 1.0) * 100.0
                rec[f"mfe_ep_t{k}"] = (np.max(highs[:k]) / ep - 1.0) * 100.0
                rec[f"mae_ep_t{k}"] = (np.min(lows[:k]) / ep - 1.0) * 100.0
                rec[f"mfe_c0_t{k}"] = (np.max(highs[:k]) / c0 - 1.0) * 100.0
                rec[f"mae_c0_t{k}"] = (np.min(lows[:k]) / c0 - 1.0) * 100.0
            else:
                for pfx in ("ret_ep_t", "ret_c0_t", "mfe_ep_t", "mae_ep_t", "mfe_c0_t", "mae_c0_t"):
                    rec[f"{pfx}{k}"] = np.nan

        # Horizon by pool bucket: 10d for 爆发池, 20d for 趋势池, 15d for 双池共振
        pb = ev["pool_bucket"]
        h = 10 if pb == "爆发池" else (20 if pb == "趋势池" else 15)
        rec["horizon_h"] = h
        if n_fwd >= h:
            hh = highs[:h]
            ll = lows[:h]
            cc = closes[:h]
            peak_idx = int(np.argmax(hh))
            trough_idx = int(np.argmin(ll))
            mfe_h = (hh[peak_idx] / ep - 1.0) * 100.0
            mae_h = (ll[trough_idx] / ep - 1.0) * 100.0
            # Drawdown strictly BEFORE reaching peak (including peak day low if peak_idx == 0)
            pre_lows = ll[: peak_idx + 1]
            trough_before_peak_idx = int(np.argmin(pre_lows))
            mae_before_peak = (pre_lows[trough_before_peak_idx] / ep - 1.0) * 100.0
            end_ret_h = (cc[-1] / ep - 1.0) * 100.0

            rec["mfe_h"] = mfe_h
            rec["mae_h"] = mae_h
            rec["peak_day"] = peak_idx + 1
            rec["trough_day"] = trough_idx + 1
            rec["trough_before_peak_day"] = trough_before_peak_idx + 1
            rec["mae_before_peak"] = mae_before_peak
            rec["end_ret_h"] = end_ret_h

            # Trough diagnostics (on trough_before_peak_idx for winners, or trough_idx for all)
            ti_diag = trough_before_peak_idx if mfe_h >= 12.0 else trough_idx
            vol_t0 = float(ev["vol"]) if pd.notna(ev["vol"]) and float(ev["vol"]) > 0 else np.nan
            rec["trough_vol_ratio_t0"] = float(vols[ti_diag] / vol_t0) if pd.notna(vol_t0) else np.nan
            rec["trough_close_above_ma10"] = int(closes[ti_diag] >= ma10s[ti_diag] * 0.985) if pd.notna(ma10s[ti_diag]) else np.nan
            rec["trough_close_above_ma5"] = int(closes[ti_diag] >= ma5s[ti_diag] * 0.985) if pd.notna(ma5s[ti_diag]) else np.nan
            t0_low = float(ev["low"]) if pd.notna(ev["low"]) else np.nan
            t0_mid = (float(ev["open"]) + float(ev["close"])) / 2.0 if pd.notna(ev["open"]) else np.nan
            rec["trough_close_above_t0low"] = int(closes[ti_diag] >= t0_low * 0.99) if pd.notna(t0_low) else np.nan
            rec["trough_close_above_t0mid"] = int(closes[ti_diag] >= t0_mid * 0.99) if pd.notna(t0_mid) else np.nan

            # Also check minimum vol shrink within T+1..T+3
            v3 = vols[: min(3, n_fwd)]
            rec["min_vol_ratio_t1_3"] = float(np.min(v3) / vol_t0) if (pd.notna(vol_t0) and len(v3) > 0) else np.nan

            # Archetype classification (4 mutually exclusive buckets)
            if mfe_h >= 12.0 and mae_before_peak > -3.0:
                arch = "直接起飞型"
            elif mfe_h >= 12.0 and mae_before_peak <= -3.0:
                arch = "先洗后飞型"
            elif mfe_h < 10.0 and mae_h <= -10.0:
                arch = "真死破位型"
            else:
                arch = "鸡肋震荡型"
            rec["archetype"] = arch
        else:
            rec["archetype"] = "尾部未满"
        records.append(rec)

    met_df = pd.DataFrame(records, index=events.index)
    return pd.concat([events, met_df], axis=1)


def simulate_pain_mirror(
    df: pd.DataFrame,
    stock_bars: dict[str, pd.DataFrame],
    mode: str,
    stop_pct: float = 0.06,
    tp_pct: float = 0.18,
    max_hold: int = 10,
) -> dict[str, Any]:
    """Simulate two historical pain-mirror baselines with strict A-share T+1 & regret tracking.

    mode == 'chase_t0': Buy immediately at T0 entry_price (if not locked limit-up).
    mode == 'first_red': Buy at close of first red/pullback bar in T+1..T+3 (if not locked).
    """
    trades = []
    for _, ev in df.iterrows():
        code = str(ev["code"])
        if code not in stock_bars:
            continue
        sb = stock_bars[code]
        t0 = int(ev["td_idx"])

        if mode == "chase_t0":
            if int(ev.get("locked_up", 0)) == 1:
                continue
            buy_td = t0
            buy_px = float(ev["entry_price_qfq"])
        elif mode == "first_red":
            obs = sb[(sb["td_idx"] > t0) & (sb["td_idx"] <= t0 + 3)]
            hit = None
            for _, row in obs.iterrows():
                if int(row["locked_up"]) == 1 or int(row["locked_down"]) == 1:
                    continue
                if float(row["close"]) < float(row["open"]) or float(row["pct_chg"]) < 0:
                    hit = row
                    break
            if hit is None:
                continue
            buy_td = int(hit["td_idx"])
            buy_px = float(hit["close"])
        else:
            raise ValueError(mode)

        if pd.isna(buy_px) or buy_px <= 0:
            continue

        # Walk forward from buy_td + 1 (T+1 earliest exit)
        fwd = sb[sb["td_idx"] > buy_td].head(max_hold + 12)
        if len(fwd) < 3:
            continue

        stop_px = buy_px * (1.0 - stop_pct)
        tp_px = buy_px * (1.0 + tp_pct)

        # Post-entry 3-day MAE & cost escape (>= +2% close or high within 3 days)
        f3 = fwd.head(3)
        mae_3d = (float(f3["low"].min()) / buy_px - 1.0) * 100.0
        mfe_3d = (float(f3["high"].max()) / buy_px - 1.0) * 100.0
        escape_3d = int(float(f3["close"].max()) >= buy_px * 1.02)

        exit_px = None
        exit_reason = "TIME"
        exit_idx_pos = min(max_hold, len(fwd)) - 1
        for i in range(min(max_hold, len(fwd))):
            bar = fwd.iloc[i]
            o, h, l, c = float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"])
            if int(bar["locked_down"]) == 1:
                continue  # Cannot sell locked limit-down
            if o <= stop_px:
                exit_px = o
                exit_reason = "STOP"
                exit_idx_pos = i
                break
            if l <= stop_px:
                exit_px = stop_px
                exit_reason = "STOP"
                exit_idx_pos = i
                break
            if h >= tp_px:
                exit_px = max(o, tp_px)
                exit_reason = "TP"
                exit_idx_pos = i
                break
            if i == min(max_hold, len(fwd)) - 1:
                exit_px = c
                exit_reason = "TIME"
                exit_idx_pos = i

        if exit_px is None:
            # Was locked down through max_hold, exit on first unlocked bar
            for i in range(min(max_hold, len(fwd)), len(fwd)):
                bar = fwd.iloc[i]
                if int(bar["locked_down"]) == 0:
                    exit_px = float(bar["open"])
                    exit_reason = "STOP"
                    exit_idx_pos = i
                    break
            if exit_px is None:
                continue

        net_ret = ((exit_px * (1.0 - COST_ONE_WAY)) / (buy_px * (1.0 + COST_ONE_WAY)) - 1.0) * 100.0

        # Regret check: if stopped out, how much did it rally in next 10 trading days?
        regret_10 = np.nan
        regret_15 = np.nan
        regret_max = np.nan
        if exit_reason == "STOP":
            after = fwd.iloc[exit_idx_pos + 1 : exit_idx_pos + 11]
            if len(after) >= 5:
                mx_after = (float(after["high"].max()) / exit_px - 1.0) * 100.0
                regret_max = mx_after
                regret_10 = int(mx_after >= 10.0)
                regret_15 = int(mx_after >= 15.0)

        trades.append(
            {
                "net_ret": net_ret,
                "exit_reason": exit_reason,
                "mae_3d": mae_3d,
                "mfe_3d": mfe_3d,
                "escape_3d": escape_3d,
                "hold_days": exit_idx_pos + 1,
                "regret_10": regret_10,
                "regret_15": regret_15,
                "regret_max": regret_max,
            }
        )

    tdf = pd.DataFrame(trades)
    if len(tdf) == 0:
        return {"n": 0}
    wins = tdf[tdf["net_ret"] > 0]
    losses = tdf[tdf["net_ret"] <= 0]
    stops = tdf[tdf["exit_reason"] == "STOP"]
    pf = float(wins["net_ret"].sum() / abs(losses["net_ret"].sum())) if len(losses) > 0 and losses["net_ret"].sum() != 0 else np.nan
    return {
        "n": int(len(tdf)),
        "win_rate_pct": round(float((tdf["net_ret"] > 0).mean() * 100.0), 2),
        "avg_ret_pct": round(float(tdf["net_ret"].mean()), 2),
        "med_ret_pct": round(float(tdf["net_ret"].median()), 2),
        "pf": round(pf, 2) if pd.notna(pf) else None,
        "stop_rate_pct": round(float((tdf["exit_reason"] == "STOP").mean() * 100.0), 2),
        "mae_3d_med_pct": round(float(tdf["mae_3d"].median()), 2),
        "mae_3d_p75_pct": round(float(tdf["mae_3d"].quantile(0.25)), 2),  # 25th percentile = deeper adverse excursion
        "escape_3d_pct": round(float(tdf["escape_3d"].mean() * 100.0), 2),
        "regret_10_pct": round(float(stops["regret_10"].dropna().mean() * 100.0), 2) if len(stops["regret_10"].dropna()) else None,
        "regret_15_pct": round(float(stops["regret_15"].dropna().mean() * 100.0), 2) if len(stops["regret_15"].dropna()) else None,
        "regret_med_rally_pct": round(float(stops["regret_max"].dropna().median()), 2) if len(stops["regret_max"].dropna()) else None,
    }


def summarize_bucket(df: pd.DataFrame, label: str) -> dict[str, Any]:
    full = df[df["archetype"] != "尾部未满"].copy()
    if len(full) == 0:
        return {"label": label, "n_total": len(df), "n_full": 0}
    arch_counts = full["archetype"].value_counts().to_dict()
    arch_pcts = {k: round(v / len(full) * 100.0, 1) for k, v in arch_counts.items()}

    wash = full[full["archetype"] == "先洗后飞型"]
    dead = full[full["archetype"] == "真死破位型"]
    fly = full[full["archetype"] == "直接起飞型"]

    # Washout depth & trough day distributions for 先洗后飞型
    wash_depth_bins = {}
    wash_day_bins = {}
    if len(wash) > 0:
        d = wash["mae_before_peak"]
        wash_depth_bins = {
            "-3% ~ -5%": round(float(((d <= -3) & (d > -5)).mean() * 100.0), 1),
            "-5% ~ -8%": round(float(((d <= -5) & (d > -8)).mean() * 100.0), 1),
            "-8% ~ -12%": round(float(((d <= -8) & (d > -12)).mean() * 100.0), 1),
            "< -12%": round(float((d <= -12).mean() * 100.0), 1),
        }
        td = wash["trough_before_peak_day"]
        wash_day_bins = {
            "T+1": round(float((td == 1).mean() * 100.0), 1),
            "T+2": round(float((td == 2).mean() * 100.0), 1),
            "T+3": round(float((td == 3).mean() * 100.0), 1),
            "T+4~5": round(float(((td >= 4) & (td <= 5)).mean() * 100.0), 1),
            "T+6+": round(float((td >= 6).mean() * 100.0), 1),
        }

    def _med(sub: pd.DataFrame, col: str) -> float | None:
        s = sub[col].dropna()
        return round(float(s.median()), 2) if len(s) else None

    def _mean(sub: pd.DataFrame, col: str) -> float | None:
        s = sub[col].dropna()
        return round(float(s.mean()), 2) if len(s) else None

    # Compare 先洗后飞 vs 真死破位 on key structural & meta features
    compare = {}
    for col in [
        "entry_vs_preclose_pct",
        "entry_vs_close_pct",
        "pct_chg",
        "upper_shadow_pct",
        "pre_ret_5d",
        "pre_ret_10d",
        "vol_mult_5d",
        "turnover_rate",
        "trough_vol_ratio_t0",
        "min_vol_ratio_t1_3",
        "trough_close_above_ma5",
        "trough_close_above_ma10",
        "trough_close_above_t0low",
        "trough_close_above_t0mid",
        "ind_zt_cnt",
        "day_ind_pool_cnt",
        "day_pool_total",
        "mkt_temp",
    ]:
        if col in full.columns:
            fn = _mean if "above" in col else _med
            compare[col] = {
                "直接起飞": fn(fly, col),
                "先洗后飞": fn(wash, col),
                "真死破位": fn(dead, col),
            }

    return {
        "label": label,
        "n_total": int(len(df)),
        "n_full": int(len(full)),
        "mfe_h_med": _med(full, "mfe_h"),
        "mfe_h_mean": _mean(full, "mfe_h"),
        "mae_h_med": _med(full, "mae_h"),
        "pct_mfe_ge10": round(float((full["mfe_h"] >= 10.0).mean() * 100.0), 1),
        "pct_mfe_ge15": round(float((full["mfe_h"] >= 15.0).mean() * 100.0), 1),
        "pct_mfe_ge20": round(float((full["mfe_h"] >= 20.0).mean() * 100.0), 1),
        "ret_ep_t1_mean": _mean(full, "ret_ep_t1"),
        "ret_ep_t3_mean": _mean(full, "ret_ep_t3"),
        "ret_ep_t5_mean": _mean(full, "ret_ep_t5"),
        "ret_ep_t10_mean": _mean(full, "ret_ep_t10"),
        "ret_ep_t5_win": round(float((full["ret_ep_t5"].dropna() > 0).mean() * 100.0), 1),
        "ret_ep_t10_win": round(float((full["ret_ep_t10"].dropna() > 0).mean() * 100.0), 1),
        "archetype_counts": arch_counts,
        "archetype_pcts": arch_pcts,
        "wash_mae_before_peak_med": _med(wash, "mae_before_peak"),
        "wash_trough_day_med": _med(wash, "trough_before_peak_day"),
        "wash_peak_day_med": _med(wash, "peak_day"),
        "wash_mfe_med": _med(wash, "mfe_h"),
        "wash_depth_bins": wash_depth_bins,
        "wash_day_bins": wash_day_bins,
        "archetype_feature_compare": compare,
    }


def meta_slice_table(df: pd.DataFrame, col: str) -> list[dict[str, Any]]:
    sub = df[df["archetype"] != "尾部未满"].copy()
    rows = []
    for val, grp in sub.groupby(col, dropna=False, observed=False):
        if len(grp) < 8:
            continue
        rows.append(
            {
                "group": str(val),
                "n": int(len(grp)),
                "mfe_ge15_pct": round(float((grp["mfe_h"] >= 15.0).mean() * 100.0), 1),
                "fly_plus_wash_pct": round(float(grp["archetype"].isin(["直接起飞型", "先洗后飞型"]).mean() * 100.0), 1),
                "dead_pct": round(float((grp["archetype"] == "真死破位型").mean() * 100.0), 1),
                "ret_ep_t5_mean": round(float(grp["ret_ep_t5"].dropna().mean()), 2),
                "ret_ep_t10_mean": round(float(grp["ret_ep_t10"].dropna().mean()), 2),
                "mae_t3_med": round(float(grp["mae_ep_t3"].dropna().median()), 2),
            }
        )
    return rows


def main() -> None:
    bundle = load_and_prepare_data()
    ev = compute_path_metrics(bundle["events"], bundle["stock_bars"])
    stock_bars = bundle["stock_bars"]

    # Add slice helper columns
    ev["t0_candle_type"] = np.select(
        [
            ev["close_limit_up"] == 1,
            ev["is_break_zt"] == 1,
            (ev["upper_shadow_pct"] >= 3.0) & (ev["entry_vs_close_pct"] < -1.0),
            ev["body_pct"] < -1.0,
            ev["pct_chg"] >= 3.0,
        ],
        ["T0封死涨停", "T0炸板", "T0冲高长上影回落", "T0收阴", "T0强阳(未板)"],
        default="T0温和震荡阳",
    )
    ev["pre5_bin"] = pd.cut(ev["pre_ret_5d"], bins=[-999, 0, 8, 18, 999], labels=["<0%(低位回调)", "0~8%(温和首启)", "8~18%(已有涨幅)", ">18%(高位加速)"])
    ev["repeat_bin"] = np.where(ev["repeat_10d"] == 0, "10日首次入池", np.where(ev["repeat_10d"] == 1, "10日二次入池", "10日三次+入池"))
    ev["crowd_bin"] = pd.cut(ev["day_pool_total"], bins=[0, 12, 22, 32, 999], labels=["<=12只(冷清)", "13~22只(适中)", "23~32只(活跃)", ">32只(过热扎堆)"])
    ev["ind_crowd_bin"] = np.where(ev["day_ind_pool_cnt"] >= 3, "同行业>=3只扎堆", np.where(ev["day_ind_pool_cnt"] == 2, "同行业2只", "同行业孤苗1只"))
    ev["ind_zt_bin"] = np.where(ev["ind_zt_cnt"] >= 3, "板块>=3涨停(强主线)", np.where(ev["ind_zt_cnt"] >= 1, "板块1~2涨停", "板块0涨停(孤立)"))
    ev["mkt_temp_bin"] = pd.cut(ev["mkt_temp"], bins=[-1, 42, 58, 72, 101], labels=["<42(冰点/退潮)", "42~58(分歧震荡)", "58~72(良性偏强)", ">72(高潮过热)"])

    # Save enriched events table for Step 2 reuse
    ev.to_csv(OUT_DIR / "enriched_pool_events.csv", index=False)

    out: dict[str, Any] = {
        "overview": {
            "raw_merged_events": int(len(ev)),
            "univ_all_cnt": int(ev["in_univ_all"].sum()),
            "univ_sub100_cnt": int(ev["in_univ_sub100"].sum()),
            "pool_buckets_all": ev[ev["in_univ_all"] == 1]["pool_bucket"].value_counts().to_dict(),
            "split_counts_all": ev[ev["in_univ_all"] == 1]["split"].value_counts().to_dict(),
            "boards_all": ev[ev["in_univ_all"] == 1]["board"].value_counts().to_dict(),
            "entry_vs_preclose_med": round(float(ev[ev["in_univ_all"] == 1]["entry_vs_preclose_pct"].median()), 2),
            "entry_vs_close_med": round(float(ev[ev["in_univ_all"] == 1]["entry_vs_close_pct"].median()), 2),
            "pct_entry_higher_than_close": round(float((ev[ev["in_univ_all"] == 1]["entry_vs_close_pct"] < 0).mean() * 100.0), 1),
        },
        "anatomy_all": {},
        "anatomy_sub100": {},
        "pain_mirrors": {},
        "meta_slices_is": {},
    }

    for univ_key, col_u in [("anatomy_all", "in_univ_all"), ("anatomy_sub100", "in_univ_sub100")]:
        u_df = ev[ev[col_u] == 1]
        for pb in ["爆发池", "趋势池", "双池共振"]:
            sub = u_df[u_df["pool_bucket"] == pb]
            out[univ_key][f"{pb}_ALL"] = summarize_bucket(sub, f"{pb} 全样本")
            out[univ_key][f"{pb}_IS"] = summarize_bucket(sub[sub["split"] == "IS"], f"{pb} 样本内(IS)")
            out[univ_key][f"{pb}_OOS"] = summarize_bucket(sub[sub["split"] == "OOS"], f"{pb} 样本外(OOS)")

    # Pain-mirror baselines on Universe A & B (IS vs OOS)
    u_all = ev[ev["in_univ_all"] == 1]
    for pb, mh in [("爆发池", 7), ("趋势池", 15), ("双池共振", 10)]:
        for split in ("IS", "OOS"):
            sub = u_all[(u_all["pool_bucket"] == pb) & (u_all["split"] == split)]
            out["pain_mirrors"][f"{pb}_{split}_chase_s5"] = simulate_pain_mirror(sub, stock_bars, "chase_t0", stop_pct=0.05, tp_pct=0.18, max_hold=mh)
            out["pain_mirrors"][f"{pb}_{split}_chase_s7"] = simulate_pain_mirror(sub, stock_bars, "chase_t0", stop_pct=0.07, tp_pct=0.18, max_hold=mh)
            out["pain_mirrors"][f"{pb}_{split}_red_s6"] = simulate_pain_mirror(sub, stock_bars, "first_red", stop_pct=0.06, tp_pct=0.18, max_hold=mh)

    # Meta-feature slices strictly on IS (in-sample discovery!)
    u_is = u_all[u_all["split"] == "IS"]
    for pb in ["爆发池", "趋势池"]:
        sub = u_is[u_is["pool_bucket"] == pb]
        out["meta_slices_is"][pb] = {
            "time_slot": meta_slice_table(sub, "time_slot"),
            "t0_candle_type": meta_slice_table(sub, "t0_candle_type"),
            "pre5_bin": meta_slice_table(sub, "pre5_bin"),
            "repeat_bin": meta_slice_table(sub, "repeat_bin"),
            "crowd_bin": meta_slice_table(sub, "crowd_bin"),
            "ind_crowd_bin": meta_slice_table(sub, "ind_crowd_bin"),
            "ind_zt_bin": meta_slice_table(sub, "ind_zt_bin"),
            "mkt_temp_bin": meta_slice_table(sub, "mkt_temp_bin"),
        }

    out_path = OUT_DIR / "step1_anatomy_results.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # Print concise executive console summary
    print("=== STEP 1 OVERVIEW ===")
    print(json.dumps(out["overview"], ensure_ascii=False, indent=2))
    print("\n=== ARCHETYPE & WASHOUT ANATOMY (Universe A, Full) ===")
    for pb in ["爆发池", "趋势池", "双池共振"]:
        a = out["anatomy_all"][f"{pb}_ALL"]
        print(
            f"\n[{pb}] n_full={a['n_full']} | MFE中位={a['mfe_h_med']}% (MFE>=15%占比={a['pct_mfe_ge15']}%, >=20%={a['pct_mfe_ge20']}%) | "
            f"MAE中位={a['mae_h_med']}% | T+5均值={a['ret_ep_t5_mean']}% (胜率{a['ret_ep_t5_win']}%)"
        )
        print(f"  原型分布: {a['archetype_pcts']}")
        print(f"  先洗后飞股: 起飞前洗盘中位={a['wash_mae_before_peak_med']}%, 见底中位=T+{a['wash_trough_day_med']}, 见顶=T+{a['wash_peak_day_med']}, 涨幅中位={a['wash_mfe_med']}%")
        print(f"    洗盘深度分布: {a['wash_depth_bins']}")
        print(f"    见底天数分布: {a['wash_day_bins']}")

    print("\n=== PAIN-MIRROR BASELINES (IS vs OOS) ===")
    for k, v in out["pain_mirrors"].items():
        print(f"  {k:24s}: {v}")


if __name__ == "__main__":
    main()
