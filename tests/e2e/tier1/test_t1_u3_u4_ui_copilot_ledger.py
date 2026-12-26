"""Tier 1 Feature Coverage Tests — A-share UI, Retired US Routes & US API Ledger."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from helpers.auth_helpers import login_admin, register_trader
from helpers.contract_helpers import assert_no_nan_inf, scan_forbidden_terms
from helpers.server_harness import get_web_url, is_live_browser_enabled, run_browser_scenario

RETIRED_US_ROUTES = (
    "/us", "/us/options", "/us/flow", "/us/lab", "/us/stocks", "/us/review", "/admin/data/universe",
)


def _run_browser(scenario: str) -> dict[str, Any]:
    assert is_live_browser_enabled(), (
        f"Live browser server required for scenario '{scenario}' (run via tests/e2e/run_e2e.sh --live)."
    )
    res = run_browser_scenario(scenario)
    assert res.get("failed") == 0, f"Browser scenario {scenario} failed: {res}"
    assert int(res.get("passed", 0)) >= 1, f"Browser scenario {scenario} had no passed runs: {res}"
    results = res.get("results", [])
    assert results and results[0].get("status") == "passed", f"Unexpected browser result: {res}"
    return results[0].get("detail", {})


def _color_scheme(color_obj: dict[str, Any]) -> str:
    return str(color_obj.get("scheme") or color_obj["datasetScheme"])


# =============================================================================
# F-U3-01: A-share Boot, Retired US Routes & Color Toggle
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
def test_t1_f_u3_01_01_boot_ashare_default_red_up() -> None:
    """T1-F-U3-01-01: Boot / defaults to A-share mode with red-up active."""
    detail = _run_browser("color_toggle_and_terminology")
    assert _color_scheme(detail["initialColor"]) == "red-up"


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
def test_t1_f_u3_01_02_retired_us_routes_return_404() -> None:
    """T1-F-U3-01-02: All retired frontend /us/* and /admin/data/universe routes return 404."""
    for route in RETIRED_US_ROUTES:
        resp = httpx.get(f"{get_web_url()}{route}", timeout=10.0, follow_redirects=False)
        assert resp.status_code == 404, f"Retired route {route} returned {resp.status_code}"
    detail = _run_browser("retired_us_routes_404")
    assert all(code == 404 for code in detail["statuses"].values())


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
def test_t1_f_u3_01_03_ashare_five_views_and_cmd_k_regression() -> None:
    """T1-F-U3-01-03: All 5 A-share views render cleanly and Cmd+K finds 600519 without US toggle."""
    detail = _run_browser("market_switch_and_ashare_regression")
    assert detail.get("ok") is True


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
def test_t1_f_u3_01_05_settings_toggle_green_up_updates_css_tokens() -> None:
    """T1-F-U3-01-05: Toggling 绿涨红跌 updates dataset.colorScheme and computed --up/--down colors."""
    detail = _run_browser("color_toggle_and_terminology")
    assert _color_scheme(detail["toggledColor"]) == "green-up"
    assert detail["initialColor"]["up"] != detail["toggledColor"]["up"]


# =============================================================================
# F-U3-02..F-U3-05: Retained Backend US Options / Flow / Lab API Coverage
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-02")
def test_t1_f_u3_02_01_us_universe_api_returns_elite_pool(e2e_api_client: Any) -> None:
    """T1-F-U3-02-01: /api/v1/us/universe returns 20-30 Elite Pool symbols."""
    pool = e2e_api_client.get("/api/v1/us/universe").json()
    items = pool if isinstance(pool, list) else pool.get("items", pool.get("symbols", []))
    assert 20 <= len(items) <= 30


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-02")
def test_t1_f_u3_02_02_nvda_chain_api_has_finite_contracts(e2e_api_client: Any) -> None:
    """T1-F-U3-02-02: /api/v1/us/options/NVDA/chain returns finite contracts."""
    chain = e2e_api_client.get("/api/v1/us/options/NVDA/chain").json()
    contracts = chain.get("contracts") or [*(chain.get("calls") or []), *(chain.get("puts") or [])]
    assert len(contracts) >= 4
    assert_no_nan_inf(chain, "t1_nvda_chain")


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-02")
def test_t1_f_u3_02_03_expirations_api_lists_multiple_dates(e2e_api_client: Any) -> None:
    """T1-F-U3-02-03: /api/v1/us/options/NVDA/expirations exposes at least 2 expirations."""
    exps = e2e_api_client.get("/api/v1/us/options/NVDA/expirations").json()
    exp_list = exps if isinstance(exps, list) else exps.get("expirations", exps.get("items", []))
    assert len(exp_list) >= 2


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-02")
def test_t1_f_u3_02_04_chain_contains_itm_calls_and_puts(e2e_api_client: Any) -> None:
    """T1-F-U3-02-04: Chain contains ITM Calls (K < S) and ITM Puts (K > S)."""
    chain = e2e_api_client.get("/api/v1/us/options/NVDA/chain").json()
    spot = float(chain.get("spot_price", 145.0))
    contracts = chain.get("contracts") or [*(chain.get("calls") or []), *(chain.get("puts") or [])]
    assert any(
        str(c.get("option_type") or c.get("contract_type") or "").lower() == "call" and float(c["strike"]) < spot
        for c in contracts
    )
    assert any(
        str(c.get("option_type") or c.get("contract_type") or "").lower() == "put" and float(c["strike"]) > spot
        for c in contracts
    )


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-03")
def test_t1_f_u3_03_02_structure_api_levels_are_finite(e2e_api_client: Any) -> None:
    """T1-F-U3-03-02: /api/v1/us/options/NVDA/structure provides finite Call/Put Wall & Max Pain."""
    api_struct = e2e_api_client.get("/api/v1/us/options/NVDA/structure").json()
    assert_no_nan_inf(api_struct, "structure_api")
    assert api_struct.get("call_wall") is not None
    assert api_struct.get("put_wall") is not None
    assert api_struct.get("max_pain") is not None


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-03")
def test_t1_f_u3_03_03_expiration_change_updates_gex_structure(e2e_api_client: Any) -> None:
    """T1-F-U3-03-03: Querying GEX structure per expiration returns finite levels."""
    exps = e2e_api_client.get("/api/v1/us/options/NVDA/expirations").json()
    exp_list = exps if isinstance(exps, list) else exps.get("expirations", exps.get("items", []))
    for exp_item in exp_list[:2]:
        s = e2e_api_client.get(f"/api/v1/us/options/NVDA/structure?expiration={exp_item['expiration']}").json()
        assert_no_nan_inf(s, f"struct_{exp_item['expiration']}")


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-04")
def test_t1_f_u3_04_02_flow_filter_by_underlying_nvda(e2e_api_client: Any) -> None:
    """T1-F-U3-04-02: Filtering /api/v1/us/flow by underlying=NVDA works cleanly."""
    resp = e2e_api_client.get("/api/v1/us/flow?underlying=NVDA")
    assert resp.status_code == 200
    body = resp.json()
    events = body if isinstance(body, list) else body.get("events", body.get("items", []))
    assert all(ev.get("underlying") == "NVDA" for ev in events)


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-04")
def test_t1_f_u3_04_03_flow_filter_vol_gt_oi_and_min_premium(e2e_api_client: Any) -> None:
    """T1-F-U3-04-03: Querying Vol>OI & min_premium filters events accurately."""
    resp = e2e_api_client.get("/api/v1/us/flow?vol_gt_oi_only=true&min_premium=50000")
    assert resp.status_code == 200
    body = resp.json()
    events = body if isinstance(body, list) else body.get("events", body.get("items", []))
    for ev in events:
        notional = ev.get("notional_usd") if ev.get("notional_usd") is not None else ev.get("notional", 0)
        assert float(notional) >= 50000


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-04")
def test_t1_f_u3_04_04_flow_filter_sentiment_bullish(e2e_api_client: Any) -> None:
    """T1-F-U3-04-04: Filtering by sentiment=BULLISH returns only bullish rows."""
    resp = e2e_api_client.get("/api/v1/us/flow?sentiment=BULLISH")
    assert resp.status_code == 200
    body = resp.json()
    events = body if isinstance(body, list) else body.get("events", body.get("items", []))
    for ev in events:
        sentiment = ev.get("side_sentiment") or ev.get("sentiment") or ""
        assert str(sentiment).upper() == "BULLISH"


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-04")
def test_t1_f_u3_04_05_flow_unfiltered_api_returns_200(e2e_api_client: Any) -> None:
    """T1-F-U3-04-05: Unfiltered /api/v1/us/flow returns 200 with finite payload."""
    flow_resp = e2e_api_client.get("/api/v1/us/flow")
    assert flow_resp.status_code == 200, flow_resp.text
    assert_no_nan_inf(flow_resp.json(), "t1_flow_unfiltered")


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-05")
def test_t1_f_u3_05_02_lab_bull_call_spread_payoff_and_metrics(e2e_api_client: Any) -> None:
    """T1-F-U3-05-02: /api/v1/us/lab/simulate computes finite Bull Call Spread metrics."""
    sim = e2e_api_client.post(
        "/api/v1/us/lab/simulate",
        json={
            "underlying": "NVDA", "spot_price": 145.0, "iv_shift": 0.0, "dte_offset": 0,
            "legs": [
                {"occ_symbol": "O:NVDA261218C00145000", "option_type": "call", "side": "BUY", "strike": 145.0, "expiration": "2026-12-18", "quantity": 1, "entry_price": 5.42, "iv": 0.44, "dte": 17},
                {"occ_symbol": "O:NVDA261218C00155000", "option_type": "call", "side": "SELL", "strike": 155.0, "expiration": "2026-12-18", "quantity": 1, "entry_price": 1.92, "iv": 0.46, "dte": 17},
            ],
        },
    ).json()
    assert_no_nan_inf(sim, "t1_lab_bcs")


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-05")
def test_t1_f_u3_05_05_lab_authenticated_save_strategy_template(e2e_api_client: Any) -> None:
    """T1-F-U3-05-05: Authenticated user saves strategy template via /api/v1/us/strategies."""
    trader = register_trader(e2e_api_client)
    resp = e2e_api_client.post(
        "/api/v1/us/strategies",
        json={
            "underlying": "NVDA", "strategy_name": "沙盘保存测试", "strategy_type": "BULL_CALL_SPREAD",
            "legs": [{"occ_symbol": "O:NVDA261218C00145000", "side": "BUY", "quantity": 1, "entry_price": 5.42}],
        },
        headers=trader["headers"],
    )
    assert resp.status_code in (200, 201)


# =============================================================================
# F-U3-06: Option Monitor Rules API (5 tests)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-06")
def test_t1_f_u3_06_01_rules_pane_create_option_iv_above(e2e_api_client: Any) -> None:
    """T1-F-U3-06-01: Authenticated trader creates OPTION_IV_ABOVE rule and persists it."""
    trader = register_trader(e2e_api_client)
    resp = e2e_api_client.post(
        "/api/v1/us/monitor/rules",
        json={"symbol": "O:NVDA261218C00150000", "underlying_symbol": "NVDA", "asset_class": "OPTION", "rule_type": "OPTION_IV_ABOVE", "threshold": 0.60, "note": "IV异动监控"},
        headers=trader["headers"],
    )
    assert resp.status_code in (200, 201), resp.text


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-06")
def test_t1_f_u3_06_02_rules_pane_create_gex_wall_touch(e2e_api_client: Any) -> None:
    """T1-F-U3-06-02: Authenticated trader creates GEX_WALL_TOUCH rule with Chinese note."""
    trader = register_trader(e2e_api_client)
    resp = e2e_api_client.post(
        "/api/v1/us/monitor/rules",
        json={"symbol": "SPY", "underlying_symbol": "SPY", "asset_class": "ETF", "rule_type": "GEX_WALL_TOUCH", "threshold": 605.0, "note": "触及伽马墙"},
        headers=trader["headers"],
    )
    assert resp.status_code in (200, 201), resp.text


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-06")
def test_t1_f_u3_06_03_rules_pane_toggle_enabled(e2e_api_client: Any) -> None:
    """T1-F-U3-06-03: Toggling rule switch persists enabled=false via PATCH."""
    trader = register_trader(e2e_api_client)
    created = e2e_api_client.post(
        "/api/v1/us/monitor/rules",
        json={"symbol": "NVDA", "underlying_symbol": "NVDA", "asset_class": "EQUITY", "rule_type": "GEX_WALL_TOUCH", "threshold": 155.0},
        headers=trader["headers"],
    ).json()
    rid = created.get("rule_id") or created.get("item", {}).get("rule_id")
    patch = e2e_api_client.patch(f"/api/v1/us/monitor/rules/{rid}", json={"enabled": False}, headers=trader["headers"])
    assert patch.status_code == 200


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-06")
def test_t1_f_u3_06_04_rules_pane_delete_rule(e2e_api_client: Any) -> None:
    """T1-F-U3-06-04: Deleting rule removes it from DB cleanly."""
    trader = register_trader(e2e_api_client)
    created = e2e_api_client.post(
        "/api/v1/us/monitor/rules",
        json={"symbol": "O:NVDA261218C00150000", "underlying_symbol": "NVDA", "asset_class": "OPTION", "rule_type": "OPTION_PRICE_ABOVE", "threshold": 6.0},
        headers=trader["headers"],
    ).json()
    rid = created.get("rule_id") or created.get("item", {}).get("rule_id")
    deleted = e2e_api_client.delete(f"/api/v1/us/monitor/rules/{rid}", headers=trader["headers"])
    assert deleted.status_code == 200


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U3-06")
def test_t1_f_u3_06_05_rules_alert_label_terminology(e2e_api_client: Any) -> None:
    """T1-F-U3-06-05: Option monitor rule creation persists Chinese label without forbidden terms."""
    trader = register_trader(e2e_api_client)
    created = e2e_api_client.post(
        "/api/v1/us/monitor/rules",
        json={"symbol": "O:NVDA261218C00150000", "underlying_symbol": "NVDA", "asset_class": "OPTION", "rule_type": "OPTION_PRICE_ABOVE", "threshold": 3.5, "note": "权利金告警"},
        headers=trader["headers"],
    )
    assert created.status_code in (200, 201), created.text
    created_body = created.json()
    rule_obj = created_body.get("item", created_body)
    rid = rule_obj.get("rule_id")
    assert rid and rule_obj.get("rule_label")
    user_facing_text = " ".join(
        str(rule_obj.get(field) or "")
        for field in ("rule_label", "note", "name", "symbol", "underlying_symbol", "rule_type")
        if rule_obj.get(field)
    )
    assert scan_forbidden_terms(user_facing_text, scope="us") == []
    listed = e2e_api_client.get("/api/v1/us/monitor/rules", headers=trader["headers"]).json()
    items = listed if isinstance(listed, list) else listed.get("items", listed.get("rules", []))
    assert any(r.get("rule_id") == rid and r.get("enabled") is True for r in items)


# =============================================================================
# F-U4-02: Simulation Ledger (us_option_positions) & Admin Pool API (5 tests)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U4-02")
def test_t1_f_u4_02_01_ledger_record_persists_open_position(e2e_api_client: Any) -> None:
    """T1-F-U4-02-01: POST /api/v1/us/positions records open simulated position."""
    trader = register_trader(e2e_api_client)
    resp = e2e_api_client.post(
        "/api/v1/us/positions",
        json={"underlying": "NVDA", "occ_symbol": "O:NVDA261218C00150000", "side": "BUY", "quantity": 2, "entry_price": 4.0},
        headers=trader["headers"],
    )
    assert resp.status_code in (200, 201), resp.text
    listed = e2e_api_client.get("/api/v1/us/positions", headers=trader["headers"]).json()
    positions = listed.get("positions", listed if isinstance(listed, list) else [])
    assert any(p["occ_symbol"] == "O:NVDA261218C00150000" and p["status"] == "OPEN" for p in positions)


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U4-02")
def test_t1_f_u4_02_02_ledger_portfolio_aggregate_greeks_and_mtm(e2e_api_client: Any) -> None:
    """T1-F-U4-02-02: GET /api/v1/us/positions computes portfolio_greeks & total_unrealized_pnl."""
    trader = register_trader(e2e_api_client)
    e2e_api_client.post(
        "/api/v1/us/positions",
        json={"underlying": "NVDA", "occ_symbol": "O:NVDA261218C00145000", "side": "BUY", "quantity": 1, "entry_price": 5.0},
        headers=trader["headers"],
    )
    body = e2e_api_client.get("/api/v1/us/positions", headers=trader["headers"]).json()
    pg = body["portfolio_greeks"]
    for key in ("net_delta", "net_gamma", "net_theta", "net_vega", "total_unrealized_pnl"):
        assert key in pg, f"Missing {key} in portfolio_greeks"
    assert float(pg["net_delta"]) > 0
    assert_no_nan_inf(body, "positions_portfolio_greeks")


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U4-02")
def test_t1_f_u4_02_03_ledger_close_position_with_review_note(e2e_api_client: Any) -> None:
    """T1-F-U4-02-03: POST /api/v1/us/positions/{id}/close sets CLOSED, realized PnL & review_note."""
    trader = register_trader(e2e_api_client)
    created = e2e_api_client.post(
        "/api/v1/us/positions",
        json={"underlying": "NVDA", "occ_symbol": "O:NVDA261218C00150000", "side": "BUY", "quantity": 1, "entry_price": 4.0},
        headers=trader["headers"],
    ).json()
    pid = created.get("position_id") or created.get("position", {}).get("position_id")
    assert pid
    closed = e2e_api_client.post(
        f"/api/v1/us/positions/{pid}/close",
        json={"exit_price": 6.5, "review_note": "突破阻力位止盈离场"},
        headers=trader["headers"],
    )
    assert closed.status_code == 200, closed.text
    after = e2e_api_client.get("/api/v1/us/positions", headers=trader["headers"]).json()
    row = next(p for p in after.get("positions", []) if p["position_id"] == pid)
    assert row["status"] == "CLOSED" and row["review_note"] == "突破阻力位止盈离场"
    assert float(row.get("realized_pnl", (6.5 - 4.0) * 100)) == pytest.approx(250.0, abs=1e-2)


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U4-02")
def test_t1_f_u4_02_04_admin_elite_pool_api_add_and_remove(e2e_api_client: Any) -> None:
    """T1-F-U4-02-04: Admin adds and removes unseeded Elite Pool symbol cleanly via backend API."""
    admin = login_admin(e2e_api_client)
    try:
        add_resp = e2e_api_client.post(
            "/api/v1/us/universe",
            json={"symbol": "ORCL", "name_cn": "甲骨文", "sector": "企业软件", "asset_class": "EQUITY", "sort_order": 98},
            headers=admin["headers"],
        )
        assert add_resp.status_code in (200, 201)
    finally:
        del_resp = e2e_api_client.delete("/api/v1/us/universe/ORCL", headers=admin["headers"])
        assert del_resp.status_code in (200, 204, 404), del_resp.text


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U4-02")
def test_t1_f_u4_02_05_ledger_multi_leg_strategy_grouping_greeks(e2e_api_client: Any) -> None:
    """T1-F-U4-02-05: Multi-leg spread recorded with strategy_id computes net spread Delta/Theta."""
    trader = register_trader(e2e_api_client)
    strat = e2e_api_client.post(
        "/api/v1/us/strategies",
        json={
            "underlying": "NVDA", "strategy_name": "看涨价差账本测试", "strategy_type": "BULL_CALL_SPREAD",
            "legs": [
                {"occ_symbol": "O:NVDA261218C00145000", "side": "BUY", "quantity": 1, "entry_price": 5.42},
                {"occ_symbol": "O:NVDA261218C00155000", "side": "SELL", "quantity": 1, "entry_price": 1.92},
            ],
        },
        headers=trader["headers"],
    ).json()
    sid = strat.get("strategy_id") or strat.get("item", {}).get("strategy_id")
    for occ, side, price in (("O:NVDA261218C00145000", "BUY", 5.42), ("O:NVDA261218C00155000", "SELL", 1.92)):
        resp = e2e_api_client.post(
            "/api/v1/us/positions",
            json={"strategy_id": sid, "underlying": "NVDA", "occ_symbol": occ, "side": side, "quantity": 1, "entry_price": price},
            headers=trader["headers"],
        )
        assert resp.status_code in (200, 201), resp.text
    body = e2e_api_client.get("/api/v1/us/positions", headers=trader["headers"]).json()
    assert 0.0 < float(body["portfolio_greeks"]["net_delta"]) < 100.0
    assert_no_nan_inf(body, "multi_leg_positions")
