"""Regression tests for QFQ cliff-proof scaling, same-scale pick outcomes, auction capital occupancy & N/C IPO filter."""

from __future__ import annotations

from app.domains.strategy.bundle_loader import apply_dynamic_qfq_to_bars
from app.engines.strategy_arena import (
    MarketHistoryBundle,
    compute_pick_outcome,
    is_excluded_new_or_st_stock,
    simulate_dual_track_metrics,
)


def _bar(
    td: str,
    sym: str,
    close: float,
    prev_close: float,
    *,
    pct_chg: float = 0.0,
    adj_factor: float = 0.0,
    open_p: float | None = None,
    high_p: float | None = None,
    low_p: float | None = None,
) -> dict:
    o = open_p if open_p is not None else close
    h = high_p if high_p is not None else max(o, close)
    lo = low_p if low_p is not None else min(o, close)
    return {
        "trade_date": td,
        "symbol": sym,
        "name": "测试股",
        "open": o,
        "high": h,
        "low": lo,
        "close": close,
        "raw_close": close,
        "prev_close": prev_close,
        "pct_chg": pct_chg,
        "vol": 100000.0,
        "amount_yi": 5.0,
        "adj_factor": adj_factor,
    }


def _make_bundle(dates: list[str], bars_by_sym: dict[str, dict[str, dict]], auction_by_date: dict | None = None) -> MarketHistoryBundle:
    bars_by_date = {d: [] for d in dates}
    for sym_map in bars_by_sym.values():
        for td, b in sym_map.items():
            if td in bars_by_date:
                bars_by_date[td].append(b)
    return MarketHistoryBundle(
        dates=dates,
        date_to_idx={d: i for i, d in enumerate(dates)},
        bars_by_date=bars_by_date,
        bars_by_sym=bars_by_sym,
        limits_by_date={},
        industry_map={},
        pulse_by_date={d: {"sh_pct": 0.1, "cy_pct": 0.2, "limit_up_cnt": 55, "limit_down_cnt": 3, "seal_rate": 78.0, "max_board": 5, "sentiment_temp": 65} for d in dates},
        lhb_by_date={},
        hot_by_date={},
        auction_by_date=auction_by_date or {},
    )


def test_partial_adj_factor_window_does_not_create_14000pct_cliff() -> None:
    """Reproduces Ping An Bank partial-window adj_factor=1.0 -> 142.0 cliff."""
    dates = ["2026-11-10", "2026-11-11", "2026-11-12"]
    sym = "000001.SZ"
    bars_by_sym = {
        sym: {
            "2026-11-10": _bar("2026-11-10", sym, 12.00, 11.90, pct_chg=0.84, adj_factor=0.0),
            "2026-11-11": _bar("2026-11-11", sym, 12.30, 12.00, pct_chg=2.50, adj_factor=142.0),
            "2026-11-12": _bar("2026-11-12", sym, 12.42, 12.30, pct_chg=0.98, adj_factor=142.0),
        }
    }
    apply_dynamic_qfq_to_bars(bars_by_sym, dates)
    bundle = _make_bundle(dates, bars_by_sym)

    out = compute_pick_outcome(bundle, sym, "2026-11-10", 0.0866)
    assert abs(out["next_close_pct"] - 2.50) < 0.05
    assert abs(bars_by_sym[sym]["2026-11-10"]["close"] - 12.00) < 1e-4


def test_bse_920_bogus_adj_factor_reset_ignored() -> None:
    """Reproduces BSE 920227 adj_factor 1073.15 -> 1.14 reset with no actual ex-rights split."""
    dates = ["2026-10-21", "2026-10-22"]
    sym = "920227.BJ"
    bars_by_sym = {
        sym: {
            "2026-10-21": _bar("2026-10-21", sym, 47.55, 47.00, pct_chg=1.17, adj_factor=1073.1522),
            "2026-10-22": _bar("2026-10-22", sym, 46.65, 47.55, pct_chg=-1.89, adj_factor=1.1441),
        }
    }
    apply_dynamic_qfq_to_bars(bars_by_sym, dates)
    bundle = _make_bundle(dates, bars_by_sym)

    out = compute_pick_outcome(bundle, sym, "2026-10-21", 47.55)
    assert abs(out["next_close_pct"] - (-1.89)) < 0.05


