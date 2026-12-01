"""Realistic Concentrated Portfolio Simulator (2-slot / 3-slot, T+1, daily MTM equity curve, monthly PnL).

Designed for the user's exact trading profile:
- Highly concentrated 2~3 concurrent positions (33%~50% per slot)
- Max 1~2 new opens per trading day
- Strict causal ranking when multiple candidates trigger on the same day
- True daily mark-to-market (MTM) equity curve, max drawdown, Sharpe, Calmar, monthly returns
- Round-trip cost 0.30% (0.15% buy + 0.15% sell)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

COST_ONE_WAY = 0.0015


@dataclass
class PortfolioConfig:
    name: str
    max_slots: int = 3
    max_new_per_day: int = 2
    initial_capital: float = 1_000_000.0
    rank_col: str = "rank_score"
    start_date: str | None = None
    end_date: str | None = None


def simulate_concentrated_portfolio(
    trades_df: pd.DataFrame,
    stock_bars: dict[str, pd.DataFrame],
    cal_df: pd.DataFrame,
    pcfg: PortfolioConfig,
) -> dict[str, Any]:
    """Simulate realistic slot-constrained portfolio with true daily MTM equity."""
    cal = cal_df.sort_values("td_idx").copy()
    if pcfg.start_date:
        cal = cal[cal["trade_date"] >= pcfg.start_date]
    if pcfg.end_date:
        cal = cal[cal["trade_date"] <= pcfg.end_date]
    if len(cal) == 0:
        return {"n_trades": 0}

    td_list = cal["td_idx"].tolist()
    td_to_date = dict(zip(cal["td_idx"], cal["trade_date"]))
    min_td, max_td = td_list[0], td_list[-1]

    cand = trades_df.copy()
    cand = cand[(cand["buy_td"] >= min_td) & (cand["buy_td"] <= max_td)].copy()
    if pcfg.rank_col not in cand.columns:
        cand[pcfg.rank_col] = 0.0

    # Group candidates by buy_td
    cands_by_td: dict[int, pd.DataFrame] = {
        int(td): grp.sort_values(pcfg.rank_col, ascending=False)
        for td, grp in cand.groupby("buy_td")
    }

    cash = pcfg.initial_capital
    # Active positions: dict[code -> pos dict]
    positions: dict[str, dict[str, Any]] = {}
    executed_trades: list[dict[str, Any]] = []
    daily_records: list[dict[str, Any]] = []

    for td in td_list:
        dt_str = td_to_date[td]

        # 1. Process scheduled exits on day td (recall T+1 guarantees exit_td > buy_td)
        to_close = [c for c, p in positions.items() if p["exit_td"] <= td]
        for code in to_close:
            pos = positions.pop(code)
            # Apply exact net_ret computed by trade exit simulator (which already includes split TP & 0.30% cost!)
            proceeds = pos["alloc"] * (1.0 + pos["net_ret"] / 100.0)
            cash += proceeds
            executed_trades.append(
                {
                    **pos["trade_row"],
                    "alloc": pos["alloc"],
                    "pnl_rmb": proceeds - pos["alloc"],
                    "slot_pct": pos["alloc"] / max(pos["entry_equity"], 1.0) * 100.0,
                }
            )

        # 2. Compute pre-entry MTM equity for sizing new opens
        pos_val = 0.0
        for code, pos in positions.items():
            sb = stock_bars.get(code)
            if sb is not None and td in sb.index:
                px = float(sb.loc[td, "close"])
                pos["last_px"] = px
            else:
                px = pos["last_px"]
            # Approximate MTM value (bounded cleanly)
            pos_val += pos["alloc"] * (px / pos["buy_px"])
        cur_equity = cash + pos_val

        # 3. Open new positions if free slots exist
        free_slots = pcfg.max_slots - len(positions)
        if free_slots > 0 and td in cands_by_td:
            day_cands = cands_by_td[td]
            opened_today = 0
            for _, row in day_cands.iterrows():
                if free_slots <= 0 or opened_today >= pcfg.max_new_per_day:
                    break
                code = str(row["code"])
                if code in positions:
                    continue
                target_alloc = min(cash, cur_equity / pcfg.max_slots)
                if target_alloc < cur_equity * 0.15:
                    break
                cash -= target_alloc
                positions[code] = {
                    "code": code,
                    "buy_td": int(row["buy_td"]),
                    "exit_td": int(row["exit_td"]),
                    "buy_px": float(row["buy_px"]),
                    "last_px": float(row["buy_px"]),
                    "net_ret": float(row["net_ret"]),
                    "alloc": target_alloc,
                    "entry_equity": cur_equity,
                    "trade_row": row.to_dict(),
                }
                free_slots -= 1
                opened_today += 1

        # 4. End-of-day MTM equity
        eod_pos_val = 0.0
        for code, pos in positions.items():
            sb = stock_bars.get(code)
            if sb is not None and td in sb.index:
                px = float(sb.loc[td, "close"])
                pos["last_px"] = px
            else:
                px = pos["last_px"]
            eod_pos_val += pos["alloc"] * (px / pos["buy_px"])
        eod_equity = cash + eod_pos_val
        daily_records.append(
            {
                "td_idx": td,
                "trade_date": dt_str,
                "equity": eod_equity,
                "cash": cash,
                "n_pos": len(positions),
                "exposure_pct": (eod_pos_val / max(eod_equity, 1.0)) * 100.0,
            }
        )

    # Mark any open positions at end_date cleanly for trade accounting
    for code, pos in list(positions.items()):
        mtm_ret = ((pos["last_px"] * (1.0 - COST_ONE_WAY)) / (pos["buy_px"] * (1.0 + COST_ONE_WAY)) - 1.0) * 100.0
        executed_trades.append(
            {
                **pos["trade_row"],
                "net_ret": mtm_ret,
                "exit_reason": "OPEN_MTM",
                "alloc": pos["alloc"],
                "pnl_rmb": pos["alloc"] * mtm_ret / 100.0,
            }
        )

    eq_df = pd.DataFrame(daily_records)
    eq_df["ret"] = eq_df["equity"].pct_change().fillna(0.0)
    eq_df["peak"] = eq_df["equity"].cummax()
    eq_df["dd_pct"] = (eq_df["equity"] / eq_df["peak"] - 1.0) * 100.0

    total_ret = (float(eq_df["equity"].iloc[-1]) / pcfg.initial_capital - 1.0) * 100.0
    max_dd = float(eq_df["dd_pct"].min())
    n_days = len(eq_df)
    ann_ret = ((float(eq_df["equity"].iloc[-1]) / pcfg.initial_capital) ** (242.0 / max(n_days, 1)) - 1.0) * 100.0 if n_days >= 10 else total_ret
    calmar = ann_ret / abs(max_dd) if max_dd < -1e-6 else 99.0
    std_d = float(eq_df["ret"].std())
    sharpe = (float(eq_df["ret"].mean()) / std_d * np.sqrt(242.0)) if std_d > 1e-9 else 0.0

    # Monthly returns
    eq_df["ym"] = eq_df["trade_date"].str[:7]
    monthly = {}
    prev_eq = pcfg.initial_capital
    for ym, grp in eq_df.groupby("ym", sort=True):
        end_eq = float(grp["equity"].iloc[-1])
        monthly[str(ym)] = round((end_eq / prev_eq - 1.0) * 100.0, 2)
        prev_eq = end_eq

    etdf = pd.DataFrame(executed_trades)
    if len(etdf) > 0:
        wins = etdf[etdf["net_ret"] > 0]
        losses = etdf[etdf["net_ret"] <= 0]
        pf = float(wins["net_ret"].sum() / abs(losses["net_ret"].sum())) if len(losses) > 0 and losses["net_ret"].sum() != 0 else 99.0
        reg = etdf["regret_10"].dropna() if "regret_10" in etdf.columns else pd.Series(dtype=float)
        trade_stats = {
            "n_trades": int(len(etdf)),
            "win_pct": round(float((etdf["net_ret"] > 0).mean() * 100.0), 1),
            "avg_ret": round(float(etdf["net_ret"].mean()), 2),
            "pf": round(pf, 2),
            "mae3_med": round(float(etdf["mae_3d"].median()), 2),
            "mae3_p75": round(float(etdf["mae_3d"].quantile(0.25)), 2),
            "esc3_pct": round(float(etdf["escape_3d"].mean() * 100.0), 1),
            "tp1_pct": round(float(etdf["tp1_hit"].mean() * 100.0), 1),
            "regret_pct": round(float(reg.mean() * 100.0), 1) if len(reg) >= 3 else None,
        }
    else:
        trade_stats = {"n_trades": 0}

    return {
        "name": pcfg.name,
        "max_slots": pcfg.max_slots,
        "total_ret_pct": round(total_ret, 2),
        "ann_ret_pct": round(ann_ret, 2),
        "max_dd_pct": round(max_dd, 2),
        "calmar": round(calmar, 2),
        "sharpe": round(sharpe, 2),
        "avg_exposure_pct": round(float(eq_df["exposure_pct"].mean()), 1),
        "monthly_ret_pct": monthly,
        "trade_stats": trade_stats,
        "equity_curve": eq_df[["trade_date", "equity", "dd_pct", "n_pos", "exposure_pct"]],
        "executed_trades": etdf,
    }
