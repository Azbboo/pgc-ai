"""Canonical entry prices and forward price observations for arena picks."""

from typing import Any

from app.engines.call_auction.seal_state_machine import is_locked_yizi
from app.engines.strategy_arena.exit_risk import risk_inputs
from app.engines.strategy_arena.models import AUCTION_STRATEGY_IDS, MarketHistoryBundle
from app.utils.math_safe import safe_float, safe_pct_change

BIG_LOSS_PCT = -4.0


def is_big_loss(net_pct: float | None) -> bool:
    """Only realized returns after both fees count toward a large loss."""
    return net_pct is not None and net_pct <= BIG_LOSS_PCT


def execution_mode(day: str, mode: str, factors: dict[str, Any] | None) -> str:
    """A same-day after-hours publication first becomes actionable at the next open."""
    published = (factors or {}).get("published_through")
    return "NEXT_OPEN" if published and day and str(published)[:10] >= day else mode


def entry_day(bundle: MarketHistoryBundle, day: str, mode: str) -> str:
    if mode != "NEXT_OPEN":
        return day
    idx = bundle.date_to_idx.get(day)
    return bundle.dates[idx + 1] if idx is not None and idx + 1 < len(bundle.dates) else ""


def portfolio_eligible(pick: dict[str, Any]) -> bool:
    factors = pick.get("factors") or {}
    return not (pick.get("outcome_status") == "UNBUYABLE" or factors.get("tail_hard_block")
                or pick.get("insufficient_history") or factors.get("insufficient_history"))


def traded(bar: dict[str, Any] | None) -> bool:
    """A carried quote alone is not evidence that an order could execute."""
    return bool(bar and not (bar.get("suspended") or bar.get("is_suspended"))
                and any(safe_float(bar.get(key)) > 0 for key in ("vol", "volume", "amount_yi", "amount")))


def locked_entry(bundle: MarketHistoryBundle, sym: str, day: str, opening: bool) -> bool:
    bar = bundle.bars_by_sym.get(sym, {}).get(day, {})
    auc = bundle.auction_by_date.get(day, {}).get(sym, {})
    ratio = safe_float(bar.get("qfq_ratio")) or 1.0
    prior = safe_float(bar.get("raw_prev_close")) or round(safe_float(bar.get("prev_close")) / ratio, 2)
    idx = bundle.date_to_idx.get(day, 0)
    if prior <= 0 and idx:
        prior = round(safe_float(bundle.bars_by_sym.get(sym, {}).get(bundle.dates[idx - 1], {}).get("close")) / ratio, 2)
    price = safe_float(bar.get("raw_open")) or safe_float(bar.get("open")) / ratio
    if opening:
        seal = bundle.fd_frames_by_date.get(day, {}).get(sym, {}).get("ztwme_0925")
        auction_price = safe_float(auc.get("m_price"))
        if auction_price and is_locked_yizi(sym, safe_float(auc.get("auc_pct_chg")), price=auction_price, prior=prior):
            return True
        price = price or auction_price
        if not price and auc.get("is_locked_yizi"):
            return True
        return is_locked_yizi(sym, safe_float(auc.get("auc_pct_chg")), safe_float(seal), price=price, prior=prior)
    raw_o = round(price, 2)
    raw_c = safe_float(bar.get("raw_close")) or round(safe_float(bar.get("close")) / ratio, 2)
    pct = safe_float(bar.get("pct_chg"))
    if prior <= 0 and raw_c > 0 and pct > -100:
        prior = round(raw_c / (1 + pct / 100), 2)
    locked_close = raw_c > 0 and is_locked_yizi(sym, pct, price=raw_c, prior=prior)
    if locked_close and raw_o > 0 and is_locked_yizi(sym, pct, price=raw_o, prior=prior):
        return True
    lp = bundle.limits_by_date.get(day, {}).get(sym)
    reopened = lp and lp.get("limit_type") == "u" and (lp.get("is_break") or safe_float(lp.get("open_times")) > 0)
    return locked_close and not reopened


