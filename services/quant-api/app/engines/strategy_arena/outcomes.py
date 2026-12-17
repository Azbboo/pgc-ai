"""Canonical entry prices and forward price observations for arena picks."""

from typing import Any

from app.engines.strategy_arena.models import AUCTION_STRATEGY_IDS, MarketHistoryBundle
from app.utils.math_safe import safe_float, safe_pct_change


def resolve_canonical_entry_price(
    bundle: MarketHistoryBundle,
    symbol: str,
    trade_date: str,
    stored_entry_close: float,
    *,
    strategy_id: str = "",
    entry_mode: str = "",
) -> float:
    """Resolve buy price on the EXACT same QFQ scale as `bundle.bars_by_sym`.

    Eliminates stale/unadjusted `entry_close` vs dynamic-QFQ `b1` ratio mismatches
    while preserving explicit intraday/open buy prices (e.g. 09:25 auction `m_price`).
    """
    sym = str(symbol or "").upper()
    b0 = bundle.bars_by_sym.get(sym, {}).get(trade_date)
    stored = safe_float(stored_entry_close, 0.0)
    is_auction = entry_mode == "AUCTION_OPEN" or strategy_id in AUCTION_STRATEGY_IDS
    if b0 is not None:
        qfq_ratio = safe_float(b0.get("qfq_ratio"), 1.0)
        o0 = safe_float(b0.get("open"), 0.0)
        h0 = safe_float(b0.get("high"), 0.0)
        l0 = safe_float(b0.get("low"), 0.0)
        c0 = safe_float(b0.get("close"), 0.0)
        if is_auction:
            auc_row = (bundle.auction_by_date.get(trade_date) or {}).get(sym)
            raw_mp = safe_float((auc_row or {}).get("m_price"), 0.0)
            if raw_mp > 0.0:
                return round(raw_mp * qfq_ratio, 4)
            if o0 > 0.0:
                return o0
        elif strategy_id:
            if c0 > 0.0:
                return c0
        else:
            # Direct caller without strategy_id: preserve in-bar custom entry prices (e.g. open price),
            # while snapping stale/unadjusted scale-corrupted prices onto current QFQ scale.
            lo_bound = min(x for x in (o0, l0, c0) if x > 0.0) * 0.95 if any(x > 0.0 for x in (o0, l0, c0)) else 0.0
            hi_bound = max(o0, h0, c0) * 1.05
            if stored > 0.0 and lo_bound <= stored <= hi_bound:
                return stored
            raw_o0 = safe_float(b0.get("raw_open"), 0.0)
            if stored > 0.0 and raw_o0 > 0.0 and abs(stored - raw_o0) / raw_o0 <= 0.03:
                return round(stored * qfq_ratio, 4)
            if c0 > 0.0:
                return c0
    return stored


