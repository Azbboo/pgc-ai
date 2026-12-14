"""Tier 1 Feature Coverage Tests — Phase U2 & U4 Copilot (F-U2-01..F-U2-05, F-U4-01, 30 tests)."""

from __future__ import annotations

import json
import math
import os
from typing import Any, Self

import pytest

from helpers.auth_helpers import register_trader
from helpers.contract_helpers import (
    assert_contract_paths_present,
    assert_no_nan_inf,
    load_fixture,
    scan_forbidden_terms,
    validate_occ_symbol,
)
from helpers.server_harness import get_ws_us_options_url


def _get(obj: Any, *names: str) -> Any:
    if isinstance(obj, dict):
        for n in names:
            if n in obj:
                return obj[n]
    for n in names:
        if hasattr(obj, n):
            return getattr(obj, n)
    raise KeyError(f"Missing {names} on {obj!r}")


# =============================================================================
# F-U2-01: pricing_bsm.py (5 tests)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-01")
def test_t1_f_u2_01_01_bsm_known_atm_call() -> None:
    """T1-F-U2-01-01: Known ATM Call (S=100, K=100, T=0.5, r=0.05, q=0, sigma=0.20)."""
    from app.engines.us_options.pricing_bsm import bsm_price_and_greeks

    res = bsm_price_and_greeks(spot=100.0, strike=100.0, t_years=0.5, r=0.05, q=0.0, sigma=0.20, option_type="call")
    price = float(_get(res, "price"))
    delta = float(_get(res, "delta"))
    gamma = float(_get(res, "gamma"))
    theta = float(_get(res, "theta"))
    vega = float(_get(res, "vega"))

    assert price == pytest.approx(6.8887, abs=0.02)
    assert 0.55 <= delta <= 0.62
    assert gamma > 0
    assert theta < 0
    assert vega > 0
    assert_no_nan_inf(res, "bsm_atm_call")


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-01")
def test_t1_f_u2_01_02_put_call_parity() -> None:
    """T1-F-U2-01-02: Put-Call Parity holds for prices, deltas, and gammas."""
    from app.engines.us_options.pricing_bsm import bsm_price_and_greeks

    s, k, t, r, q, sigma = 145.0, 150.0, 0.25, 0.045, 0.01, 0.42
    call = bsm_price_and_greeks(spot=s, strike=k, t_years=t, r=r, q=q, sigma=sigma, option_type="call")
    put = bsm_price_and_greeks(spot=s, strike=k, t_years=t, r=r, q=q, sigma=sigma, option_type="put")

    lhs = float(_get(call, "price")) - float(_get(put, "price"))
    rhs = s * math.exp(-q * t) - k * math.exp(-r * t)
    assert abs(lhs - rhs) < 1e-6
    assert abs((float(_get(call, "delta")) - float(_get(put, "delta"))) - math.exp(-q * t)) < 1e-6
    assert abs(float(_get(call, "gamma")) - float(_get(put, "gamma"))) < 1e-6


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-01")
def test_t1_f_u2_01_03_iv_solver_roundtrip() -> None:
    """T1-F-U2-01-03: IV solver recovers sigma=0.35 within 1e-4 across ITM/ATM/OTM Calls & Puts."""
    from app.engines.us_options.pricing_bsm import (
        bsm_price_and_greeks,
        solve_implied_volatility,
    )

    target_iv = 0.35
    for strike in (85.0, 100.0, 115.0):
        for opt_type in ("call", "put"):
            theo = bsm_price_and_greeks(
                spot=100.0, strike=strike, t_years=0.25, r=0.04, q=0.0, sigma=target_iv, option_type=opt_type
            )
            solved = solve_implied_volatility(
                market_price=float(_get(theo, "price")),
                spot=100.0,
                strike=strike,
                t_years=0.25,
                r=0.04,
                q=0.0,
                option_type=opt_type,
            )
            assert solved is not None
            assert float(solved) == pytest.approx(target_iv, abs=1e-4)


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-01")
def test_t1_f_u2_01_04_bull_call_spread_payoff_sim() -> None:
    """T1-F-U2-01-04: Bull Call Spread (+1 100C, -1 110C) caps payoff cleanly."""
    from app.engines.us_options.pricing_bsm import simulate_strategy_payoff

    legs = [
        {"option_type": "call", "side": "BUY", "strike": 100.0, "dte": 30.0, "iv": 0.30, "contracts": 1, "entry_price": 4.2},
        {"option_type": "call", "side": "SELL", "strike": 110.0, "dte": 30.0, "iv": 0.30, "contracts": 1, "entry_price": 1.2},
    ]
    spot_grid = [80.0, 95.0, 100.0, 105.0, 110.0, 125.0]
    sim = simulate_strategy_payoff(legs=legs, spot_grid=spot_grid, iv_shift=0.0, dte_offset=15, r=0.045)
    exp_payoff = sim.expiration_pnl
    tn_payoff = sim.tn_pnl
    assert len(exp_payoff) == len(spot_grid)
    assert len(tn_payoff) == len(spot_grid)
    # Net debit = 3.0 -> max loss = -300, max gain = +700
    assert float(exp_payoff[0]) == pytest.approx(-300.0, abs=1e-4)
    assert float(exp_payoff[-1]) == pytest.approx(700.0, abs=1e-4)
    assert float(exp_payoff[0]) <= float(tn_payoff[1]) <= float(exp_payoff[-1])
    assert sim.net_greeks.net_delta > 0.0
    assert_no_nan_inf(sim, "bull_call_spread")


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-01")
def test_t1_f_u2_01_05_iv_crush_straddle_sim() -> None:
    """T1-F-U2-01-05: Long Straddle with iv_shift=-0.20 shows lower T+N PnL than iv_shift=0.0."""
    from app.engines.us_options.pricing_bsm import simulate_strategy_payoff

    legs = [
        {"option_type": "call", "side": "BUY", "strike": 100.0, "dte": 30.0, "iv": 0.50, "contracts": 1, "entry_price": 5.8},
        {"option_type": "put", "side": "BUY", "strike": 100.0, "dte": 30.0, "iv": 0.50, "contracts": 1, "entry_price": 5.5},
    ]
    grid = [95.0, 100.0, 105.0]
    base_sim = simulate_strategy_payoff(legs=legs, spot_grid=grid, iv_shift=0.0, dte_offset=5, r=0.045)
    crush_sim = simulate_strategy_payoff(legs=legs, spot_grid=grid, iv_shift=-0.20, dte_offset=5, r=0.045)
    base_tn = base_sim.tn_pnl
    crush_tn = crush_sim.tn_pnl
    for b, c in zip(base_tn, crush_tn, strict=True):
        assert float(c) < float(b)


