"""Tier 4 Headless Chrome CDP Full-Stack Workstation Scenarios (T4-02, T4-03, T4-08)."""

from __future__ import annotations

from typing import Any

import pytest

from helpers.auth_helpers import register_trader
from helpers.contract_helpers import assert_no_nan_inf
from helpers.server_harness import is_live_browser_enabled, run_browser_scenario


@pytest.mark.tier4
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
@pytest.mark.feature("F-U3-02")
@pytest.mark.feature("F-U3-03")
@pytest.mark.feature("F-U3-04")
@pytest.mark.feature("F-U3-05")
def test_t4_02_multi_route_us_workbench_and_zero_leak_switching() -> None:
    """T4-02: Headless Chrome traverses /us/options -> /us/flow -> /us/lab -> / with zero console/WS/ResizeObserver leaks."""
    if not is_live_browser_enabled():
        pytest.skip("Requires PGC_E2E_LIVE=1 and reachable PGC_E2E_WEB_URL (run tests/e2e/run_e2e.sh --live).")

    desk_res = run_browser_scenario("us_options_desk")
    assert desk_res["failed"] == 0, desk_res

    flow_res = run_browser_scenario("us_flow_radar")
    assert flow_res["failed"] == 0, flow_res

    lab_res = run_browser_scenario("us_lab_and_ledger")
    assert lab_res["failed"] == 0, lab_res


@pytest.mark.tier4
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
@pytest.mark.feature("F-U1-01")
@pytest.mark.feature("F-U1-05")
def test_t4_03_global_market_switch_ashare_regression_and_cmd_k_isolation(e2e_api_client: Any) -> None:
    """T4-03: CN_A <-> US multi-market watchlist isolation, A-share 5-view regression, and ⌘K search scope isolation."""
    # Backend multi-market coexistence & search scope isolation
    trader = register_trader(e2e_api_client)
    cn_add = e2e_api_client.post(
        "/api/v1/watchlist",
        headers=trader["headers"],
        json={"symbol": "600519.SH", "group_name": "主线核心"},
    )
    assert cn_add.status_code in (200, 201), cn_add.text

    cn_search = e2e_api_client.get("/api/v1/market/search", params={"q": "600519"})
    assert cn_search.status_code == 200
    assert any("600519" in row.get("symbol", "") for row in cn_search.json())

    us_pool = e2e_api_client.get("/api/v1/us/universe")
    assert us_pool.status_code == 200
    assert_no_nan_inf(us_pool.json(), "t4_03_us_universe")

    # Verify A-share watchlist still intact
    wl = e2e_api_client.get("/api/v1/watchlist", headers=trader["headers"]).json()
    assert any(item["symbol"] == "600519.SH" for item in wl.get("items", []))

    if not is_live_browser_enabled():
        pytest.skip("Browser ⌘K & 5-view UI regression skipped when PGC_E2E_LIVE!=1.")

    browser_res = run_browser_scenario("market_switch_and_ashare_regression")
    assert browser_res["failed"] == 0, browser_res


@pytest.mark.tier4
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
@pytest.mark.feature("F-U3-02")
@pytest.mark.feature("F-U3-03")
@pytest.mark.feature("F-U3-04")
@pytest.mark.feature("F-U3-05")
def test_t4_08_color_scheme_toggle_terminology_and_no_nan_audit() -> None:
    """T4-08: Headless Chrome verifies red-up <-> green-up CSS/SVG/Canvas, zero forbidden terms, zero NaN, zero overflow."""
    if not is_live_browser_enabled():
        pytest.skip("Requires PGC_E2E_LIVE=1 and reachable PGC_E2E_WEB_URL (run tests/e2e/run_e2e.sh --live).")

    res = run_browser_scenario("color_toggle_and_terminology")
    assert res["failed"] == 0, res
    detail = res["results"][0]["detail"]
    assert detail["initialColor"]["scheme"] == "red-up"
    assert detail["toggledColor"]["scheme"] == "green-up"
