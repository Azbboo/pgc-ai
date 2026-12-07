"""Unified 09:25 Call-Auction Strength Engine (0~100) calibrated on 200k+ real A-share auctions.

Combines four transparent, zero-division-safe dimensions:
  1. Auction price gap (`auc_pct_chg`): centered at 50 for a flat 0% open.
  2. Undertaking volume expansion (`auc_to_pre_vol_pct` & `auc_vol_ratio`):
     boosts red opens, penalizes heavy-volume green dumps.
  3. Capital heft (`auc_amt_yi`): filters out tiny illiquid fake gaps.
  4. Price-volume resonance & open bid-book strength (`open_bid_pct`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.utils.math_safe import clamp, safe_float


@dataclass(frozen=True)
class AuctionStrengthResult:
    score: int
    signal: str
    tone: str  # "up" | "gold" | "neutral" | "down"


def compute_auction_strength(
    *,
    auc_pct: float,
    auc_amt_yi: float,
    auc_vol_ratio: float | None = None,
    auc_to_pre_vol_pct: float | None = None,
    open_bid_pct: float | None = None,
) -> AuctionStrengthResult:
    """Compute a deterministic 0~100 call-auction strength score and trader Chinese tag."""
    pct = safe_float(auc_pct, 0.0)
    amt_yi = max(0.0, safe_float(auc_amt_yi, 0.0))
    vr = max(0.0, safe_float(auc_vol_ratio, 1.0)) if auc_vol_ratio is not None else 1.0
    pv_val = safe_float(auc_to_pre_vol_pct, 0.0) if auc_to_pre_vol_pct is not None else 0.0
    pv = pv_val if pv_val > 0.0 else None
    ob = safe_float(open_bid_pct, 0.0) if open_bid_pct is not None else 0.0

    # 1) Auction price gap delta (-28 .. +28)
    if pct >= 0.0:
        if pct <= 2.0:
            price_delta = (pct / 2.0) * 11.0
        elif pct <= 5.0:
            price_delta = 11.0 + ((pct - 2.0) / 3.0) * 10.0
        else:
            price_delta = 21.0 + clamp((pct - 5.0) / 5.0, 0.0, 1.0) * 7.0
    else:
        if pct >= -2.0:
            price_delta = (pct / 2.0) * 12.0
        elif pct >= -5.0:
            price_delta = -12.0 + ((pct + 2.0) / 3.0) * 10.0
        else:
            price_delta = -22.0 + clamp((pct + 5.0) / 4.0, -1.0, 0.0) * 6.0

    # 2) Volume expansion delta (positive on red/flat open, negative on deep green dump)
    vr_exp = clamp(
        (math.log1p(vr) - math.log1p(1.0)) / (math.log1p(8.0) - math.log1p(1.0)),
        -0.35,
        1.0,
    )
    if pv is not None:
        pv_exp = clamp(
            (math.log1p(pv) - math.log1p(0.4)) / (math.log1p(6.0) - math.log1p(0.4)),
            -0.35,
            1.0,
        )
        vol_exp = 0.6 * pv_exp + 0.4 * vr_exp
    else:
        vol_exp = vr_exp

    if pct >= 0.0:
        vol_delta = vol_exp * 14.0
    elif pct > -1.5:
        vol_delta = vol_exp * 4.0
    else:
        vol_delta = -max(0.0, vol_exp) * 12.0

    # 3) Capital heft delta (neutral ~0.05亿 / 500万)
    amt_heft = clamp(
        (math.log1p(amt_yi * 20.0) - math.log1p(1.0)) / (math.log1p(40.0) - math.log1p(1.0)),
        -0.25,
        1.0,
    )
    if pct >= 0.0:
        amt_delta = amt_heft * 8.0
    elif pct > -1.5:
        amt_delta = amt_heft * 2.0
    else:
        amt_delta = -max(0.0, amt_heft) * 5.0

    # 4) Price-volume resonance & open bid-book bonus
    bonus = 0.0
    if pct >= 2.0 and vr >= 1.8 and amt_yi >= 0.15:
        bonus += 4.0
    if ob > 0.0 and pct >= 5.0:
        bonus += min(3.0, ob * 0.3)

    score = int(round(clamp(50.0 + price_delta + vol_delta + amt_delta + bonus, 0.0, 100.0)))

    if score >= 80:
        return AuctionStrengthResult(score=score, signal="极强抢筹", tone="up")
    if score >= 65:
        return AuctionStrengthResult(score=score, signal="竞价偏强", tone="gold")
    if score >= 45:
        return AuctionStrengthResult(score=score, signal="平开承接", tone="neutral")
    if score >= 30:
        return AuctionStrengthResult(score=score, signal="竞价偏弱", tone="down")
    return AuctionStrengthResult(score=score, signal="竞价核警", tone="down")