# =============================================================================
# F-U2-02: gex_engine.py (5 tests)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-02")
def test_t1_f_u2_02_01_gex_walls_and_sign_convention() -> None:
    """T1-F-U2-02-01: Put wall at 95 (net_gex < 0) and Call wall at 105 (net_gex > 0)."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    contracts = [
        {"strike": 95.0, "option_type": "put", "open_interest": 10000, "gamma": 0.03, "expiration": "2026-12-18"},
        {"strike": 95.0, "option_type": "call", "open_interest": 500, "gamma": 0.03, "expiration": "2026-12-18"},
        {"strike": 105.0, "option_type": "call", "open_interest": 12000, "gamma": 0.03, "expiration": "2026-12-18"},
        {"strike": 105.0, "option_type": "put", "open_interest": 400, "gamma": 0.03, "expiration": "2026-12-18"},
    ]
    res = compute_gex_structure(spot=100.0, contracts=contracts)
    assert float(_get(res, "put_wall")) == 95.0
    assert float(_get(res, "call_wall")) == 105.0
    by_strike = {float(_get(row, "strike")): row for row in _get(res, "per_strike")}
    assert float(_get(by_strike[95.0], "net_gex")) < 0
    assert float(_get(by_strike[105.0], "net_gex")) > 0
    assert_no_nan_inf(res, "gex_walls")


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-02")
def test_t1_f_u2_02_02_zero_gamma_flip_interpolation() -> None:
    """T1-F-U2-02-02: Symmetric -GEX at 95 and +GEX at 105 interpolates zero_gamma_flip=100.0."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    contracts = [
        {"strike": 95.0, "option_type": "put", "open_interest": 1000, "gamma": 0.02, "expiration": "2026-12-18"},
        {"strike": 105.0, "option_type": "call", "open_interest": 1000, "gamma": 0.02, "expiration": "2026-12-18"},
    ]
    res = compute_gex_structure(spot=100.0, contracts=contracts)
    assert float(_get(res, "zero_gamma_flip")) == pytest.approx(100.0, abs=1e-6)


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-02")
def test_t1_f_u2_02_03_max_pain_minimization() -> None:
    """T1-F-U2-02-03: Max Pain selects strike minimizing total Call + Put intrinsic payout."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    contracts = [
        {"strike": 90.0, "option_type": "call", "open_interest": 100, "gamma": 0.02, "expiration": "2026-12-18"},
        {"strike": 100.0, "option_type": "call", "open_interest": 5000, "gamma": 0.04, "expiration": "2026-12-18"},
        {"strike": 100.0, "option_type": "put", "open_interest": 5000, "gamma": 0.04, "expiration": "2026-12-18"},
        {"strike": 110.0, "option_type": "put", "open_interest": 100, "gamma": 0.02, "expiration": "2026-12-18"},
    ]
    res = compute_gex_structure(spot=100.0, contracts=contracts)
    assert float(_get(res, "max_pain")) == pytest.approx(100.0, abs=1e-6)


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-02")
def test_t1_f_u2_02_04_expiration_filter_isolates_expiration() -> None:
    """T1-F-U2-02-04: expiration_filter isolates GEX calculations to matching expiration only."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    contracts = [
        {"strike": 140.0, "option_type": "put", "open_interest": 5000, "gamma": 0.03, "expiration": "2026-12-18"},
        {"strike": 150.0, "option_type": "call", "open_interest": 8000, "gamma": 0.03, "expiration": "2026-12-18"},
        {"strike": 180.0, "option_type": "call", "open_interest": 99000, "gamma": 0.05, "expiration": "2027-01-15"},
    ]
    res = compute_gex_structure(spot=145.0, contracts=contracts, expiration_filter="2026-12-18")
    assert float(_get(res, "call_wall")) == 150.0
    strikes = [float(_get(r, "strike")) for r in _get(res, "per_strike")]
    assert 180.0 not in strikes


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-02")
def test_t1_f_u2_02_05_fallback_gamma_from_bsm() -> None:
    """T1-F-U2-02-05: Missing/zero gamma with valid IV and T falls back to BSM gamma."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    contracts = [
        {"strike": 140.0, "option_type": "put", "open_interest": 2000, "gamma": None, "iv": 0.45, "t_years": 0.05, "expiration": "2026-12-18"},
        {"strike": 150.0, "option_type": "call", "open_interest": 3000, "gamma": 0.0, "iv": 0.45, "t_years": 0.05, "expiration": "2026-12-18"},
    ]
    res = compute_gex_structure(spot=145.0, contracts=contracts)
    assert abs(float(_get(res, "total_net_gex"))) > 0
    assert_no_nan_inf(res, "fallback_gamma_gex")


# =============================================================================
# F-U2-03: flow_detector.py (5 tests)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-03")
def test_t1_f_u2_03_01_starter_snapshot_delta_vol_gt_oi() -> None:
    """T1-F-U2-03-01: Starter snapshot delta emits OptionFlowEvent with notional_usd=600k & vol_gt_oi=True."""
    from app.engines.us_options.flow_detector import detect_flow_from_snapshot_delta

    prev_chain = [
        {
            "option_symbol": "O:NVDA261218C00150000",
            "underlying": "NVDA",
            "expiration": "2026-12-18",
            "strike": 150.0,
            "option_type": "call",
            "mid": 4.0,
            "volume": 100,
            "open_interest": 500,
            "dte": 17,
        }
    ]
    cur_chain = [
        {
            "option_symbol": "O:NVDA261218C00150000",
            "underlying": "NVDA",
            "expiration": "2026-12-18",
            "strike": 150.0,
            "option_type": "call",
            "mid": 4.0,
            "volume": 1600,
            "open_interest": 500,
            "dte": 17,
        }
    ]
    events = detect_flow_from_snapshot_delta(prev_chain=prev_chain, cur_chain=cur_chain, min_notional_usd=50000.0)
    assert len(events) == 1
    ev = events[0]
    assert float(ev.notional_usd) == pytest.approx(600000.0, abs=1e-2)
    assert ev.vol_gt_oi is True
    assert ev.aggressor == "SNAPSHOT_DELTA"
    assert ev.flow_tag == "UNUSUAL_VOL"


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-03")
def test_t1_f_u2_03_02_advanced_call_at_ask_bullish_block() -> None:
    """T1-F-U2-03-02: Call bought at Ask (size=500, price=5.20) -> BUY_ASK, BULLISH, BLOCK."""
    from app.engines.us_options.flow_detector import detect_flow_from_trades

    ws_fx = load_fixture("massive_advanced_ws_events.json")
    assert isinstance(ws_fx, dict)
    nvda_trade = [e for e in ws_fx["events"] if e.get("sym") == "O:NVDA261218C00150000"]
    events = detect_flow_from_trades(nvda_trade, min_notional_usd=50000.0)
    assert len(events) == 1
    ev = events[0]
    assert ev.aggressor == "BUY_ASK"
    assert ev.side_sentiment == "BULLISH"
    assert ev.flow_tag == "BLOCK"


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-03")
def test_t1_f_u2_03_03_advanced_put_sweep_aggregation() -> None:
    """T1-F-U2-03-03: Put bought at Ask across 3 exchanges aggregates into 1 BEARISH SWEEP."""
    from app.engines.us_options.flow_detector import detect_flow_from_trades

    ws_fx = load_fixture("massive_advanced_ws_events.json")
    assert isinstance(ws_fx, dict)
    spy_trades = [e for e in ws_fx["events"] if e.get("sym") == "O:SPY261218P00590000"]
    events = detect_flow_from_trades(spy_trades, min_notional_usd=50000.0)
    assert len(events) == 1
    ev = events[0]
    assert ev.flow_tag == "SWEEP"
    assert ev.side_sentiment == "BEARISH"
    assert ev.size == 900
    assert float(ev.notional_usd) == pytest.approx(900 * 4.40 * 100, abs=1.0)


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-03")
def test_t1_f_u2_03_04_bid_side_aggressor_sentiment() -> None:
    """T1-F-U2-03-04: Call sold at Bid -> BEARISH; Put sold at Bid -> BULLISH."""
    from app.engines.us_options.flow_detector import detect_flow_from_trades

    ws_fx = load_fixture("massive_advanced_ws_events.json")
    assert isinstance(ws_fx, dict)
    bid_trades = [
        e
        for e in ws_fx["events"]
        if e.get("sym") in ("O:TSLA261218C00360000", "O:AAPL261218P00230000")
    ]
    events = detect_flow_from_trades(bid_trades, min_notional_usd=50000.0)
    by_sym = {ev.option_symbol: ev for ev in events}
    assert by_sym["O:TSLA261218C00360000"].side_sentiment == "BEARISH"
    assert by_sym["O:TSLA261218C00360000"].aggressor == "SELL_BID"
    assert by_sym["O:AAPL261218P00230000"].side_sentiment == "BULLISH"
    assert by_sym["O:AAPL261218P00230000"].aggressor == "SELL_BID"


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-03")
def test_t1_f_u2_03_05_flow_filters_subset_accurately() -> None:
    """T1-F-U2-03-05: Threshold min_notional_usd and OptionFlowEvent attribute filtering subset accurately."""
    from app.engines.us_options.flow_detector import detect_flow_from_trades

    ws_fx = load_fixture("massive_advanced_ws_events.json")
    assert isinstance(ws_fx, dict)
    trades = [e for e in ws_fx["events"] if e.get("ev") == "T"]
    all_events = detect_flow_from_trades(trades, min_notional_usd=10000.0)
    high_notional = detect_flow_from_trades(trades, min_notional_usd=200000.0)
    assert len(all_events) > len(high_notional) >= 1

    filtered = [
        ev
        for ev in high_notional
        if ev.side_sentiment == "BULLISH" and 1 <= ev.dte <= 30 and ev.vol_gt_oi
    ]
    assert len(filtered) >= 1
    for ev in filtered:
        assert float(ev.notional_usd) >= 200000.0
        assert ev.side_sentiment == "BULLISH"
        assert ev.vol_gt_oi is True


# =============================================================================
# F-U2-04: /api/v1/us/*, Rules & api-contract (5 tests)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-04")
def test_t1_f_u2_04_01_public_us_market_endpoints_200(e2e_api_client: Any) -> None:
    """T1-F-U2-04-01: Public US GET endpoints return 200 with valid schemas and zero NaN."""
    exps_resp = e2e_api_client.get("/api/v1/us/options/NVDA/expirations")
    assert exps_resp.status_code == 200, exps_resp.text
    exps_data = exps_resp.json()
    exp_list = exps_data if isinstance(exps_data, list) else exps_data.get("expirations", exps_data.get("items", []))
    assert len(exp_list) >= 1
    first_exp = exp_list[0]["expiration"]

    for path in (
        "/api/v1/us/quotes/NVDA?period=day",
        f"/api/v1/us/options/NVDA/chain?expiration={first_exp}",
        f"/api/v1/us/options/NVDA/structure?expiration={first_exp}",
        "/api/v1/us/flow",
    ):
        resp = e2e_api_client.get(path)
        assert resp.status_code == 200, f"{path} failed: {resp.status_code} {resp.text}"
        assert_no_nan_inf(resp.json(), path)


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-04")
def test_t1_f_u2_04_02_lab_simulate_vertical_spread_200(e2e_api_client: Any) -> None:
    """T1-F-U2-04-02: POST /api/v1/us/lab/simulate evaluates a 2-leg vertical spread."""
    payload = {
        "underlying": "NVDA",
        "spot_price": 145.0,
        "iv_shift": 0.0,
        "dte_offset": 0,
        "legs": [
            {
                "occ_symbol": "O:NVDA261218C00145000",
                "option_type": "call",
                "side": "BUY",
                "strike": 145.0,
                "expiration": "2026-12-18",
                "quantity": 1,
                "entry_price": 5.42,
                "iv": 0.44,
                "dte": 17,
            },
            {
                "occ_symbol": "O:NVDA261218C00155000",
                "option_type": "call",
                "side": "SELL",
                "strike": 155.0,
                "expiration": "2026-12-18",
                "quantity": 1,
                "entry_price": 1.92,
                "iv": 0.46,
                "dte": 17,
            },
        ],
    }
    resp = e2e_api_client.post("/api/v1/us/lab/simulate", json=payload)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    for field in ("spot_grid", "expiration_payoff", "t_plus_n_payoff", "aggregate_greeks", "breakevens"):
        assert field in body, f"Missing {field} in simulate response"
    assert len(body["spot_grid"]) == len(body["expiration_payoff"]) > 5
    assert_no_nan_inf(body, "lab_simulate")


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-04")
def test_t1_f_u2_04_03_strategies_crud_and_user_isolation(e2e_api_client: Any) -> None:
    """T1-F-U2-04-03: Authenticated trader POST/GET/DELETE /api/v1/us/strategies works."""
    trader = register_trader(e2e_api_client)
    create_resp = e2e_api_client.post(
        "/api/v1/us/strategies",
        json={
            "underlying": "NVDA",
            "strategy_name": "E2E牛市看涨价差",
            "strategy_type": "BULL_CALL_SPREAD",
            "legs": [
                {"occ_symbol": "O:NVDA261218C00145000", "side": "BUY", "quantity": 1, "entry_price": 5.42},
                {"occ_symbol": "O:NVDA261218C00155000", "side": "SELL", "quantity": 1, "entry_price": 1.92},
            ],
            "notes": "E2E test strategy",
        },
        headers=trader["headers"],
    )
    assert create_resp.status_code in (200, 201), create_resp.text
    created = create_resp.json()
    sid = created.get("strategy_id") or created.get("item", {}).get("strategy_id")
    assert sid

    list_resp = e2e_api_client.get("/api/v1/us/strategies", headers=trader["headers"])
    assert list_resp.status_code == 200
    items = list_resp.json() if isinstance(list_resp.json(), list) else list_resp.json().get("items", [])
    assert any(it["strategy_id"] == sid for it in items)

    del_resp = e2e_api_client.delete(f"/api/v1/us/strategies/{sid}", headers=trader["headers"])
    assert del_resp.status_code == 200


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-04")
def test_t1_f_u2_04_04_option_monitor_rules_crud(e2e_api_client: Any) -> None:
    """T1-F-U2-04-04: CRUD /api/v1/us/monitor/rules supports OCC option and GEX wall rules."""
    trader = register_trader(e2e_api_client)
    r1 = e2e_api_client.post(
        "/api/v1/us/monitor/rules",
        json={
            "symbol": "O:NVDA261218C00150000",
            "underlying_symbol": "NVDA",
            "asset_class": "OPTION",
            "rule_type": "OPTION_PRICE_ABOVE",
            "threshold": 5.5,
            "note": "突破权利金目标",
        },
        headers=trader["headers"],
    )
    assert r1.status_code in (200, 201), r1.text
    rule_id = r1.json().get("rule_id") or r1.json().get("item", {}).get("rule_id")
    assert rule_id

    r2 = e2e_api_client.post(
        "/api/v1/us/monitor/rules",
        json={
            "symbol": "NVDA",
            "underlying_symbol": "NVDA",
            "asset_class": "EQUITY",
            "rule_type": "GEX_WALL_TOUCH",
            "threshold": 155.0,
            "note": "触及Call Wall",
        },
        headers=trader["headers"],
    )
    assert r2.status_code in (200, 201), r2.text

    patch = e2e_api_client.patch(
        f"/api/v1/us/monitor/rules/{rule_id}",
        json={"enabled": False},
        headers=trader["headers"],
    )
    assert patch.status_code == 200
    delete = e2e_api_client.delete(f"/api/v1/us/monitor/rules/{rule_id}", headers=trader["headers"])
    assert delete.status_code == 200


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-04")
def test_t1_f_u2_04_05_openapi_contract_and_packages_sync(e2e_api_client: Any) -> None:
    """T1-F-U2-04-05: /api/v1/us/* paths appear in live OpenAPI and packages/api-contract."""
    expected_paths = [
        "/api/v1/us/universe",
        "/api/v1/us/quotes/{symbol}",
        "/api/v1/us/options/{underlying}/expirations",
        "/api/v1/us/options/{underlying}/chain",
        "/api/v1/us/options/{underlying}/structure",
        "/api/v1/us/flow",
        "/api/v1/us/lab/simulate",
        "/api/v1/us/strategies",
        "/api/v1/us/positions",
        "/api/v1/us/monitor/rules",
        "/api/v1/us/copilot/analyze",
        "/api/v1/us/copilot/strategy-draft",
    ]
    live_openapi = e2e_api_client.get("/openapi.json").json()
    for p in expected_paths:
        assert p in live_openapi.get("paths", {}), f"Missing {p} in live OpenAPI"
    assert_contract_paths_present(expected_paths)


# =============================================================================
# F-U2-05: /ws/us/options WebSocket Gateway (5 tests)
# =============================================================================


class _AsgiWsSessionAdapter:
    """Adapt Starlette WebSocketTestSession to the .recv()/.send() context-manager interface."""

    def __init__(self, session_cm: Any) -> None:
        self._session_cm = session_cm
        self._ws: Any = None

    def __enter__(self) -> Self:
        self._ws = self._session_cm.__enter__()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> Any:
        return self._session_cm.__exit__(exc_type, exc, tb)

    def recv(self) -> str:
        return str(self._ws.receive_text())

    def send(self, data: str) -> None:
        self._ws.send_text(data)


def _ws_connect_sync(
    e2e_api_client: Any,
    token: str | None = None,
    *,
    force_asgi: bool = False,
) -> Any:
    live_api = os.environ.get("PGC_E2E_API_URL", "").strip()
    if live_api and not force_asgi:
        import websockets.sync.client as ws_sync

        return ws_sync.connect(get_ws_us_options_url(live_api, token=token))
    path = "/ws/us/options" + (f"?token={token}" if token else "")
    return _AsgiWsSessionAdapter(e2e_api_client.websocket_connect(path))


def _recv_until_type(ws: Any, expected_type: str, *, max_frames: int = 10, timeout_s: float = 10.0) -> dict[str, Any]:
    """Read WS frames until expected_type arrives, skipping heartbeat frames within a bounded loop."""
    import time

    deadline = time.monotonic() + timeout_s
    last_msg: dict[str, Any] = {}
    for _ in range(max_frames):
        if time.monotonic() > deadline:
            break
        raw = ws.recv()
        msg = json.loads(raw) if isinstance(raw, str) else raw
        last_msg = msg
        if msg.get("type") == expected_type:
            return msg
        if msg.get("type") != "heartbeat":
            return msg
    return last_msg


def _open_pubsub_ws_scope(e2e_api_client: Any) -> Any:
    """Yield (api_client, redis_runtime, force_asgi) sharing the WS pub/sub broker."""
    from contextlib import contextmanager

    @contextmanager
    def _scope() -> Any:
        live_api = os.environ.get("PGC_E2E_API_URL", "").strip()
        e2e_redis_url = os.environ.get("PGC_E2E_REDIS_URL", "").strip()
        if live_api and e2e_redis_url:
            from app.infra.redis_client import RedisRuntime

            yield e2e_api_client, RedisRuntime(e2e_redis_url), False
            return

        if live_api:
            from app.infra.redis_client import get_redis_runtime
            from app.main import create_app
            from fastapi.testclient import TestClient

            from conftest import _clear_app_caches

            _clear_app_caches()
            app = create_app()
            try:
                with TestClient(app) as local_client:
                    yield local_client, get_redis_runtime(), True
            finally:
                _clear_app_caches()
            return

        from app.infra.redis_client import get_redis_runtime

        yield e2e_api_client, get_redis_runtime(), True

    return _scope()


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-05")
def test_t1_f_u2_05_01_ws_guest_receives_session_status(e2e_api_client: Any) -> None:
    """T1-F-U2-05-01: Guest WS connection immediately receives session_status with synthetic_ticks=False."""
    with _ws_connect_sync(e2e_api_client) as ws:
        raw = ws.recv()
        msg = json.loads(raw) if isinstance(raw, str) else raw
        assert msg["type"] == "session_status"
        assert msg["synthetic_ticks"] is False
        assert "is_delayed" in msg and "delay_minutes" in msg
        assert isinstance(msg.get("session"), dict)


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-05")
def test_t1_f_u2_05_02_ws_receives_us_tick_from_pubsub(e2e_api_client: Any) -> None:
    """T1-F-U2-05-02: Publishing us_tick to pgc:us:ticks delivers frame over /ws/us/options."""
    with (
        _open_pubsub_ws_scope(e2e_api_client) as (client, rt, force_asgi),
        _ws_connect_sync(client, force_asgi=force_asgi) as ws,
    ):
        _ = json.loads(ws.recv())  # session_status
        rt.publish_event(
            {
                "type": "us_tick",
                "synthetic_ticks": False,
                "is_delayed": True,
                "delay_minutes": 15,
                "payload": {"symbol": "SPY", "price": 598.42},
            },
            channel="pgc:us:ticks",
        )
        msg = _recv_until_type(ws, "us_tick")
        assert msg["type"] == "us_tick"
        assert msg["synthetic_ticks"] is False
        assert msg["payload"]["symbol"] == "SPY"


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-05")
def test_t1_f_u2_05_03_ws_receives_us_flow_from_pubsub(e2e_api_client: Any) -> None:
    """T1-F-U2-05-03: Publishing us_flow to pgc:us:flow delivers OptionFlowEvent over WS."""
    with (
        _open_pubsub_ws_scope(e2e_api_client) as (client, rt, force_asgi),
        _ws_connect_sync(client, force_asgi=force_asgi) as ws,
    ):
        _ = json.loads(ws.recv())
        rt.publish_event(
            {
                "type": "us_flow",
                "synthetic_ticks": False,
                "is_delayed": True,
                "delay_minutes": 15,
                "payload": {"occ_symbol": "O:NVDA261218C00150000", "notional": 600000.0},
            },
            channel="pgc:us:flow",
        )
        msg = _recv_until_type(ws, "us_flow")
        assert msg["type"] == "us_flow"
        assert msg["payload"]["occ_symbol"] == "O:NVDA261218C00150000"


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-05")
def test_t1_f_u2_05_04_ws_authenticated_user_receives_rule_alert(e2e_api_client: Any) -> None:
    """T1-F-U2-05-04: Authenticated User A receives target_user_id-scoped rule_triggered alert."""
    with _open_pubsub_ws_scope(e2e_api_client) as (client, rt, force_asgi):
        trader = register_trader(client)
        uid = trader["user"]["user_id"]
        with _ws_connect_sync(client, token=trader["access_token"], force_asgi=force_asgi) as ws:
            _ = json.loads(ws.recv())
            rt.publish_event(
                {
                    "type": "rule_triggered",
                    "target_user_id": uid,
                    "synthetic_ticks": False,
                    "payload": {"rule_id": "r_test_1", "symbol": "O:NVDA261218C00150000", "message": "触发告警"},
                },
                channel="pgc:us:alerts",
            )
            msg = _recv_until_type(ws, "rule_triggered")
            assert msg["type"] == "rule_triggered"
            assert "target_user_id" not in msg
            assert msg["payload"]["rule_id"] == "r_test_1"


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U2-05")
def test_t1_f_u2_05_05_ws_ping_pong_heartbeat(e2e_api_client: Any) -> None:
    """T1-F-U2-05-05: Sending ping JSON over /ws/us/options returns pong or heartbeat."""
    with _ws_connect_sync(e2e_api_client) as ws:
        _ = json.loads(ws.recv())
        ws.send(json.dumps({"type": "ping"}))
        raw = ws.recv()
        msg = json.loads(raw) if isinstance(raw, str) else raw
        assert msg["type"] in ("pong", "heartbeat")
        assert msg.get("synthetic_ticks", False) is False


# =============================================================================
# F-U4-01: US Options Copilot & OptionStrategyDraft (5 tests)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U4-01")
def test_t1_f_u4_01_01_copilot_analyze_references_context(e2e_api_client: Any) -> None:
    """T1-F-U4-01-01: POST /api/v1/us/copilot/analyze returns structural diagnosis with NVDA context."""
    resp = e2e_api_client.post(
        "/api/v1/us/copilot/analyze",
        json={"underlying": "NVDA", "question": "分析当前GEX结构与支撑压力位"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    text = json.dumps(body, ensure_ascii=False)
    assert "NVDA" in text
    assert scan_forbidden_terms(text, scope="us") == []
    assert_no_nan_inf(body, "copilot_analyze")


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U4-01")
def test_t1_f_u4_01_02_copilot_strategy_draft_valid_pydantic(e2e_api_client: Any) -> None:
    """T1-F-U4-01-02: POST /api/v1/us/copilot/strategy-draft returns valid OptionStrategyDraft."""
    resp = e2e_api_client.post(
        "/api/v1/us/copilot/strategy-draft",
        json={"underlying": "NVDA", "prompt": "NVDA 下周温和看涨到 155，单笔最大亏损 <= $500"},
    )
    assert resp.status_code == 200, resp.text
    draft = resp.json()
    if "draft" in draft and isinstance(draft["draft"], dict):
        draft = draft["draft"]
    assert draft.get("underlying") == "NVDA"
    legs = draft.get("legs", [])
    assert len(legs) >= 1
    for leg in legs:
        assert validate_occ_symbol(leg["occ_symbol"]), f"Invalid OCC leg: {leg}"
        assert leg["side"] in ("BUY", "SELL")
        assert int(leg["quantity"]) >= 1
    assert_no_nan_inf(draft, "strategy_draft")


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U4-01")
def test_t1_f_u4_01_03_copilot_context_builder_contents(e2e_api_client: Any) -> None:
    """T1-F-U4-01-03: Context builder injects spot, IVR, 3 expirations, GEX walls, Max Pain, 30m flow."""
    from app.domains.copilot.us_options_context import build_us_options_context

    ctx = build_us_options_context("NVDA")
    text = json.dumps(ctx, ensure_ascii=False, default=str) if isinstance(ctx, dict) else str(ctx)
    assert "NVDA" in text
    for required_key in ("spot", "ivr", "expirations", "call_wall", "put_wall", "max_pain"):
        assert required_key in text.lower(), f"Context missing {required_key}"


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U4-01")
def test_t1_f_u4_01_04_copilot_draft_feeds_lab_simulate(e2e_api_client: Any) -> None:
    """T1-F-U4-01-04: OptionStrategyDraft legs pass directly into /api/v1/us/lab/simulate."""
    draft_resp = e2e_api_client.post(
        "/api/v1/us/copilot/strategy-draft",
        json={"underlying": "NVDA", "prompt": "构建牛市看涨价差"},
    )
    assert draft_resp.status_code == 200, draft_resp.text
    draft = draft_resp.json()
    if "draft" in draft and isinstance(draft["draft"], dict):
        draft = draft["draft"]

    sim_resp = e2e_api_client.post(
        "/api/v1/us/lab/simulate",
        json={
            "underlying": draft["underlying"],
            "spot_price": draft.get("spot_price", 145.0),
            "iv_shift": 0.0,
            "dte_offset": 0,
            "legs": draft["legs"],
        },
    )
    assert sim_resp.status_code == 200, sim_resp.text
    assert_no_nan_inf(sim_resp.json(), "draft_to_lab")


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U4-01")
def test_t1_f_u4_01_05_copilot_persists_us_agent_messages(e2e_api_client: Any) -> None:
    """T1-F-U4-01-05: Authenticated /analyze persists agent_messages tagged market='US'."""
    trader = register_trader(e2e_api_client)
    uid = trader["user"]["user_id"]
    resp = e2e_api_client.post(
        "/api/v1/us/copilot/analyze",
        json={"underlying": "NVDA", "question": "评估NVDA期权波动率"},
        headers=trader["headers"],
    )
    assert resp.status_code == 200, resp.text

    if os.environ.get("PGC_E2E_API_URL", "").strip():
        hist = e2e_api_client.get(
            "/api/v1/agents/history?symbol=NVDA&market=US",
            headers=trader["headers"],
        )
        assert hist.status_code == 200, hist.text
        items = hist.json() if isinstance(hist.json(), list) else hist.json().get("items", hist.json().get("messages", []))
        assert len(items) >= 1
        return

    from app.storage.duckdb_client import get_db

    db = get_db()
    rows = db.fetchall_dicts(
        "SELECT symbol, market, role FROM agent_messages WHERE user_id = ? AND market = 'US'",
        [uid],
    )
    assert len(rows) >= 1
    assert any(r["symbol"] == "NVDA" and r["market"] == "US" for r in rows)