def test_real_two_for_one_split_is_accurately_adjusted() -> None:
    """Real 2-for-1 split (prev_close=10.0 vs yesterday close=20.0) yields exact +5.0% next-day return."""
    dates = ["2026-06-01", "2026-06-02"]
    sym = "600519.SH"
    bars_by_sym = {
        sym: {
            "2026-06-01": _bar("2026-06-01", sym, 20.00, 19.60, pct_chg=2.04, adj_factor=0.0),
            "2026-06-02": _bar("2026-06-02", sym, 10.50, 10.00, pct_chg=5.00, adj_factor=0.0, open_p=10.10, high_p=10.60, low_p=10.05),
        }
    }
    adjusted = apply_dynamic_qfq_to_bars(bars_by_sym, dates)
    assert adjusted == 1
    assert abs(bars_by_sym[sym]["2026-06-01"]["close"] - 10.00) < 1e-4

    bundle = _make_bundle(dates, bars_by_sym)
    # Even if DB stored unadjusted 20.00 entry_close, compute_pick_outcome resolves QFQ 10.00
    out = compute_pick_outcome(bundle, sym, "2026-06-01", 20.00)
    assert abs(out["next_close_pct"] - 5.00) < 0.05
    assert abs(out["next_open_pct"] - 1.00) < 0.05


def test_auction_portfolio_respects_overlapping_capital_without_2x_leverage() -> None:
    """Two consecutive +10% auction days should NOT exceed +10% total return when capped at 100% gross exposure."""
    dates = ["2026-11-10", "2026-11-11", "2026-11-12"]
    sym = "300308.SZ"
    bars_by_sym = {
        sym: {
            "2026-11-10": _bar("2026-11-10", sym, 100.0, 98.0, pct_chg=2.04, open_p=99.0),
            "2026-11-11": _bar("2026-11-11", sym, 108.9, 100.0, pct_chg=8.90, open_p=101.0),
            "2026-11-12": _bar("2026-11-12", sym, 111.1, 108.9, pct_chg=2.02, open_p=109.0),
        }
    }
    bundle = _make_bundle(dates, bars_by_sym)
    picks = [
        {"trade_date": "2026-11-10", "symbol": sym, "rank_idx": 1, "score": 90.0, "grade": "S", "emotion_stage": "ferment", "next_open_pct": 2.0, "next_high_pct": 11.0, "next_close_pct": 10.0, "is_big_noodle": False},
        {"trade_date": "2026-11-11", "symbol": sym, "rank_idx": 1, "score": 90.0, "grade": "S", "emotion_stage": "ferment", "next_open_pct": 2.0, "next_high_pct": 11.0, "next_close_pct": 10.0, "is_big_noodle": False},
    ]
    m = simulate_dual_track_metrics(bundle, picks, max_daily_picks=3, cost_pct=0.0, strategy_id="auction_hunter")
    # Unconstrained with 50% tranche per day: day1 puts 50->55, day2 puts 50->55 => total 110 (+10%), NOT 121 (+21%)
    assert m["is_auction_strategy"] is True
    assert 9.5 <= m["unconstrained_return_pct"] <= 10.5
    assert m["portfolio_return_pct"] < m["unconstrained_return_pct"]


def test_new_ipo_nc_and_st_name_exclusion() -> None:
    assert is_excluded_new_or_st_stock("N联芸") is True
    assert is_excluded_new_or_st_stock("C红四方") is True
    assert is_excluded_new_or_st_stock("*ST步步高") is True
    assert is_excluded_new_or_st_stock("退市龙宇") is True
    assert is_excluded_new_or_st_stock("TCL科技") is False
    assert is_excluded_new_or_st_stock("中信证券") is False
    assert is_excluded_new_or_st_stock("CPO概念") is False
