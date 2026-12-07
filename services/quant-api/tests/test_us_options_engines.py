"""Unit & property tests for US Options Quantitative Engines (M2: F-U2-01..F-U2-03)."""

from __future__ import annotations

import math
from dataclasses import asdict
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.engines import us_options
from app.engines.us_options import (
    GexContractInput,
    OptionFlowEvent,
    OptionTradeInput,
    StrategyLegInput,
    bsm_price_and_greeks,
    compute_gex_structure,
    compute_max_pain,
    compute_safe_vol_oi_ratio,
    detect_flow_from_snapshot_delta,
    detect_flow_from_trades,
    parse_occ_symbol,
    simulate_strategy_payoff,
    solve_implied_volatility,
)


def _assert_all_finite(obj: Any, path: str = "root") -> None:
    if isinstance(obj, float):
        assert math.isfinite(obj), f"Non-finite float at {path}: {obj!r}"
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _assert_all_finite(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for idx, v in enumerate(obj):
            _assert_all_finite(v, f"{path}[{idx}]")


def test_bsm_closed_form_and_put_call_parity() -> None:
    call = bsm_price_and_greeks(spot=100.0, strike=100.0, t_years=1.0, r=0.05, q=0.0, sigma=0.20, option_type="call")
    put = bsm_price_and_greeks(spot=100.0, strike=100.0, t_years=1.0, r=0.05, q=0.0, sigma=0.20, option_type="put")

    assert abs(call.price - 10.45058357) < 1e-6
    assert abs(put.price - 5.57352602) < 1e-6
    assert abs(call.delta - 0.63683065) < 1e-6
    assert abs(call.gamma - 0.01876202) < 1e-6

    for s, k, t, r, q, sig in [
        (100.0, 100.0, 0.5, 0.045, 0.02, 0.25),
        (150.0, 120.0, 1.25, 0.05, 0.03, 0.40),
        (80.0, 110.0, 0.1, 0.03, 0.01, 0.65),
    ]:
        c = bsm_price_and_greeks(s, k, t, r=r, q=q, sigma=sig, option_type="call")
        p = bsm_price_and_greeks(s, k, t, r=r, q=q, sigma=sig, option_type="put")
        lhs = c.price - p.price
        rhs = s * math.exp(-q * t) - k * math.exp(-r * t)
        assert abs(lhs - rhs) < 1e-9
        assert 0.0 <= c.delta <= 1.0
        assert -1.0 <= p.delta <= 0.0
        assert c.gamma >= 0.0 and p.gamma >= 0.0
        assert c.vega >= 0.0 and p.vega >= 0.0


@pytest.mark.parametrize("option_type", ["call", "put"])
def test_bsm_greeks_match_central_finite_differences(option_type: str) -> None:
    s, k, t, r, q, sig = 125.0, 120.0, 0.45, 0.045, 0.018, 0.32
    res = bsm_price_and_greeks(s, k, t, r=r, q=q, sigma=sig, option_type=option_type)

    ds = 1e-4
    dsig = 1e-5
    dt = 1e-5
    dr = 1e-5

    fd_delta = (
        bsm_price_and_greeks(s + ds, k, t, r=r, q=q, sigma=sig, option_type=option_type).price
        - bsm_price_and_greeks(s - ds, k, t, r=r, q=q, sigma=sig, option_type=option_type).price
    ) / (2.0 * ds)
    fd_gamma = (
        bsm_price_and_greeks(s + ds, k, t, r=r, q=q, sigma=sig, option_type=option_type).delta
        - bsm_price_and_greeks(s - ds, k, t, r=r, q=q, sigma=sig, option_type=option_type).delta
    ) / (2.0 * ds)
    fd_vega = (
        bsm_price_and_greeks(s, k, t, r=r, q=q, sigma=sig + dsig, option_type=option_type).price
        - bsm_price_and_greeks(s, k, t, r=r, q=q, sigma=sig - dsig, option_type=option_type).price
    ) / (2.0 * dsig) / 100.0
    fd_theta = -(
        bsm_price_and_greeks(s, k, t + dt, r=r, q=q, sigma=sig, option_type=option_type).price
        - bsm_price_and_greeks(s, k, t - dt, r=r, q=q, sigma=sig, option_type=option_type).price
    ) / (2.0 * dt) / 365.0
    fd_rho = (
        bsm_price_and_greeks(s, k, t, r=r + dr, q=q, sigma=sig, option_type=option_type).price
        - bsm_price_and_greeks(s, k, t, r=r - dr, q=q, sigma=sig, option_type=option_type).price
    ) / (2.0 * dr) / 100.0
    fd_vanna = (
        bsm_price_and_greeks(s, k, t, r=r, q=q, sigma=sig + dsig, option_type=option_type).delta
        - bsm_price_and_greeks(s, k, t, r=r, q=q, sigma=sig - dsig, option_type=option_type).delta
    ) / (2.0 * dsig) / 100.0
    fd_charm = -(
        bsm_price_and_greeks(s, k, t + dt, r=r, q=q, sigma=sig, option_type=option_type).delta
        - bsm_price_and_greeks(s, k, t - dt, r=r, q=q, sigma=sig, option_type=option_type).delta
    ) / (2.0 * dt) / 365.0

    assert abs(res.delta - fd_delta) < 1e-6
    assert abs(res.gamma - fd_gamma) < 1e-6
    assert abs(res.vega - fd_vega) < 1e-6
    assert abs(res.theta - fd_theta) < 1e-6
    assert abs(res.rho - fd_rho) < 1e-6
    assert abs(res.vanna - fd_vanna) < 1e-6
    assert abs(res.charm - fd_charm) < 1e-6


@pytest.mark.parametrize(
    "spot,strike,t_years,true_sigma,opt_type",
    [
        (100.0, 100.0, 30.0 / 365.0, 0.28, "call"),
        (150.0, 80.0, 0.5, 0.45, "call"),
        (80.0, 150.0, 0.5, 0.55, "call"),
        (100.0, 100.0, 1.0 / 365.0, 0.65, "put"),
        (200.0, 210.0, 0.25, 2.80, "put"),
        (100.0, 99.0, 0.25, 0.02, "call"),
    ],
)
def test_iv_solver_roundtrip_and_brent_fallback(
    spot: float,
    strike: float,
    t_years: float,
    true_sigma: float,
    opt_type: str,
) -> None:
    mkt_px = bsm_price_and_greeks(spot, strike, t_years, r=0.045, q=0.01, sigma=true_sigma, option_type=opt_type).price
    solved = solve_implied_volatility(mkt_px, spot, strike, t_years, r=0.045, q=0.01, option_type=opt_type)
    assert solved is not None
    re_px = bsm_price_and_greeks(spot, strike, t_years, r=0.045, q=0.01, sigma=solved, option_type=opt_type).price
    assert abs(re_px - mkt_px) < 1e-5


def test_iv_solver_deep_wing_brent_and_invalid_bounds() -> None:
    # Deep OTM with extreme initial guess triggers Vega guard -> Brent fallback
    true_sig = 0.75
    px = bsm_price_and_greeks(100.0, 220.0, 30.0 / 365.0, r=0.045, q=0.0, sigma=true_sig, option_type="call").price
    solved = solve_implied_volatility(
        px,
        100.0,
        220.0,
        30.0 / 365.0,
        r=0.045,
        q=0.0,
        option_type="call",
        initial_guess=0.01,
    )
    assert solved is not None
    assert abs(solved - true_sig) < 1e-4

    # Arbitrage / degenerate bounds return None cleanly
    assert solve_implied_volatility(5.0, 100.0, 90.0, 0.5, r=0.0, q=0.0, option_type="call") is None
    assert solve_implied_volatility(105.0, 100.0, 90.0, 0.5, r=0.0, q=0.0, option_type="call") is None
    assert solve_implied_volatility(0.0, 100.0, 100.0, 0.5, option_type="call") is None
    assert solve_implied_volatility(5.0, 100.0, 100.0, 0.0, option_type="call") is None
    assert solve_implied_volatility(5.0, -10.0, 100.0, 0.5, option_type="call") is None
    assert solve_implied_volatility(float("nan"), 100.0, 100.0, 0.5, option_type="call") is None


@pytest.mark.parametrize(
    "spot,strike,t_years,sigma",
    [
        (100.0, 100.0, 0.0, 0.30),
        (100.0, 100.0, -0.2, 0.30),
        (100.0, 100.0, 1e-12, 0.30),
        (100.0, 100.0, 0.5, 0.0),
        (100.0, 100.0, 0.5, -0.4),
        (100.0, 100.0, 0.5, 1e-12),
        (0.0, 100.0, 0.5, 0.30),
        (-50.0, 100.0, 0.5, 0.30),
        (100.0, 0.0, 0.5, 0.30),
        (float("nan"), 100.0, 0.5, 0.30),
        (100.0, float("inf"), 0.5, 0.30),
        (100.0, 100.0, float("-inf"), float("nan")),
    ],
)
def test_bsm_singularity_torture_matrix_always_finite(
    spot: float,
    strike: float,
    t_years: float,
    sigma: float,
) -> None:
    for opt in ("call", "put"):
        res = bsm_price_and_greeks(spot, strike, t_years, r=0.045, q=0.01, sigma=sigma, option_type=opt)
        _assert_all_finite(asdict(res))


def test_simulate_strategy_payoff_spread_straddle_short_put_and_iv_crush() -> None:
    grid = [float(x) for x in range(70, 131, 5)]

    # 1. Bull Call Spread: Buy 100C @ 6.0, Sell 110C @ 2.0 (net debit 4.0 -> breakeven 104.0)
    spread = simulate_strategy_payoff(
        [
            StrategyLegInput("call", "BUY", strike=100.0, contracts=1, entry_price=6.0, iv=0.30, dte=30.0),
            {"option_type": "c", "side": "short", "strike": 110.0, "qty": 1, "ref_price": 2.0, "iv": 0.30, "dte": 30.0},
        ],
        spot_grid=grid,
        dte_offset=10.0,
        spot_current=105.0,
    )
    assert spread.max_profit == pytest.approx(600.0, abs=1e-6)
    assert spread.max_loss == pytest.approx(-400.0, abs=1e-6)
    assert spread.breakevens == [pytest.approx(104.0, abs=1e-4)]
    assert spread.net_entry_cost == pytest.approx(400.0, abs=1e-6)
    _assert_all_finite(asdict(spread))

    # 2. Long Straddle: unlimited upside -> max_profit is None, two breakevens
    straddle = simulate_strategy_payoff(
        [
            StrategyLegInput("call", "BUY", strike=100.0, contracts=2, entry_price=4.0, iv=0.35, dte=30.0),
            StrategyLegInput("put", "BUY", strike=100.0, contracts=2, entry_price=3.5, iv=0.35, dte=30.0),
        ],
        spot_grid=[float(x) for x in range(80, 121, 1)],
        iv_shift=-0.15,
        dte_offset=5.0,
        spot_current=100.0,
    )
    assert straddle.max_profit is None
    assert straddle.max_loss == pytest.approx(-1500.0, abs=1e-6)
    assert len(straddle.breakevens) == 2
    assert straddle.breakevens[0] == pytest.approx(92.5, abs=1e-3)
    assert straddle.breakevens[1] == pytest.approx(107.5, abs=1e-3)

    # IV crush lowers T+N P&L vs zero IV shift for positive net Vega straddle
    base_straddle = simulate_strategy_payoff(
        [
            StrategyLegInput("call", "BUY", strike=100.0, contracts=2, entry_price=4.0, iv=0.35, dte=30.0),
            StrategyLegInput("put", "BUY", strike=100.0, contracts=2, entry_price=3.5, iv=0.35, dte=30.0),
        ],
        spot_grid=[100.0],
        iv_shift=0.0,
        dte_offset=5.0,
    )
    crushed = simulate_strategy_payoff(
        [
            StrategyLegInput("call", "BUY", strike=100.0, contracts=2, entry_price=4.0, iv=0.35, dte=30.0),
            StrategyLegInput("put", "BUY", strike=100.0, contracts=2, entry_price=3.5, iv=0.35, dte=30.0),
        ],
        spot_grid=[100.0],
        iv_shift=-0.15,
        dte_offset=5.0,
    )
    assert crushed.tn_pnl[0] < base_straddle.tn_pnl[0]

    # 3. Short Put: left breakpoint 1e-9 yields exact max loss -(K - credit) * 100
    short_put = simulate_strategy_payoff(
        [StrategyLegInput("put", "SELL", strike=100.0, contracts=1, entry_price=3.0, iv=0.30, dte=30.0)],
        spot_grid=[80.0, 100.0, 120.0],
    )
    assert short_put.max_profit == pytest.approx(300.0, abs=1e-6)
    assert short_put.max_loss == pytest.approx(-9700.0, abs=1e-5)

    # 4. Empty legs / empty grid safety
    empty_res = simulate_strategy_payoff([], spot_grid=[100.0])
    assert empty_res.expiration_pnl == [0.0]
    assert simulate_strategy_payoff([], spot_grid=[]).points == []


def test_gex_engine_formula_bsm_fallback_flip_and_max_pain() -> None:
    contracts = [
        GexContractInput(option_type="put", strike=90.0, expiration="2026-12-18", open_interest=1000, gamma=0.02),
        GexContractInput(option_type="C", strike=100.0, expiration="2026-12-18", open_interest=500, gamma=0.03),
        GexContractInput(option_type="P", strike=100.0, expiration="2026-12-18", open_interest=500, gamma=0.03),
        # Missing gamma -> triggers BSM fallback using iv + dte
        {"option_type": "call", "strike": 110.0, "expiration": "2026-12-18", "open_interest": 1200, "gamma": None, "iv": 0.30, "dte": 30},
    ]
    res = compute_gex_structure(spot=100.0, contracts=contracts, as_of_date=date(2026, 11, 18))
    _assert_all_finite(res.model_dump())

    # Exact magnitude check at strike 90: -1000 * 0.02 * 100 * 100^2 * 0.01 = -200,000
    assert res.per_strike[0].put_gex == pytest.approx(-200_000.0, abs=1e-4)
    assert res.per_strike[1].net_gex == pytest.approx(0.0, abs=1e-4)
    assert res.per_strike[2].call_gex > 0.0
    # Zero node at 100 between negative (90) and positive (110) -> zero_gamma_flip == 100.0
    assert res.zero_gamma_flip == pytest.approx(100.0, abs=1e-4)
    assert res.call_wall == 110.0
    assert res.put_wall == 90.0
    assert res.max_pain is not None
    assert "2026-12-18" in res.max_pain_by_expiration

    # Multi-crossing selects flip closest to spot
    multi_cross = [
        {"option_type": "put", "strike": 80.0, "open_interest": 100, "gamma": 0.02},
        {"option_type": "call", "strike": 90.0, "open_interest": 100, "gamma": 0.02},
        {"option_type": "put", "strike": 110.0, "open_interest": 100, "gamma": 0.02},
        {"option_type": "call", "strike": 120.0, "open_interest": 100, "gamma": 0.02},
    ]
    # Crossings at 85.0, 100.0, 115.0 -> spot=112 selects 115.0
    res_multi = compute_gex_structure(spot=112.0, contracts=multi_cross)
    assert res_multi.zero_gamma_flip == pytest.approx(115.0, abs=1e-4)

    # Monotone all-positive GEX -> zero_gamma_flip is None, put_wall is None
    mono = [
        SimpleNamespace(option_type="call", strike=95.0, open_interest=100, gamma=0.02),
        SimpleNamespace(option_type="call", strike=105.0, open_interest=200, gamma=0.02),
    ]
    res_mono = compute_gex_structure(spot=100.0, contracts=mono)
    assert res_mono.zero_gamma_flip is None
    assert res_mono.put_wall is None
    assert res_mono.call_wall == 105.0

    # Max pain explicit tie-breaking: equal pain at 90 and 110 -> picks closest to spot (90 at spot=95)
    tied = {90.0: (0, 100), 110.0: (100, 0)}
    assert compute_max_pain(tied, spot=95.0) == 90.0
    assert compute_max_pain(tied, spot=105.0) == 110.0
    # Equidistant from spot=100 -> lower strike 90.0
    assert compute_max_pain(tied, spot=100.0) == 90.0

    # Empty & spot <= 0 guards
    assert compute_gex_structure(spot=0.0, contracts=contracts).per_strike == []
    assert compute_gex_structure(spot=100.0, contracts=[]).zero_gamma_flip is None


def test_flow_detector_starter_delta_and_advanced_sweeps() -> None:
    # OCC parser checks
    assert parse_occ_symbol("O:NVDA261218C00150000") == ("NVDA", "2026-12-18", "call", 150.0)
    assert parse_occ_symbol("INVALID") is None

    # OI == 0 safe ratio
    assert compute_safe_vol_oi_ratio(0, 0) == 0.0
    assert compute_safe_vol_oi_ratio(250, 0) == 250.0
    assert compute_safe_vol_oi_ratio(300, 200) == 1.5

    # Starter cold-start -> empty (no fake flow)
    cur_snap = [
        {
            "option_symbol": "O:NVDA261218C00150000",
            "last_price": 5.0,
            "bid": 4.9,
            "ask": 5.0,
            "volume": 300,
            "open_interest": 0,
            "iv": 0.45,
        }
    ]
    assert detect_flow_from_snapshot_delta(None, cur_snap) == []
    assert detect_flow_from_snapshot_delta([], cur_snap) == []

    # Starter snapshot delta with OI == 0 & volume reset skipped
    prev_snap = [
        {"option_symbol": "O:NVDA261218C00150000", "volume": 100},
        {"option_symbol": "O:NVDA261218P00130000", "volume": 500},
    ]
    cur_snap_2 = [
        {
            "option_symbol": "O:NVDA261218C00150000",
            "last_price": 5.0,
            "bid": 4.9,
            "ask": 5.0,
            "volume": 250,
            "open_interest": 0,
            "iv": 0.45,
        },
        {
            "option_symbol": "O:NVDA261218P00130000",
            "last_price": 4.0,
            "bid": 3.9,
            "ask": 4.1,
            "volume": 100,  # day-roll reset < prev_vol -> skipped
            "open_interest": 100,
        },
    ]
    delta_events = detect_flow_from_snapshot_delta(prev_snap, cur_snap_2, ts="2026-12-01T15:30:00Z")
    assert len(delta_events) == 1
    ev = delta_events[0]
    assert isinstance(ev, OptionFlowEvent)
    assert len(OptionFlowEvent.model_fields) == 22
    assert ev.aggressor == "SNAPSHOT_DELTA"
    assert ev.flow_tag == "UNUSUAL_VOL"
    assert ev.vol_gt_oi is True
    assert ev.vol_oi_ratio == 250.0
    assert ev.notional_usd == pytest.approx(75_000.0)
    assert ev.side_sentiment == "BULLISH"
    assert ev.is_delayed is True
    _assert_all_finite(ev.model_dump())

    # Advanced trades: multi-exchange sweep + standalone block
    quotes = {"O:SPY261218P00580000": {"bid": 3.00, "ask": 3.10, "open_interest": 500, "iv": 0.22}}
    trades = [
        {"option_symbol": "O:SPY261218P00580000", "price": 3.10, "size": 60, "exchange": "CBOE", "ts": "2026-12-01T15:31:00Z"},
        {"option_symbol": "O:SPY261218P00580000", "price": 3.12, "size": 50, "exchange": "PHLX", "ts": "2026-12-01T15:31:01Z"},
        {"option_symbol": "O:SPY261218P00580000", "price": 3.00, "size": 200, "exchange": "AMEX", "ts": "2026-12-01T15:32:00Z"},
    ]
    live_events = detect_flow_from_trades(trades, quotes_by_symbol=quotes)
    assert len(live_events) == 2
    by_tag = {e.flow_tag: e for e in live_events}
    assert "SWEEP" in by_tag and "BLOCK" in by_tag
    assert by_tag["SWEEP"].aggressor == "BUY_ASK"
    assert by_tag["SWEEP"].side_sentiment == "BEARISH"  # buying Put at Ask
    assert by_tag["SWEEP"].size == 110
    assert by_tag["BLOCK"].aggressor == "SELL_BID"
    assert by_tag["BLOCK"].side_sentiment == "BULLISH"  # selling Put at Bid
    assert detect_flow_from_trades([]) == []


def test_m1_duck_typed_contract_and_chain_interop() -> None:
    prev_chain = SimpleNamespace(
        underlying="NVDA",
        expiration="2026-12-18",
        as_of="2026-12-01T15:15:00Z",
        is_delayed=True,
        calls=[SimpleNamespace(occ_symbol="O:NVDA261218C00150000", underlying="NVDA", expiration="2026-12-18", contract_type="call", strike=150.0, volume=100, open_interest=800)],
        puts=[],
    )
    cur_chain = SimpleNamespace(
        underlying="NVDA",
        expiration="2026-12-18",
        as_of="2026-12-01T15:30:00Z",
        is_delayed=True,
        calls=[SimpleNamespace(occ_symbol="O:NVDA261218C00150000", underlying="NVDA", expiration="2026-12-18", contract_type="call", strike=150.0, bid=4.9, ask=5.0, mid=4.95, last=5.0, volume=950, open_interest=800, implied_volatility=0.45, gamma=0.04)],
        puts=[SimpleNamespace(occ_symbol="O:NVDA261218P00140000", underlying="NVDA", expiration="2026-12-18", contract_type="put", strike=140.0, bid=2.0, ask=2.1, mid=2.05, last=2.05, volume=50, open_interest=600, implied_volatility=0.42, gamma=0.03)],
    )
    flow = detect_flow_from_snapshot_delta(prev_chain, cur_chain)
    assert len(flow) == 1
    assert flow[0].option_symbol == "O:NVDA261218C00150000"
    assert flow[0].ts == "2026-12-01T15:30:00Z"

    gex = compute_gex_structure(spot=148.0, contracts=[*cur_chain.calls, *cur_chain.puts])
    assert gex.call_wall == 150.0
    assert gex.put_wall == 140.0

    # M1 UsLiveEvent-shaped trade prints with integer exchange IDs & timestamp_ms
    live_prints = [
        SimpleNamespace(symbol="O:NVDA261218C00150000", underlying="NVDA", price=5.0, size=60, bid=4.9, ask=5.0, exchange=302, timestamp_ms=1796139060000),
        SimpleNamespace(symbol="O:NVDA261218C00150000", underlying="NVDA", price=5.0, size=50, bid=4.9, ask=5.0, exchange=304, timestamp_ms=1796139061000),
    ]
    live_flow = detect_flow_from_trades(live_prints)
    assert len(live_flow) == 1 and live_flow[0].flow_tag == "SWEEP"


def test_iter2_option_trade_input_quote_enrichment_and_nan_nbbo_fallback() -> None:
    quotes = {
        "O:NVDA261218C00150000": {
            "bid": 3.4,
            "ask": 3.5,
            "volume": 500,
            "open_interest": 1000,
            "iv": 0.45,
        }
    }
    # Omitted optional fields must inherit quote volume/OI/IV/NBBO (not shadow with 0/0.0)
    trade_obj = OptionTradeInput(
        option_symbol="O:NVDA261218C00150000",
        price=3.5,
        size=80,
        exchange="CBOE",
        ts="2026-12-01T15:31:00Z",
    )
    # Notional=28,000 (< block 50,000) and vol=500 <= OI=1000 -> NOT a false UNUSUAL_VOL
    assert detect_flow_from_trades([trade_obj], quotes_by_symbol=quotes) == []

    # When volume > OI in quote, enrichment surfaces quote OI, volume, iv, bid, ask
    quotes_unusual = {
        "O:NVDA261218C00150000": {
            "bid": 3.4,
            "ask": 3.5,
            "volume": 1500,
            "open_interest": 1000,
            "iv": 0.45,
        }
    }
    events = detect_flow_from_trades([trade_obj], quotes_by_symbol=quotes_unusual)
    assert len(events) == 1
    assert events[0].volume == 1500
    assert events[0].open_interest == 1000
    assert events[0].iv == pytest.approx(0.45)
    assert events[0].bid == pytest.approx(3.4)
    assert events[0].ask == pytest.approx(3.5)
    assert events[0].aggressor == "BUY_ASK"
    assert events[0].flow_tag == "UNUSUAL_VOL"

    # Explicit 0 on OptionTradeInput is respected for OI/volume/iv; both omitted -> 0/0.0
    explicit_zero = OptionTradeInput(
        option_symbol="O:NVDA261218C00150000",
        price=3.5,
        size=80,
        open_interest=0,
        volume=0,
        iv=0.0,
        exchange="CBOE",
        ts="2026-12-01T15:31:00Z",
    )
    ev_zero = detect_flow_from_trades([explicit_zero], quotes_by_symbol=quotes)
    assert len(ev_zero) == 1
    assert ev_zero[0].open_interest == 0
    assert ev_zero[0].volume == 80
    assert ev_zero[0].iv == 0.0
    assert detect_flow_from_trades([trade_obj], quotes_by_symbol=None)[0].open_interest == 0

    # NaN bid/ask on trade must fall back to quotes_by_symbol instead of short-circuiting to 0.0
    nan_trade = {
        "option_symbol": "O:NVDA261218C00150000",
        "price": 3.5,
        "size": 120,
        "bid": float("nan"),
        "ask": float("nan"),
        "exchange": "CBOE",
        "ts": "2026-12-01T15:31:00Z",
    }
    ev_nan = detect_flow_from_trades([nan_trade], quotes_by_symbol=quotes)
    assert len(ev_nan) == 1
    assert ev_nan[0].bid == pytest.approx(3.4)
    assert ev_nan[0].ask == pytest.approx(3.5)
    assert ev_nan[0].aggressor == "BUY_ASK"


def test_iter2_tiny_strike_skipped_same_second_ids_and_interleaved_mid_sweep() -> None:
    # Sub-5e-5 positive strike skipped cleanly without pydantic.ValidationError
    tiny_trade = {
        "option_symbol": "O:NVDA261218C00150000",
        "strike": 0.00001,
        "price": 3.5,
        "size": 200,
        "exchange": "CBOE",
        "ts": "2026-12-01T15:31:00Z",
    }
    assert detect_flow_from_trades([tiny_trade]) == []

    prev_snap = [{"option_symbol": "O:NVDA261218C00150000", "volume": 10}]
    cur_tiny_snap = [{"option_symbol": "O:NVDA261218C00150000", "strike": 0.00001, "last_price": 5.0, "volume": 200}]
    assert detect_flow_from_snapshot_delta(prev_snap, cur_tiny_snap) == []

    # Same-second distinct prints produce distinct event_ids
    same_sec_trades = [
        {"option_symbol": "O:NVDA261218C00150000", "price": 5.0, "size": 120, "bid": 4.9, "ask": 5.0, "exchange": "CBOE", "ts": "2026-12-01T15:31:00.100Z"},
        {"option_symbol": "O:NVDA261218C00150000", "price": 5.0, "size": 120, "bid": 4.9, "ask": 5.0, "exchange": "CBOE", "ts": "2026-12-01T15:31:00.600Z"},
    ]
    same_sec_events = detect_flow_from_trades(same_sec_trades, sweep_window_seconds=0.1)
    assert len(same_sec_events) == 2
    assert same_sec_events[0].event_id != same_sec_events[1].event_id

    # Interleaved MID print does NOT split multi-exchange BUY_ASK SWEEP
    interleaved = [
        {"option_symbol": "O:SPY261218C00600000", "price": 4.10, "size": 50, "bid": 4.00, "ask": 4.10, "exchange": "CBOE", "ts": "2026-12-01T15:31:00.000Z"},
        {"option_symbol": "O:SPY261218C00600000", "price": 4.05, "size": 20, "bid": 4.00, "ask": 4.10, "exchange": "ARCA", "ts": "2026-12-01T15:31:00.300Z"},
        {"option_symbol": "O:SPY261218C00600000", "price": 4.10, "size": 40, "bid": 4.00, "ask": 4.10, "exchange": "PHLX", "ts": "2026-12-01T15:31:00.600Z"},
    ]
    sweep_events = detect_flow_from_trades(interleaved)
    assert len(sweep_events) == 1
    assert sweep_events[0].flow_tag == "SWEEP"
    assert sweep_events[0].aggressor == "BUY_ASK"
    assert sweep_events[0].size == 90


def test_iter2_bsm_extreme_underflow_deep_wing_iv_and_gex_zero_plateau() -> None:
    # Extreme spot/strike ratio underflow evaluates cleanly without ValueError
    for s, k in [(1e-200, 1e200), (1e200, 1e-200)]:
        for opt in ("call", "put"):
            res = bsm_price_and_greeks(spot=s, strike=k, t_years=1.0, sigma=0.3, option_type=opt)
            _assert_all_finite(asdict(res))

    # Sub-1e-6 deep-wing IV recovery must not exit prematurely at initial guess 0.05
    true_iv = 0.90
    wing_px = bsm_price_and_greeks(100.0, 150.0, 3.0 / 365.0, r=0.045, q=0.0, sigma=true_iv, option_type="call").price
    assert wing_px < 1e-6
    recovered = solve_implied_volatility(wing_px, 100.0, 150.0, 3.0 / 365.0, r=0.045, q=0.0, option_type="call")
    assert recovered is not None
    assert abs(recovered - true_iv) < 1e-4

    # Double exact-zero net_gex plateau between opposite-sign strikes emits midpoint
    plateau_contracts = [
        GexContractInput(option_type="put", strike=95.0, open_interest=100, gamma=0.02),
        GexContractInput(option_type="call", strike=100.0, open_interest=100, gamma=0.02),
        GexContractInput(option_type="put", strike=100.0, open_interest=100, gamma=0.02),
        GexContractInput(option_type="call", strike=105.0, open_interest=100, gamma=0.02),
        GexContractInput(option_type="put", strike=105.0, open_interest=100, gamma=0.02),
        GexContractInput(option_type="call", strike=110.0, open_interest=100, gamma=0.02),
    ]
    gex_plateau = compute_gex_structure(spot=102.0, contracts=plateau_contracts)
    assert gex_plateau.zero_gamma_flip == pytest.approx(102.5, abs=1e-4)

    # Same-sign flanks around exact-zero plateau must NOT emit a false flip
    same_sign_plateau = [
        GexContractInput(option_type="call", strike=95.0, open_interest=100, gamma=0.02),
        GexContractInput(option_type="call", strike=100.0, open_interest=100, gamma=0.02),
        GexContractInput(option_type="put", strike=100.0, open_interest=100, gamma=0.02),
        GexContractInput(option_type="call", strike=105.0, open_interest=100, gamma=0.02),
        GexContractInput(option_type="put", strike=105.0, open_interest=100, gamma=0.02),
        GexContractInput(option_type="call", strike=110.0, open_interest=100, gamma=0.02),
    ]
    assert compute_gex_structure(spot=102.0, contracts=same_sign_plateau).zero_gamma_flip is None


def test_package_exports_and_500_line_limit() -> None:
    assert hasattr(us_options, "bsm_price_and_greeks")
    assert hasattr(us_options, "compute_gex_structure")
    assert hasattr(us_options, "detect_flow_from_trades")

    pkg_dir = Path(__file__).resolve().parents[1] / "app" / "engines" / "us_options"
    for fname in ("pricing_bsm.py", "gex_engine.py", "flow_detector.py"):
        lines = (pkg_dir / fname).read_text(encoding="utf-8").splitlines()
        assert len(lines) < 500, f"{fname} exceeds 500 lines ({len(lines)})"