def unbuyable(bundle, sym: str, day: str, opening: bool, status: str | None = None) -> bool:
    return (status == "UNBUYABLE" or not traded(bundle.bars_by_sym.get(sym, {}).get(day))
            or locked_entry(bundle, sym, day, opening))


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
    if entry_mode == "NEXT_OPEN":
        trade_date = entry_day(bundle, trade_date, entry_mode)
        bar = bundle.bars_by_sym.get(sym, {}).get(trade_date)
        if not bar or locked_entry(bundle, sym, trade_date, True):
            return 0.0
        raw = safe_float(bundle.auction_by_date.get(trade_date, {}).get(sym, {}).get("m_price"))
        ratio = safe_float(bar.get("qfq_ratio"), 1.0)
        return raw * ratio if raw > 0 and ratio > 0 else safe_float(bar.get("open"))
    b0 = bundle.bars_by_sym.get(sym, {}).get(trade_date)
    stored = safe_float(stored_entry_close, 0.0)
    is_auction = entry_mode == "AUCTION_OPEN" or (not entry_mode and strategy_id in AUCTION_STRATEGY_IDS)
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
                return raw_mp * qfq_ratio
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
                return stored * qfq_ratio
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
    version_tag: str | None = None,
    factors: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute strictly forward real T+1 / T+3 / T+5 / T+10 / T+20 performance on unified QFQ scale."""
    signal_day = trade_date
    entry_mode = execution_mode(signal_day, entry_mode, factors)
    trade_date = entry_day(bundle, signal_day, entry_mode)
    d_idx = bundle.date_to_idx.get(trade_date)
    sym = str(symbol or "").upper()
    opening = entry_mode in {"NEXT_OPEN", "AUCTION_OPEN"} or (not entry_mode and strategy_id in AUCTION_STRATEGY_IDS)
    # An absent quote has no executable price and may still arrive with a later refresh.
    if d_idx is None or trade_date not in bundle.bars_by_sym.get(sym, {}):
        return {"outcome_status": "PENDING", "is_big_noodle": False}
    if unbuyable(bundle, sym, trade_date, opening):
        return {"outcome_status": "UNBUYABLE", "is_big_noodle": False}
    buy_px = resolve_canonical_entry_price(
        bundle, sym, signal_day, entry_close, strategy_id=strategy_id, entry_mode=entry_mode
    )
    if buy_px <= 0:
        return {"outcome_status": "PENDING", "is_big_noodle": False}

    sym_bars = bundle.bars_by_sym.get(sym, {})
    b0 = sym_bars.get(trade_date)
    is_auction = opening
    t0_o2c_pct: float | None = None
    if b0 is not None and safe_float(b0.get("close")) > 0:
        t0_base = buy_px if is_auction else safe_float(b0.get("open"), 0.0)
        if t0_base > 0:
            t0_o2c_pct = round(safe_pct_change(safe_float(b0["close"]), t0_base, 0.0), 2)

    future_bars: list[tuple[str, dict[str, Any]]] = []
    for i in range(d_idx + 1, len(bundle.dates)):
        td = bundle.dates[i]
        b = sym_bars.get(td)
        if traded(b) and safe_float(b.get("close")) > 0:
            future_bars.append((td, b))
            if len(future_bars) == 20:
                break
    if not future_bars:
        return {"t0_o2c_pct": t0_o2c_pct, "canonical_entry_price": round(buy_px, 4 if opening else 2),
                "outcome_status": "PENDING", "is_big_noodle": False}

    nxt_td, b1 = future_bars[0]
    next_open_pct = round(safe_pct_change(safe_float(b1["open"]), buy_px, 0.0), 2)
    next_high_pct = round(safe_pct_change(safe_float(b1["high"]), buy_px, 0.0), 2)
    next_close_pct = round(safe_pct_change(safe_float(b1["close"]), buy_px, 0.0), 2)

    from .exit_simulator import get_exit_profile, simulate_trade_exit_on_bundle

    profile = get_exit_profile(strategy_id, version_tag)
    if (opening or (strategy_id and profile.mode == "t1_close")) and nxt_td != bundle.dates[d_idx + 1]:
        nxt_td = next_open_pct = next_high_pct = next_close_pct = None

    t3_slice = future_bars[:3]
    t3_max_pct = round(max(safe_pct_change(safe_float(b["high"]), buy_px, 0.0) for _, b in t3_slice), 2) if len(t3_slice) >= 3 else None
    t3_close_pct = round(safe_pct_change(safe_float(t3_slice[-1][1]["close"]), buy_px, 0.0), 2) if len(t3_slice) >= 3 else None

    t5_slice = future_bars[:5]
    t5_max_pct = round(max(safe_pct_change(safe_float(b["high"]), buy_px, 0.0) for _, b in t5_slice), 2) if len(t5_slice) >= 5 else None
    t5_close_pct = round(safe_pct_change(safe_float(t5_slice[-1][1]["close"]), buy_px, 0.0), 2) if len(t5_slice) >= 5 else None

    # ADR-007 T+10 / T+20 swing horizon & 20D max drawdown from entry
    t10_slice = future_bars[:10]
    t10_max_pct = round(max(safe_pct_change(safe_float(b["high"]), buy_px, 0.0) for _, b in t10_slice), 2) if len(t10_slice) >= 10 else None
    t10_close_pct = round(safe_pct_change(safe_float(t10_slice[-1][1]["close"]), buy_px, 0.0), 2) if len(t10_slice) >= 10 else None

    t20_slice = future_bars[:20]
    t20_max_pct = round(max(safe_pct_change(safe_float(b["high"]), buy_px, 0.0) for _, b in t20_slice), 2) if len(t20_slice) >= 20 else None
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
    max_dd_20d_pct = round(max_dd_20, 2) if len(t20_slice) >= 20 else None

    status = "COMPLETE" if len(future_bars) >= 5 else "PARTIAL"
    execution = {}
    if opening or strategy_id:
        mode = entry_mode or ("AUCTION_OPEN" if opening else "CLOSE")
        ex = simulate_trade_exit_on_bundle(
            bundle, sym, signal_day, buy_px, profile, entry_mode=mode,
            **risk_inputs(factors),
        )
        status = "COMPLETE" if ex else "PENDING"
        if ex:
            execution = dict(exit_trade_date=ex["exit_trade_date"], split_trail_ret_pct=ex["net_ret_pct"],
                             exit_reason=ex["exit_reason"])
    return {
        **execution,
        "next_trade_date": nxt_td,
        "canonical_entry_price": round(buy_px, 4 if opening else 2),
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
        "is_big_noodle": is_big_loss(execution.get("split_trail_ret_pct")),
        "outcome_status": status,
    }