def compute_pick_outcome(
    bundle: MarketHistoryBundle,
    symbol: str,
    trade_date: str,
    entry_close: float,
    *,
    strategy_id: str = "",
    entry_mode: str = "",
) -> dict[str, Any]:
    """Compute strictly forward real T+1 / T+3 / T+5 / T+10 / T+20 performance on unified QFQ scale."""
    d_idx = bundle.date_to_idx.get(trade_date)
    sym = str(symbol or "").upper()
    buy_px = resolve_canonical_entry_price(
        bundle, sym, trade_date, entry_close, strategy_id=strategy_id, entry_mode=entry_mode
    )
    if d_idx is None or buy_px <= 0:
        return {"outcome_status": "PENDING"}

    sym_bars = bundle.bars_by_sym.get(sym, {})
    b0 = sym_bars.get(trade_date)
    is_auction = entry_mode == "AUCTION_OPEN" or strategy_id in AUCTION_STRATEGY_IDS
    t0_o2c_pct: float | None = None
    if b0 is not None and safe_float(b0.get("close")) > 0:
        t0_base = buy_px if is_auction else safe_float(b0.get("open"), 0.0)
        if t0_base > 0:
            t0_o2c_pct = round(safe_pct_change(safe_float(b0["close"]), t0_base, 0.0), 2)

    future_bars: list[tuple[str, dict[str, Any]]] = []
    for i in range(d_idx + 1, min(len(bundle.dates), d_idx + 21)):
        td = bundle.dates[i]
        b = sym_bars.get(td)
        if b is not None and safe_float(b.get("close")) > 0:
            future_bars.append((td, b))

    if not future_bars:
        return {"t0_o2c_pct": t0_o2c_pct, "canonical_entry_price": round(buy_px, 2), "outcome_status": "PENDING"}

    nxt_td, b1 = future_bars[0]
    next_open_pct = round(safe_pct_change(safe_float(b1["open"]), buy_px, 0.0), 2)
    next_high_pct = round(safe_pct_change(safe_float(b1["high"]), buy_px, 0.0), 2)
    next_close_pct = round(safe_pct_change(safe_float(b1["close"]), buy_px, 0.0), 2)
    is_big_noodle = bool(
        next_close_pct <= -5.0
        or (next_high_pct - next_close_pct >= 7.0 and next_close_pct < 0.0)
        or (t0_o2c_pct is not None and t0_o2c_pct <= -5.0 and next_close_pct < 0.0)
    )

    t3_slice = future_bars[:3]
    t3_max_pct = round(max(safe_pct_change(safe_float(b["high"]), buy_px, 0.0) for _, b in t3_slice), 2) if len(t3_slice) >= 2 else None
    t3_close_pct = round(safe_pct_change(safe_float(t3_slice[-1][1]["close"]), buy_px, 0.0), 2) if len(t3_slice) >= 3 else None

    t5_slice = future_bars[:5]
    t5_max_pct = round(max(safe_pct_change(safe_float(b["high"]), buy_px, 0.0) for _, b in t5_slice), 2) if len(t5_slice) >= 4 else None
    t5_close_pct = round(safe_pct_change(safe_float(t5_slice[-1][1]["close"]), buy_px, 0.0), 2) if len(t5_slice) >= 5 else None

    # ADR-007 T+10 / T+20 swing horizon & 20D max drawdown from entry
    t10_slice = future_bars[:10]
    t10_max_pct = round(max(safe_pct_change(safe_float(b["high"]), buy_px, 0.0) for _, b in t10_slice), 2) if len(t10_slice) >= 8 else None
    t10_close_pct = round(safe_pct_change(safe_float(t10_slice[-1][1]["close"]), buy_px, 0.0), 2) if len(t10_slice) >= 10 else None

    t20_slice = future_bars[:20]
    t20_max_pct = round(max(safe_pct_change(safe_float(b["high"]), buy_px, 0.0) for _, b in t20_slice), 2) if len(t20_slice) >= 15 else None
    t20_close_pct = round(safe_pct_change(safe_float(t20_slice[-1][1]["close"]), buy_px, 0.0), 2) if len(t20_slice) >= 20 else None

    peak_20 = buy_px
    max_dd_20 = 0.0
    for _, fb in t20_slice:
        hi = safe_float(fb.get("high"), buy_px)
        lo = safe_float(fb.get("low"), buy_px)
        peak_20 = max(peak_20, hi)
        if peak_20 > 0 and lo > 0:
            dd = max(0.0, (1.0 - lo / peak_20) * 100.0)
            max_dd_20 = max(max_dd_20, dd)
    max_dd_20d_pct = round(max_dd_20, 2) if len(t20_slice) >= 3 else None

    status = "COMPLETE" if len(future_bars) >= 5 else "PARTIAL"
    return {
        "next_trade_date": nxt_td,
        "canonical_entry_price": round(buy_px, 2),
        "t0_o2c_pct": t0_o2c_pct,
        "next_open_pct": next_open_pct,
        "next_high_pct": next_high_pct,
        "next_close_pct": next_close_pct,
        "t3_max_pct": t3_max_pct,
        "t3_close_pct": t3_close_pct,
        "t5_max_pct": t5_max_pct,
        "t5_close_pct": t5_close_pct,
        "t10_max_pct": t10_max_pct,
        "t10_close_pct": t10_close_pct,
        "t20_max_pct": t20_max_pct,
        "t20_close_pct": t20_close_pct,
        "max_dd_20d_pct": max_dd_20d_pct,
        "is_big_noodle": is_big_noodle,
        "outcome_status": status,
    }
