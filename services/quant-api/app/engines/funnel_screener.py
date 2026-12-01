"""Stage-by-stage 4-level A-share Stock Selection Funnel Engine (docs/03 §1).

Stages:
  Stage 0: Non-ST active A-shares (~5,360)
  Stage 1: Mild volume breakout (1.5x ~ 3.0x bullish candle) OR first-board ZT (turnover >= 1.5%)
  Stage 2: Mainline theme protection (sector_zt_count >= 3 AND sector_net_inflow_yi > 0)
  Stage 3: Same-theme, same-tier unique Dragon-1 deduplication (curated cores)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from app.utils.math_safe import safe_float


@dataclass
class FunnelResult:
    total_ashare: int
    mild_vol_recall: int
    mainline_protected: int
    curated_cores: int
    picks: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)


def run_daily_selection_funnel(
    quotes_df: pd.DataFrame,
    sector_stats_df: pd.DataFrame,
) -> FunnelResult:
    """Execute the deterministic 4-stage selection funnel with full empty/zero safety."""
    if quotes_df is None or quotes_df.empty:
        return FunnelResult(0, 0, 0, 0, [], [])

    df = quotes_df.copy()
    for col, default in [
        ("name", ""),
        ("symbol", ""),
        ("open", 0.0),
        ("close", 0.0),
        ("vol_mult_5d", 0.0),
        ("consec_boards", 0),
        ("turnover_rate", 0.0),
        ("theme_id", ""),
        ("tier_bucket", "CORE"),
        ("first_mover_rank", 99),
        ("seal_timestamp_asc", 999999),
        ("net_buy_yi", 0.0),
    ]:
        if col not in df.columns:
            df[col] = default

    df["name"] = df["name"].fillna("").astype(str)
    # Stage 0: Filter ST / *ST / 退市 stocks
    stage0 = df[~df["name"].str.contains(r"ST|退", regex=True, case=False)].copy()
    total_ashare = int(len(stage0))
    if stage0.empty:
        return FunnelResult(0, 0, 0, 0, [], [])

    # Stage 1: Mild volume bullish candle (1.5x ~ 3.0x) OR first limit-up board with turnover >= 1.5%
    vol_mult = pd.to_numeric(stage0["vol_mult_5d"], errors="coerce").fillna(0.0)
    close_p = pd.to_numeric(stage0["close"], errors="coerce").fillna(0.0)
    open_p = pd.to_numeric(stage0["open"], errors="coerce").fillna(0.0)
    boards = pd.to_numeric(stage0["consec_boards"], errors="coerce").fillna(0).astype(int)
    t_rate = pd.to_numeric(stage0["turnover_rate"], errors="coerce").fillna(0.0)

    cond_mild_vol = vol_mult.between(1.5, 3.0) & (close_p > open_p)
    cond_first_zt = (boards == 1) & (t_rate >= 1.5)
    stage1 = stage0[cond_mild_vol | cond_first_zt].copy()
    mild_vol_recall = int(len(stage1))

    if stage1.empty or sector_stats_df is None or sector_stats_df.empty:
        return FunnelResult(total_ashare, mild_vol_recall, 0, 0, [], [])

    sec = sector_stats_df.copy()
    for col, default in [("theme_id", ""), ("sector_zt_count", 0), ("sector_net_inflow_yi", 0.0)]:
        if col not in sec.columns:
            sec[col] = default

    merged = stage1.merge(
        sec[["theme_id", "sector_zt_count", "sector_net_inflow_yi"]].drop_duplicates(subset=["theme_id"]),
        on="theme_id",
        how="inner",
    )

    sec_zt = pd.to_numeric(merged["sector_zt_count"], errors="coerce").fillna(0)
    sec_inflow = pd.to_numeric(merged["sector_net_inflow_yi"], errors="coerce").fillna(0.0)
    stage2 = merged[(sec_zt >= 3) & (sec_inflow > 0.0)].copy()
    mainline_protected = int(len(stage2))

    if stage2.empty:
        rejected_no_sector = merged[(sec_zt < 3) | (sec_inflow <= 0.0)].copy()
        rej_list = [
            {
                **row,
                "reject_reason": "所属题材无主线梯队保护（涨停<3家或净流出），孤立突破负期望淘汰",
            }
            for row in rejected_no_sector.to_dict(orient="records")
        ]
        return FunnelResult(total_ashare, mild_vol_recall, 0, 0, [], rej_list)

    # Stage 3: Same-theme, same-tier unique Dragon-1 deduplication
    stage2["first_mover_rank"] = pd.to_numeric(stage2["first_mover_rank"], errors="coerce").fillna(99)
    stage2["seal_timestamp_asc"] = pd.to_numeric(stage2["seal_timestamp_asc"], errors="coerce").fillna(999999)
    stage2["net_buy_yi"] = pd.to_numeric(stage2["net_buy_yi"], errors="coerce").fillna(0.0)

    ordered = stage2.sort_values(
        by=["first_mover_rank", "seal_timestamp_asc", "net_buy_yi"],
        ascending=[True, True, False],
    )
    picks_df = ordered.groupby(["theme_id", "tier_bucket"], as_index=False, sort=False).head(1)
    pick_symbols = set(picks_df["symbol"].astype(str).tolist())

    rejected_df = ordered[~ordered["symbol"].astype(str).isin(pick_symbols)].copy()
    rejected_records: list[dict[str, Any]] = []
    for row in rejected_df.to_dict(orient="records"):
        row["reject_reason"] = (
            f"同题材({row.get('theme_id')})同身位后排淘汰：先手排名/封板时点落后于龙一，防情绪高潮追杂毛"
        )
        row["vol_mult_5d"] = safe_float(row.get("vol_mult_5d"))
        rejected_records.append(row)

    picks_records = picks_df.to_dict(orient="records")
    return FunnelResult(
        total_ashare=total_ashare,
        mild_vol_recall=mild_vol_recall,
        mainline_protected=mainline_protected,
        curated_cores=len(picks_records),
        picks=picks_records,
        rejected=rejected_records,
    )
