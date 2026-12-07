"""Tier 4 Headless Chrome CDP Full-Stack Browser Tests for ADR-003."""

from __future__ import annotations

import pytest
from helpers.server_harness import is_live_browser_enabled, run_adr003_browser_scenario


@pytest.mark.tier4
@pytest.mark.browser
@pytest.mark.feature("F-A3-01")
@pytest.mark.feature("F-A3-02")
def test_t4_06_browser_auth_invite_gate() -> None:
    """CDP Browser: /register reacts dynamically to invite_only & closed public-config."""
    if not is_live_browser_enabled():
        pytest.skip("Browser check skipped because PGC_E2E_LIVE=1 / PGC_E2E_WEB_URL is not active.")
    res = run_adr003_browser_scenario("auth_invite_gate")
    assert res["failed"] == 0, res


@pytest.mark.tier4
@pytest.mark.browser
@pytest.mark.feature("F-A3-07")
def test_t4_07_browser_settings_cleanup_color_toggle() -> None:
    """CDP Browser: SettingsModal zero ops/LLM UI, Topbar role menu, red-up <-> green-up CSS var toggle."""
    if not is_live_browser_enabled():
        pytest.skip("Browser check skipped because PGC_E2E_LIVE=1 / PGC_E2E_WEB_URL is not active.")
    res = run_adr003_browser_scenario("settings_cleanup_color_toggle")
    assert res["failed"] == 0, res


@pytest.mark.tier4
@pytest.mark.browser
@pytest.mark.feature("F-A3-02")
@pytest.mark.feature("F-A3-03")
@pytest.mark.feature("F-A3-06")
@pytest.mark.feature("F-A3-07")
def test_t4_08_browser_account_4_tabs() -> None:
    """CDP Browser: /account 4 tabs render cleanly, redeem code upgrades plan, zero jargon."""
    if not is_live_browser_enabled():
        pytest.skip("Browser check skipped because PGC_E2E_LIVE=1 / PGC_E2E_WEB_URL is not active.")
    res = run_adr003_browser_scenario("account_4_tabs")
    assert res["failed"] == 0, res


@pytest.mark.tier4
@pytest.mark.browser
@pytest.mark.feature("F-A3-04")
@pytest.mark.feature("F-A3-07")
def test_t4_09_browser_admin_rbac_and_7_modules() -> None:
    """CDP Browser: Non-admin redirected from /admin; admin sees all 7 modules without index strip or trading WS."""
    if not is_live_browser_enabled():
        pytest.skip("Browser check skipped because PGC_E2E_LIVE=1 / PGC_E2E_WEB_URL is not active.")
    res = run_adr003_browser_scenario("admin_rbac_and_7_modules")
    assert res["failed"] == 0, res


@pytest.mark.tier4
@pytest.mark.browser
@pytest.mark.feature("F-A3-02")
@pytest.mark.feature("F-A3-04")
def test_t4_10_browser_ws_force_logout_live() -> None:
    """CDP Browser: Active WS receives force_logout on admin kick and does not infinitely reconnect."""
    if not is_live_browser_enabled():
        pytest.skip("Browser check skipped because PGC_E2E_LIVE=1 / PGC_E2E_WEB_URL is not active.")
    res = run_adr003_browser_scenario("ws_force_logout_live")
    assert res["failed"] == 0, res
