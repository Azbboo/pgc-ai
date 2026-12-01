"""Shared data preparation, cleaning, qfq adjustment, and causal feature engineering for pool research.

All daily features at trading day `t` strictly use information available at or before `t` (zero look-ahead).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

SERVICE_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = SERVICE_ROOT / "data" / "research_cache" / "research_market.duckdb"
OUT_DIR = SERVICE_ROOT / "data" / "research_cache"

IS_END_DATE = "2026-08-31"
OOS_START_DATE = "2026-09-01"


def classify_board(code: str) -> str:
    c = str(code).zfill(6)
    if c.startswith("688"):
        return "STAR"
    if c.startswith(("300", "301")):
        return "CHINEXT"
    if c.startswith(("4", "8", "92")):
        return "BSE"
    return "MAIN"


def classify_time_slot(hhmm: str) -> str:
    s = str(hhmm or "").strip()
    if not s or len(s) < 4:
        return "无时间戳"
    if s <= "09:30":
        return "09:25-09:30(开盘)"
    if s <= "09:45":
        return "09:31-09:45(早盘前15m)"
    if s <= "10:15":
        return "09:46-10:15(10点档)"
    if s <= "10:45":
        return "10:16-10:45(10点半档)"
    if s <= "11:30":
        return "10:46-11:30(11点档)"
    if s <= "13:15":
        return "13:00-13:15(午盘开盘)"
    return "13:16-15:00(午后/尾盘)"


def load_and_prepare_data() -> dict[str, Any]:
    """Load cached DuckDB market data, clean pool events, and compute full causal panel."""
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        cal_df = con.execute("SELECT td_idx, trade_date, pretrade_date FROM trade_calendar ORDER BY td_idx").df()
        sb_df = con.execute("SELECT code, symbol, name, industry, market, exchange FROM stock_basic").df()
        idx_df = con.execute("SELECT * FROM index_daily ORDER BY trade_date, code").df()
        emo_df = con.execute("SELECT * FROM market_emotion ORDER BY trade_date").df()
        pool_raw = con.execute("SELECT * FROM pool_entries ORDER BY entry_date, entry_ts, row_id").df()

        # Pull daily bars + adj_factor + valuation + auction + limit_pool
        # First compute full-market industry & breadth aggregates directly in DuckDB (fast!)
        ind_agg_df = con.execute(
            """
            WITH bars AS (
                SELECT d.trade_date, d.code, d.pct_chg, d.amount / 1e8 AS amount_yi,
                       COALESCE(NULLIF(s.industry, ''), '其他') AS industry
                FROM daily_bars d
                LEFT JOIN stock_basic s ON d.code = s.code
            ),
            lps AS (
                SELECT trade_date, code,
                       CASE WHEN limit_type = 'u' AND NOT is_break THEN 1 ELSE 0 END AS is_zt,
                       CASE WHEN limit_type = 'd' AND NOT is_break THEN 1 ELSE 0 END AS is_dt,
                       CASE WHEN limit_type = 'u' AND is_break THEN 1 ELSE 0 END AS is_break_zt
                FROM limit_pool
            )
            SELECT b.trade_date,
                   b.industry,
                   COUNT(*) AS ind_cnt,
                   AVG(b.pct_chg) AS ind_avg_pct,
                   SUM(b.amount_yi) AS ind_amt_yi,
                   SUM(COALESCE(l.is_zt, 0)) AS ind_zt_cnt,
                   SUM(COALESCE(l.is_dt, 0)) AS ind_dt_cnt,
                   SUM(COALESCE(l.is_break_zt, 0)) AS ind_break_cnt
            FROM bars b
            LEFT JOIN lps l ON b.trade_date = l.trade_date AND b.code = l.code
            GROUP BY b.trade_date, b.industry
            """
        ).df()

        # Get list of all unique pool stock codes to build full panel cleanly
        pool_codes = sorted(pool_raw["code"].dropna().unique().tolist())
        con.register("_pool_codes", pd.DataFrame({"code": pool_codes}))

        panel_df = con.execute(
            """
            SELECT
                c.td_idx,
                b.trade_date,
                b.code,
                b.name AS bar_name,
                b.open, b.high, b.low, b.close, b.pct_chg, b.vol, b.amount / 1e8 AS amount_yi,
                COALESCE(a.adj_factor, 1.0) AS adj_factor,
                v.turnover_rate, v.turnover_rate_f, v.volume_ratio,
                v.circ_mv / 1e4 AS circ_mv_yi, v.free_mv / 1e4 AS free_mv_yi,
                auc.m_price AS auc_price,
                auc.auc_pct_chg,
                auc.auc_amt / 1e4 AS auc_amt_wan,
                auc.auc_to_pre_vol_pct,
                auc.auc_to_pre_auc_vol_ratio,
                auc.auc_turnover_rate,
                auc.open_bid_pct,
                CASE WHEN lp.limit_type = 'u' AND NOT lp.is_break THEN 1 ELSE 0 END AS is_zt,
                CASE WHEN lp.limit_type = 'u' AND lp.is_break THEN 1 ELSE 0 END AS is_break_zt,
                CASE WHEN lp.limit_type = 'd' AND NOT lp.is_break THEN 1 ELSE 0 END AS is_dt,
                COALESCE(lp.limit_times, 0) AS limit_times,
                COALESCE(lp.fd_amount, 0.0) / 1e8 AS fd_amount_yi,
                COALESCE(lp.first_time, '') AS zt_first_time,
                COALESCE(lp.open_times, 0) AS zt_open_times,
                COALESCE(NULLIF(s.industry, ''), '其他') AS industry
            FROM daily_bars b
            INNER JOIN _pool_codes pc ON b.code = pc.code
            INNER JOIN trade_calendar c ON b.trade_date = c.trade_date
            LEFT JOIN adj_factors a ON b.trade_date = a.trade_date AND b.code = a.code
            LEFT JOIN daily_valuation v ON b.trade_date = v.trade_date AND b.code = v.code
            LEFT JOIN daily_auction auc ON b.trade_date = auc.trade_date AND b.code = auc.code
            LEFT JOIN limit_pool lp ON b.trade_date = lp.trade_date AND b.code = lp.code
            LEFT JOIN stock_basic s ON b.code = s.code
            ORDER BY b.code, c.td_idx
            """
        ).df()
    finally:
        con.close()

    # 1. Build trade date maps
    td_to_idx = dict(zip(cal_df["trade_date"], cal_df["td_idx"]))
    idx_to_td = dict(zip(cal_df["td_idx"], cal_df["trade_date"]))
    all_tds = cal_df["trade_date"].tolist()

    # 2. Build market regime table (causal at day t)
    sh = idx_df[idx_df["code"] == "000001.SH"].sort_values("trade_date").copy()
    cy = idx_df[idx_df["code"] == "399006.SZ"].sort_values("trade_date").copy()
    sh["sh_ma5"] = sh["close"].rolling(5, min_periods=3).mean()
    sh["sh_ma10"] = sh["close"].rolling(10, min_periods=5).mean()
    sh["sh_ma20"] = sh["close"].rolling(20, min_periods=10).mean()
    sh["sh_above_ma5"] = (sh["close"] >= sh["sh_ma5"]).astype(int)
    sh["sh_above_ma10"] = (sh["close"] >= sh["sh_ma10"]).astype(int)
    sh["sh_above_ma20"] = (sh["close"] >= sh["sh_ma20"]).astype(int)
    sh["sh_ret5"] = sh["close"].pct_change(5) * 100.0
    cy["cy_ma5"] = cy["close"].rolling(5, min_periods=3).mean()
    cy["cy_ma10"] = cy["close"].rolling(10, min_periods=5).mean()
    cy["cy_above_ma10"] = (cy["close"] >= cy["cy_ma10"]).astype(int)
    cy["cy_ret5"] = cy["close"].pct_change(5) * 100.0

    mkt_df = cal_df[["td_idx", "trade_date"]].merge(
        sh[["trade_date", "close", "pct_chg", "sh_ma5", "sh_ma10", "sh_ma20", "sh_above_ma5", "sh_above_ma10", "sh_above_ma20", "sh_ret5"]].rename(
            columns={"close": "sh_close", "pct_chg": "sh_pct"}
        ),
        on="trade_date",
        how="left",
    ).merge(
        cy[["trade_date", "close", "pct_chg", "cy_above_ma10", "cy_ret5"]].rename(
            columns={"close": "cy_close", "pct_chg": "cy_pct"}
        ),
        on="trade_date",
        how="left",
    ).merge(emo_df, on="trade_date", how="left")

    mkt_df["up_ratio"] = mkt_df["up_cnt"] / (mkt_df["up_cnt"] + mkt_df["down_cnt"]).replace(0, np.nan)
    mkt_df["zt_dt_ratio"] = mkt_df["zt_cnt"] / (mkt_df["dt_cnt"].fillna(0) + 1.0)
    # Composite market sentiment score (0-100, strictly causal at day t)
    mkt_df["mkt_temp"] = (
        40.0
        + (mkt_df["up_ratio"].fillna(0.5) - 0.5) * 55.0
        + np.clip((mkt_df["zt_cnt"].fillna(60) - 50) * 0.25, -15, 20)
        - np.clip(mkt_df["dt_cnt"].fillna(5) * 0.8, 0, 25)
        - np.clip((mkt_df["deep_retrace_cnt"].fillna(10) - 12) * 0.6, 0, 15)
        + np.where(mkt_df["sh_above_ma10"] == 1, 6.0, -6.0)
    ).clip(0, 100)
    mkt_df["mkt_temp_ma3"] = mkt_df["mkt_temp"].rolling(3, min_periods=1).mean()
    mkt_df["prev_mkt_temp"] = mkt_df["mkt_temp"].shift(1)
    mkt_df["prev_dt_cnt"] = mkt_df["dt_cnt"].shift(1)
    mkt_df["prev_deep_retrace"] = mkt_df["deep_retrace_cnt"].shift(1)
    mkt_df["prev_up_ratio"] = mkt_df["up_ratio"].shift(1)

    # 3. Forward-adjust OHLC per stock (qfq anchored to each stock's latest adj_factor)
    panel_df = panel_df.sort_values(["code", "td_idx"]).reset_index(drop=True)
    latest_adj = panel_df.groupby("code")["adj_factor"].transform("last").replace(0, 1.0)
    panel_df["adj_ratio"] = panel_df["adj_factor"] / latest_adj
    for col in ("open", "high", "low", "close"):
        panel_df[f"{col}_raw"] = panel_df[col]
        panel_df[col] = panel_df[col] * panel_df["adj_ratio"]

    # Attach industry daily aggregates & market regime
    panel_df = panel_df.merge(ind_agg_df, on=["trade_date", "industry"], how="left")
    panel_df = panel_df.merge(
        mkt_df[["trade_date", "sh_pct", "cy_pct", "sh_above_ma5", "sh_above_ma10", "sh_above_ma20", "cy_above_ma10", "up_ratio", "zt_cnt", "dt_cnt", "break_rate", "l2up_rate", "deep_retrace_cnt", "amount_yi", "mkt_temp", "mkt_temp_ma3"]].rename(
            columns={"amount_yi": "mkt_amt_yi"}
        ),
        on="trade_date",
        how="left",
    )

    # Compute per-stock causal technicals vectorized via groupby
    g = panel_df.groupby("code", sort=False)
    panel_df["prev_close"] = g["close"].shift(1)
    panel_df["prev_open"] = g["open"].shift(1)
    panel_df["prev_high"] = g["high"].shift(1)
    panel_df["prev_low"] = g["low"].shift(1)
    panel_df["prev_vol"] = g["vol"].shift(1)
    panel_df["prev_pct"] = g["pct_chg"].shift(1)
    panel_df["prev_is_zt"] = g["is_zt"].shift(1).fillna(0)

    panel_df["ma5"] = g["close"].transform(lambda s: s.rolling(5, min_periods=3).mean())
    panel_df["ma10"] = g["close"].transform(lambda s: s.rolling(10, min_periods=5).mean())
    panel_df["ma20"] = g["close"].transform(lambda s: s.rolling(20, min_periods=10).mean())
    panel_df["ma60"] = g["close"].transform(lambda s: s.rolling(60, min_periods=20).mean())
    panel_df["ma5_prev"] = g["ma5"].shift(1)
    panel_df["ma10_prev"] = g["ma10"].shift(1)
    panel_df["ma20_prev"] = g["ma20"].shift(1)

    # Prior 5-day average volume (excluding today so vol_mult_5d is pure expansion ratio)
    panel_df["vol_ma5_prev"] = g["vol"].transform(lambda s: s.shift(1).rolling(5, min_periods=3).mean())
    panel_df["vol_mult_5d"] = panel_df["vol"] / panel_df["vol_ma5_prev"].replace(0, np.nan)
    panel_df["vol_ratio_prev"] = panel_df["vol"] / panel_df["prev_vol"].replace(0, np.nan)

    # True range & ATR10%
    tr1 = panel_df["high"] - panel_df["low"]
    tr2 = (panel_df["high"] - panel_df["prev_close"]).abs()
    tr3 = (panel_df["low"] - panel_df["prev_close"]).abs()
    panel_df["tr_pct"] = np.maximum(tr1, np.maximum(tr2, tr3)) / panel_df["prev_close"].replace(0, np.nan) * 100.0
    panel_df["atr10_pct"] = panel_df.groupby("code", sort=False)["tr_pct"].transform(lambda s: s.rolling(10, min_periods=5).mean())

    # Pre-returns (strictly up to t-1, and up to t)
    panel_df["ret_3d"] = g["close"].pct_change(3) * 100.0
    panel_df["ret_5d"] = g["close"].pct_change(5) * 100.0
    panel_df["ret_10d"] = g["close"].pct_change(10) * 100.0
    panel_df["ret_20d"] = g["close"].pct_change(20) * 100.0
    panel_df["pre_ret_5d"] = g["ret_5d"].shift(1)
    panel_df["pre_ret_10d"] = g["ret_10d"].shift(1)
    panel_df["pre_ret_20d"] = g["ret_20d"].shift(1)

    # 20d high/low position
    panel_df["high_20d_prev"] = g["high"].transform(lambda s: s.shift(1).rolling(20, min_periods=5).max())
    panel_df["low_20d_prev"] = g["low"].transform(lambda s: s.shift(1).rolling(20, min_periods=5).min())
    panel_df["pos_20d"] = (panel_df["close"] - panel_df["low_20d_prev"]) / (panel_df["high_20d_prev"] - panel_df["low_20d_prev"]).replace(0, np.nan)

    # Candle anatomy
    hl_rng = (panel_df["high"] - panel_df["low"]).replace(0, np.nan)
    panel_df["close_pos"] = (panel_df["close"] - panel_df["low"]) / hl_rng
    panel_df["upper_shadow_pct"] = (panel_df["high"] - np.maximum(panel_df["open"], panel_df["close"])) / panel_df["prev_close"].replace(0, np.nan) * 100.0
    panel_df["lower_shadow_pct"] = (np.minimum(panel_df["open"], panel_df["close"]) - panel_df["low"]) / panel_df["prev_close"].replace(0, np.nan) * 100.0
    panel_df["body_pct"] = (panel_df["close"] - panel_df["open"]) / panel_df["prev_close"].replace(0, np.nan) * 100.0
    panel_df["amplitude_pct"] = (panel_df["high"] - panel_df["low"]) / panel_df["prev_close"].replace(0, np.nan) * 100.0

    # Board & tradability limits
    panel_df["board"] = panel_df["code"].map(classify_board)
    lim_pct = panel_df["board"].map({"MAIN": 9.8, "CHINEXT": 19.6, "STAR": 19.6, "BSE": 29.5}).fillna(9.8)
    # Locked one-line limit up / limit down (unbuyable / unsellable)
    panel_df["locked_up"] = ((panel_df["open"] == panel_df["high"]) & (panel_df["low"] == panel_df["close"]) & (panel_df["pct_chg"] >= lim_pct * 0.95)).astype(int)
    panel_df["locked_down"] = ((panel_df["open"] == panel_df["low"]) & (panel_df["high"] == panel_df["close"]) & (panel_df["pct_chg"] <= -lim_pct * 0.95)).astype(int)
    panel_df["close_limit_up"] = ((panel_df["is_zt"] == 1) | (panel_df["pct_chg"] >= lim_pct)).astype(int)

    # 4. Clean & normalize pool_entries
    def align_to_trade_date(d_str: str) -> tuple[str, bool]:
        if d_str in td_to_idx:
            return d_str, False
        # Map non-trading day (e.g. Saturday 2026-04-18) to next open trading day
        nxt = [td for td in all_tds if td >= d_str]
        return (nxt[0], True) if nxt else (d_str, True)

    cleaned_rows = []
    for _, r in pool_raw.iterrows():
        td_aligned, was_non_td = align_to_trade_date(str(r["entry_date"]))
        pt = str(r["pool_type"]).strip()
        is_b = "爆发" in pt
        is_t = "趋势" in pt
        cleaned_rows.append(
            {
                "row_id": int(r["row_id"]),
                "raw_entry_date": str(r["entry_date"]),
                "trade_date": td_aligned,
                "was_non_td": was_non_td,
                "entry_ts": str(r["entry_ts"]),
                "entry_hhmm": str(r["entry_hhmm"]),
                "entry_price_raw": r["entry_price"] if pd.notna(r["entry_price"]) else np.nan,
                "code": str(r["code"]).zfill(6),
                "symbol": str(r["symbol"]),
                "name": str(r["name"]),
                "raw_pool_type": pt,
                "has_burst": is_b,
                "has_trend": is_t,
            }
        )
    ev = pd.DataFrame(cleaned_rows)

    # Deduplicate same (trade_date, code): merge same-day dual hits into '双池共振'
    ev = ev.sort_values(["trade_date", "code", "entry_ts", "row_id"]).reset_index(drop=True)
    merged_events = []
    for (td, code), grp in ev.groupby(["trade_date", "code"], sort=False):
        has_b = bool(grp["has_burst"].any())
        has_t = bool(grp["has_trend"].any())
        if has_b and has_t:
            pool_bucket = "双池共振"
        elif has_b:
            pool_bucket = "爆发池"
        else:
            pool_bucket = "趋势池"
        # Pick earliest timestamp & valid price
        first = grp.iloc[0]
        valid_prices = grp["entry_price_raw"].dropna()
        ep = float(valid_prices.iloc[0]) if len(valid_prices) > 0 else np.nan
        # Prefer non-empty hhmm
        valid_hhmm = [h for h in grp["entry_hhmm"].tolist() if h]
        hhmm = valid_hhmm[0] if valid_hhmm else ""
        merged_events.append(
            {
                "trade_date": td,
                "td_idx": td_to_idx.get(td, -1),
                "code": code,
                "symbol": first["symbol"],
                "name": first["name"],
                "pool_bucket": pool_bucket,
                "raw_pool_types": "+".join(sorted(set(grp["raw_pool_type"]))),
                "same_day_hits": len(grp),
                "entry_ts": first["entry_ts"],
                "entry_hhmm": hhmm,
                "time_slot": classify_time_slot(hhmm),
                "entry_price_raw": ep,
                "price_imputed": int(pd.isna(ep)),
                "was_non_td": int(grp["was_non_td"].any()),
                "board": classify_board(code),
                "is_st": int(("ST" in str(first["name"]).upper()) or ("退" in str(first["name"]))),
            }
        )
    events = pd.DataFrame(merged_events).sort_values(["td_idx", "entry_hhmm", "code"]).reset_index(drop=True)

    # Attach T0 bar & industry features to events
    events = events.merge(
        panel_df,
        on=["trade_date", "td_idx", "code", "board"],
        how="left",
        suffixes=("", "_bar"),
    )

    # Impute missing entry_price_raw using open_raw (or close_raw if missing)
    events["entry_price_raw_filled"] = events["entry_price_raw"].fillna(events["open_raw"]).fillna(events["close_raw"])
    # Forward-adjust entry price with T0 adj_ratio!
    events["entry_price_qfq"] = events["entry_price_raw_filled"] * events["adj_ratio"].fillna(1.0)
    # Clip absurd discrepancies (check audit later)
    events["entry_vs_open_pct"] = (events["entry_price_qfq"] / events["open"].replace(0, np.nan) - 1.0) * 100.0
    events["entry_vs_close_pct"] = (events["close"] / events["entry_price_qfq"].replace(0, np.nan) - 1.0) * 100.0
    events["entry_vs_preclose_pct"] = (events["entry_price_qfq"] / events["prev_close"].replace(0, np.nan) - 1.0) * 100.0

    # Pool meta-features (strictly causal at T0!)
    # 1. Same-day pool count by bucket & total
    day_tot = events.groupby("trade_date")["code"].transform("count")
    day_bucket_cnt = events.groupby(["trade_date", "pool_bucket"])["code"].transform("count")
    day_ind_cnt = events.groupby(["trade_date", "industry"])["code"].transform("count")
    events["day_pool_total"] = day_tot
    events["day_bucket_cnt"] = day_bucket_cnt
    events["day_ind_pool_cnt"] = day_ind_cnt

    # 2. Repeat pool entry count within prior 5, 10, 20 trading days (strictly < td_idx)
    rep5, rep10, rep20, recent_dual = [], [], [], []
    hist_by_code: dict[str, list[tuple[int, str]]] = {}
    for _, r in events.iterrows():
        c = r["code"]
        ti = int(r["td_idx"])
        pb = r["pool_bucket"]
        prevs = hist_by_code.get(c, [])
        r5 = sum(1 for t0, _ in prevs if 0 < ti - t0 <= 5)
        r10 = sum(1 for t0, _ in prevs if 0 < ti - t0 <= 10)
        r20 = sum(1 for t0, _ in prevs if 0 < ti - t0 <= 20)
        # Dual pool within 3 trading days
        other_pool = any(
            0 < ti - t0 <= 3 and (
                (pb == "爆发池" and p0 in ("趋势池", "双池共振"))
                or (pb == "趋势池" and p0 in ("爆发池", "双池共振"))
                or pb == "双池共振"
            )
            for t0, p0 in prevs
        )
        rep5.append(r5)
        rep10.append(r10)
        rep20.append(r20)
        recent_dual.append(int(pb == "双池共振" or other_pool))
        hist_by_code.setdefault(c, []).append((ti, pb))
    events["repeat_5d"] = rep5
    events["repeat_10d"] = rep10
    events["repeat_20d"] = rep20
    events["dual_3d"] = recent_dual

    # Split tags & universes
    events["split"] = np.where(events["trade_date"] <= IS_END_DATE, "IS", "OOS")
    events["in_univ_all"] = ((events["is_st"] == 0) & (events["board"] != "BSE") & events["close"].notna()).astype(int)
    events["in_univ_sub100"] = (
        (events["in_univ_all"] == 1)
        & (events["board"].isin(["MAIN", "CHINEXT"]))
        & (events["entry_price_raw_filled"] < 100.0)
    ).astype(int)

    # Build fast lookup dictionary: stock_bars[code] = DataFrame indexed by td_idx
    panel_df = panel_df.sort_values(["code", "td_idx"]).reset_index(drop=True)
    stock_bars: dict[str, pd.DataFrame] = {}
    for code, grp in panel_df.groupby("code", sort=False):
        stock_bars[str(code)] = grp.set_index("td_idx", drop=False)

    return {
        "cal_df": cal_df,
        "td_to_idx": td_to_idx,
        "idx_to_td": idx_to_td,
        "mkt_df": mkt_df,
        "events": events,
        "panel_df": panel_df,
        "stock_bars": stock_bars,
    }


if __name__ == "__main__":
    bundle = load_and_prepare_data()
    ev = bundle["events"]
    print(f"Prepared events: {len(ev)} unique (trade_date, code) rows from {ev['trade_date'].min()} ~ {ev['trade_date'].max()}")
    print("Pool buckets:", ev["pool_bucket"].value_counts().to_dict())
    print("Boards:", ev["board"].value_counts().to_dict())
    print("Split:", ev["split"].value_counts().to_dict())
    print("Universe A (全A除ST北交):", ev["in_univ_all"].sum(), "| Universe B (主创<100元):", ev["in_univ_sub100"].sum())
    print("Missing close after join:", ev["close"].isna().sum())
    print("Imputed prices:", ev["price_imputed"].sum(), "| Non-TD aligned:", ev["was_non_td"].sum())
