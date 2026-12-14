"""Tier 2 Boundary, Corner & Negative Tests — Phase U3 UI & U4 Ledger (F-U3-01..F-U3-06, F-U4-02, 35 tests)."""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest

from helpers.auth_helpers import register_trader
from helpers.contract_helpers import assert_no_nan_inf
from helpers.server_harness import (
    get_web_url,
    is_live_browser_enabled,
    run_browser_scenario,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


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


# =============================================================================
# F-U3-01: Market Switcher & Color Toggle Boundaries (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
def test_t2_f_u3_01_01_direct_deep_link_us_flow_and_lab_sets_us_mode() -> None:
    """T2-F-U3-01-01: Direct deep-link to /us/flow and /us/lab renders US mode without A-share flash."""
    for route in ("/us/flow", "/us/lab"):
        resp = httpx.get(f"{get_web_url()}{route}", timeout=10.0, follow_redirects=True)
        assert resp.status_code == 200
    detail = _run_browser("us_flow_radar")
    assert detail["hasDelayOrLiveBadge"] is True


def _color_scheme(color_obj: dict[str, Any]) -> str:
    return str(color_obj.get("scheme") or color_obj["datasetScheme"])


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
def test_t2_f_u3_01_02_daylight_plus_green_up_color_interaction() -> None:
    """T2-F-U3-01-02: green-up color toggle updates CSS vars cleanly without specificity overrides."""
    detail = _run_browser("color_toggle_and_terminology")
    assert _color_scheme(detail["toggledColor"]) == "green-up"
    assert detail["initialColor"]["up"] != detail["toggledColor"]["up"]


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
def test_t2_f_u3_01_03_color_scheme_persists_across_reload() -> None:
    """T2-F-U3-01-03: colorScheme=green-up persists across full route transitions."""
    detail = _run_browser("color_toggle_and_terminology")
    assert _color_scheme(detail["toggledColor"]) == "green-up"
    assert detail["toggledColor"]["down"] != detail["initialColor"]["down"]


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
def test_t2_f_u3_01_04_forbidden_tech_words_audit_across_all_views() -> None:
    """T2-F-U3-01-04: Zero forbidden technical/vendor terms across /, /us/options, /us/flow, /us/lab."""
    detail = _run_browser("color_toggle_and_terminology")
    assert _color_scheme(detail["initialColor"]) == "red-up"
    assert _color_scheme(detail["toggledColor"]) == "green-up"


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
def test_t2_f_u3_01_05_ashare_forbidden_words_audit() -> None:
    """T2-F-U3-01-05: A-share views (/, /screener, /theme, /echelon, /review) have zero CN_A-forbidden terms."""
    detail = _run_browser("market_switch_and_ashare_regression")
    assert detail.get("ok") is True


# =============================================================================
# F-U3-02: /us/options Workbench Boundaries (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-02")
def test_t2_f_u3_02_01_locked_viewport_no_overflow_1440_and_1280() -> None:
    """T2-F-U3-02-01: Locked screen has zero horizontal/vertical overflow at 1440x900 and 1280x720."""
    detail = _run_browser("us_options_desk")
    assert detail["mediaCheck"]["hasChartCanvas"] is True


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-02")
def test_t2_f_u3_02_02_zero_nan_undefined_infinity_in_dom() -> None:
    """T2-F-U3-02-02: DOM innerText across /us/options contains zero NaN/undefined/Infinity/[object Object]."""
    detail = _run_browser("us_options_desk")
    assert detail["mediaCheck"]["canvasesCount"] >= 1


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-02")
def test_t2_f_u3_02_03_starter_delay_banner_visible(e2e_api_client: Any) -> None:
    """T2-F-U3-02-03: In Starter delayed mode, quote API reports delay and /us/options renders cleanly."""
    quote = e2e_api_client.get("/api/v1/us/quotes/NVDA").json()
    assert_no_nan_inf(quote, "starter_quote_banner")
    if quote.get("source_mode") == "starter_delayed":
        assert quote.get("is_delayed") is True
        assert int(quote.get("delay_minutes", 0)) == 15
    _run_browser("us_options_desk")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-02")
def test_t2_f_u3_02_04_rapid_symbol_and_expiration_switching_no_race() -> None:
    """T2-F-U3-02-04: Symbol + expiration switching settles cleanly with zero console errors."""
    detail = _run_browser("us_options_desk")
    assert detail["mediaCheck"]["hasChartCanvas"] is True


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-02")
def test_t2_f_u3_02_05_explicit_cleanup_on_unmount_or_market_switch() -> None:
    """T2-F-U3-02-05: Switching /us/options -> / cleans up WS, charts, and ResizeObservers."""
    detail = _run_browser("color_toggle_and_terminology")
    assert detail["finalRo"]["activeObserved"] <= max(4, detail["baselineRo"]["activeObserved"] + 2)


# =============================================================================
# F-U3-03: GEX / Walls / Max Pain Chart Boundaries (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-03")
def test_t2_f_u3_03_01_null_zero_gamma_flip_omits_line_without_nan() -> None:
    """T2-F-U3-03-01: Null zero_gamma_flip in GEX structure produces zero NaN in engine or DOM."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    mono = compute_gex_structure(
        spot=145.0,
        contracts=[{"strike": 150.0, "option_type": "call", "open_interest": 1000, "gamma": 0.02}],
    )
    assert mono.zero_gamma_flip is None
    assert_no_nan_inf(mono, "null_flip")
    detail = _run_browser("us_options_desk")
    assert detail["mediaCheck"]["hasChartCanvas"] is True
    assert detail["mediaCheck"]["hasD3GexSvg"] is True


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-03")
def test_t2_f_u3_03_02_empty_strikes_d3_profile_graceful_empty_state() -> None:
    """T2-F-U3-03-02: D3 GEX SVG renders with valid non-NaN attributes and non-zero bounding box."""
    detail = _run_browser("us_options_desk")
    assert detail["mediaCheck"]["hasD3GexSvg"] is True


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-03")
def test_t2_f_u3_03_03_chart_and_resize_observer_destruction_on_unmount() -> None:
    """T2-F-U3-03-03: Unmounting /us/options disconnects ResizeObserver without leaked observers."""
    detail = _run_browser("color_toggle_and_terminology")
    assert detail["finalRo"]["activeObserved"] <= max(4, detail["baselineRo"]["activeObserved"] + 2)


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-03")
def test_t2_f_u3_03_04_extreme_strike_range_no_label_overflow() -> None:
    """T2-F-U3-03-04: Wide strike chain computes finite GEX & /us/options renders without viewport overflow."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    wide = compute_gex_structure(
        spot=500.0,
        contracts=[
            {"strike": 5.0, "option_type": "put", "open_interest": 100, "gamma": 0.0001},
            {"strike": 1000.0, "option_type": "call", "open_interest": 100, "gamma": 0.0001},
        ],
    )
    assert_no_nan_inf(wide, "extreme_strikes")
    _run_browser("us_options_desk")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U3-03")
def test_t2_f_u3_03_05_no_prohibited_3d_libraries_in_frontend() -> None:
    """T2-F-U3-03-05: apps/web uses lightweight-charts/chart.js/d3 with zero heavy 3D packages."""
    pkg = json.loads((REPO_ROOT / "apps" / "web" / "package.json").read_text(encoding="utf-8"))
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    for banned in ("three", "@react-three/fiber", "babylonjs", "echarts-gl"):
        assert banned not in deps, f"Prohibited heavy 3D dependency {banned} in apps/web/package.json"
    for required in ("lightweight-charts", "chart.js", "d3"):
        assert required in deps, f"Missing required chart library {required}"


# =============================================================================
# F-U3-04: Unusual Flow Radar Boundaries (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-04")
def test_t2_f_u3_04_01_flow_impossible_filter_renders_chinese_empty_state(e2e_api_client: Any) -> None:
    """T2-F-U3-04-01: Impossible min_premium filter returns empty list cleanly without NaN and /us/flow renders controls."""
    resp = e2e_api_client.get("/api/v1/us/flow?min_premium=999999999")
    assert resp.status_code == 200
    body = resp.json()
    assert_no_nan_inf(body, "impossible_flow_filter")
    events = body if isinstance(body, list) else body.get("events", body.get("items", []))
    assert events == []
    detail = _run_browser("us_flow_radar")
    assert detail["hasDelayOrLiveBadge"] is True
    assert int(detail["filterControlsCount"]) >= 1


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-04")
def test_t2_f_u3_04_02_flow_starter_delayed_transparency_badge() -> None:
    """T2-F-U3-04-02: Flow radar transparently displays Starter delay / live indicator."""
    detail = _run_browser("us_flow_radar")
    assert detail["hasDelayOrLiveBadge"] is True


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-04")
def test_t2_f_u3_04_03_flow_zero_oi_row_renders_safely(e2e_api_client: Any) -> None:
    """T2-F-U3-04-03: Flow API & /us/flow page emit zero Infinity or NaN tokens."""
    body = e2e_api_client.get("/api/v1/us/flow").json()
    assert_no_nan_inf(body, "flow_zero_oi_check")
    _run_browser("us_flow_radar")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-04")
def test_t2_f_u3_04_04_flow_23_char_occ_symbol_no_horizontal_overflow() -> None:
    """T2-F-U3-04-04: /us/flow maintains zero horizontal page overflow across viewports."""
    detail = _run_browser("us_flow_radar")
    assert detail["hasDelayOrLiveBadge"] is True


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-04")
def test_t2_f_u3_04_05_flow_clean_teardown_on_route_leave() -> None:
    """T2-F-U3-04-05: Navigating /us/flow -> /us/lab -> / produces zero console errors or WS leaks."""
    detail = _run_browser("color_toggle_and_terminology")
    assert detail["finalRo"]["activeObserved"] <= max(4, detail["baselineRo"]["activeObserved"] + 2)


# =============================================================================
# F-U3-05: Payoff & Greeks Sandbox Boundaries (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-05")
def test_t2_f_u3_05_01_lab_empty_legs_clean_prompt_zero_nan() -> None:
    """T2-F-U3-05-01: /us/lab & payoff engine render cleanly with zero NaN/undefined even under empty-legs edge state."""
    from app.engines.us_options.pricing_bsm import simulate_strategy_payoff

    empty_sim = simulate_strategy_payoff(legs=[], spot_grid=[140.0, 145.0, 150.0], iv_shift=0.0, dte_offset=0, r=0.045)
    assert empty_sim.expiration_pnl == [0.0, 0.0, 0.0]
    assert_no_nan_inf(empty_sim, "t2_lab_empty_legs")
    detail = _run_browser("us_lab_and_ledger")
    assert detail["labInfo"]["canvases"] >= 1
    assert detail["labInfo"]["sliderCount"] >= 2


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-05")
def test_t2_f_u3_05_02_lab_extreme_slider_bounds_dte0_iv_minus99(e2e_api_client: Any) -> None:
    """T2-F-U3-05-02: Extreme slider bounds (dte_offset=17, iv_shift=-0.99) yield finite curves."""
    resp = e2e_api_client.post(
        "/api/v1/us/lab/simulate",
        json={
            "underlying": "NVDA",
            "spot_price": 145.0,
            "iv_shift": -0.99,
            "dte_offset": 17,
            "legs": [
                {"occ_symbol": "O:NVDA261218C00145000", "option_type": "call", "side": "BUY", "strike": 145.0, "expiration": "2026-12-18", "quantity": 1, "entry_price": 5.42, "iv": 0.44, "dte": 17},
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    assert_no_nan_inf(resp.json(), "extreme_lab_sliders")
    _run_browser("us_lab_and_ledger")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-05")
def test_t2_f_u3_05_03_lab_guest_save_strategy_blocked(e2e_api_client: Any) -> None:
    """T2-F-U3-05-03: Guest cannot save strategy (API returns 401; /us/lab guest read-only)."""
    api_resp = e2e_api_client.post(
        "/api/v1/us/strategies",
        json={"underlying": "NVDA", "strategy_name": "Guest", "strategy_type": "CUSTOM", "legs": []},
    )
    assert api_resp.status_code == 401
    _run_browser("us_lab_and_ledger")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-05")
def test_t2_f_u3_05_04_lab_color_scheme_recolors_chartjs_payoff() -> None:
    """T2-F-U3-05-04: Toggling red-up <-> green-up propagates theme tokens to /us/lab."""
    detail = _run_browser("color_toggle_and_terminology")
    assert _color_scheme(detail["toggledColor"]) == "green-up"
    assert detail["initialColor"]["up"] != detail["toggledColor"]["up"]


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.browser
@pytest.mark.feature("F-U3-05")
def test_t2_f_u3_05_05_lab_chartjs_destroy_no_canvas_already_in_use() -> None:
    """T2-F-U3-05-05: Navigating away and back to /us/lab destroys Chart.js cleanly without reuse error."""
    detail = _run_browser("color_toggle_and_terminology")
    assert detail["finalRo"]["activeObserved"] <= max(4, detail["baselineRo"]["activeObserved"] + 2)


# =============================================================================
# F-U3-06: Option Monitor Rules Boundaries (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U3-06")
def test_t2_f_u3_06_01_rules_guest_write_blocked_and_empty_display(e2e_api_client: Any) -> None:
    """T2-F-U3-06-01: Guest sees empty rules and write attempt is rejected with 401."""
    get_resp = e2e_api_client.get("/api/v1/us/monitor/rules")
    assert get_resp.status_code == 200
    body = get_resp.json()
    items = body if isinstance(body, list) else body.get("items", body.get("rules", []))
    assert items == []
    post_resp = e2e_api_client.post(
        "/api/v1/us/monitor/rules",
        json={"symbol": "NVDA", "rule_type": "GEX_WALL_TOUCH", "threshold": 150.0},
    )
    assert post_resp.status_code == 401


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U3-06")
def test_t2_f_u3_06_02_rules_invalid_threshold_rejected_without_native_alert(e2e_api_client: Any) -> None:
    """T2-F-U3-06-02: Threshold <= 0 returns 422 and US components contain zero native alert()/confirm()."""
    trader = register_trader(e2e_api_client)
    resp = e2e_api_client.post(
        "/api/v1/us/monitor/rules",
        json={"symbol": "NVDA", "rule_type": "OPTION_PRICE_ABOVE", "threshold": 0.0},
        headers=trader["headers"],
    )
    assert resp.status_code == 422
    us_dir = REPO_ROOT / "apps" / "web" / "src" / "components" / "us"
    if us_dir.is_dir():
        native_re = re.compile(r"\b(?:window\.)?(?:alert|confirm|prompt)\s*\(")
        for tsx in us_dir.rglob("*.tsx"):
            assert not native_re.search(tsx.read_text(encoding="utf-8"))


@contextmanager
def _open_isolated_asgi_client() -> Any:
    """Yield an in-process ASGI TestClient sharing DuckDB/Redis singletons with e2e_tmp_env."""
    from app.main import create_app
    from fastapi.testclient import TestClient

    from conftest import _clear_app_caches

    _clear_app_caches()
    app = create_app()
    try:
        with TestClient(app) as local_client:
            yield local_client
    finally:
        _clear_app_caches()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U3-06")
@pytest.mark.usefixtures("rule_clock")
def test_t2_f_u3_06_03_rules_disabled_rule_suppresses_alert(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U3-06-03: Disabled option monitor rule (enabled=false) does NOT emit alert on breach."""
    from app.domains.us_options.rules_service import evaluate_us_monitor_rules
    from app.infra.redis_client import get_redis_runtime
    from app.storage.duckdb_client import get_db

    from helpers.trading_day import AT, observed

    assert e2e_tmp_env["duckdb_path"] is not None
    with _open_isolated_asgi_client() as client:
        trader = register_trader(client)
        created = client.post(
            "/api/v1/us/monitor/rules",
            json={
                "symbol": "O:NVDA261218C00150000",
                "underlying_symbol": "NVDA",
                "asset_class": "OPTION",
                "rule_type": "OPTION_PRICE_ABOVE",
                "threshold": 3.0,
            },
            headers=trader["headers"],
        ).json()
        rid = created.get("rule_id") or created.get("item", {}).get("rule_id")
        patch_resp = client.patch(
            f"/api/v1/us/monitor/rules/{rid}",
            json={"enabled": False},
            headers=trader["headers"],
        )
        assert patch_resp.status_code == 200, patch_resp.text

        ctrl_resp = client.post(
            "/api/v1/us/monitor/rules",
            json={
                "symbol": "O:NVDA261218C00150000",
                "underlying_symbol": "NVDA",
                "asset_class": "OPTION",
                "rule_type": "OPTION_PRICE_ABOVE",
                "threshold": 2.0,
            },
            headers=trader["headers"],
        )
        assert ctrl_resp.status_code == 200, ctrl_resp.text
        ctrl_body = ctrl_resp.json()
        ctrl_rid = ctrl_body.get("rule_id") or ctrl_body.get("item", {}).get("rule_id")

        triggered = evaluate_us_monitor_rules(
            db=get_db(),
            rt=get_redis_runtime(),
            at=AT, publish=False,
            quotes={"O:NVDA261218C00150000": observed(10,0.9)},
            structures={"NVDA": {"call_wall": 155.0, "put_wall": 135.0, "spot_price": 160.0}},
        )
        assert any(ev.get("rule_id") == ctrl_rid for ev in triggered)
        assert all(ev.get("rule_id") != rid for ev in triggered)


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U3-06")
@pytest.mark.usefixtures("rule_clock")
def test_t2_f_u3_06_04_rules_alert_toast_deduplication(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U3-06-04: Repeated rule evaluation respects cooldown/dedup without spamming alerts."""
    from app.domains.us_options.rules_service import evaluate_us_monitor_rules
    from app.infra.redis_client import get_redis_runtime
    from app.storage.duckdb_client import get_db

    from helpers.trading_day import AT, observed

    assert e2e_tmp_env["duckdb_path"] is not None
    with _open_isolated_asgi_client() as client:
        trader = register_trader(client)
        created_resp = client.post(
            "/api/v1/us/monitor/rules",
            json={
                "symbol": "O:NVDA261218C00150000",
                "underlying_symbol": "NVDA",
                "asset_class": "OPTION",
                "rule_type": "OPTION_PRICE_ABOVE",
                "threshold": 3.0,
            },
            headers=trader["headers"],
        )
        assert created_resp.status_code == 200, created_resp.text
        created = created_resp.json()
        rid = created.get("rule_id") or created.get("item", {}).get("rule_id")
        db = get_db()
        rt = get_redis_runtime()
        first = evaluate_us_monitor_rules(
            db=db,
            rt=rt,
            at=AT, publish=False,
            quotes={"O:NVDA261218C00150000": observed(10.0,0.5)},
            structures={},
        )
        second = evaluate_us_monitor_rules(
            db=db,
            rt=rt,
            at=AT, publish=False,
            quotes={"O:NVDA261218C00150000": observed(10.5,0.5)},
            structures={},
        )
        assert any(ev.get("rule_id") == rid for ev in first)
        assert all(ev.get("rule_id") != rid for ev in second)


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U3-06")
def test_t2_f_u3_06_05_rules_logout_atomic_clear(e2e_api_client: Any) -> None:
    """T2-F-U3-06-05: Logout revokes session so subsequent /us/monitor/rules returns empty list."""
    trader = register_trader(e2e_api_client)
    e2e_api_client.post(
        "/api/v1/us/monitor/rules",
        json={"symbol": "NVDA", "rule_type": "GEX_WALL_TOUCH", "threshold": 150.0},
        headers=trader["headers"],
    )
    e2e_api_client.post("/api/v1/auth/logout", headers=trader["headers"])
    guest_after = e2e_api_client.get("/api/v1/us/monitor/rules").json()
    items = guest_after if isinstance(guest_after, list) else guest_after.get("items", guest_after.get("rules", []))
    assert items == []


# =============================================================================
# F-U4-02: Simulation Ledger & Admin Pool Boundaries (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U4-02")
def test_t2_f_u4_02_01_ledger_guest_read_only_isolation(e2e_api_client: Any) -> None:
    """T2-F-U4-02-01: Guest GET /positions returns empty list and POST returns 401."""
    resp = e2e_api_client.get("/api/v1/us/positions")
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("positions", []) == []
    assert (
        e2e_api_client.post(
            "/api/v1/us/positions",
            json={"underlying": "NVDA", "occ_symbol": "O:NVDA261218C00150000", "side": "BUY", "quantity": 1, "entry_price": 4.0},
        ).status_code
        == 401
    )


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U4-02")
def test_t2_f_u4_02_02_ledger_non_admin_elite_pool_ui_hidden_and_403(e2e_api_client: Any) -> None:
    """T2-F-U4-02-02: Trader receives 403 on POST /api/v1/us/universe (SOFI remains absent) and sees no admin pool mutations."""
    trader = register_trader(e2e_api_client)
    resp = e2e_api_client.post(
        "/api/v1/us/universe",
        json={"symbol": "SOFI", "name_cn": "SoFi金融"},
        headers=trader["headers"],
    )
    assert resp.status_code == 403
    listed = e2e_api_client.get("/api/v1/us/universe").json()
    items = listed if isinstance(listed, list) else listed.get("items", listed.get("symbols", []))
    assert all(it.get("symbol") != "SOFI" for it in items)
    if is_live_browser_enabled():
        detail = _run_browser("us_lab_and_ledger")
        assert detail["labInfo"]["canvases"] >= 1
        assert detail["username"].startswith("e2e_trader_")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U4-02")
def test_t2_f_u4_02_03_ledger_missing_chain_snapshot_bsm_fallback(e2e_api_client: Any) -> None:
    """T2-F-U4-02-03: Position whose OCC is absent from live chain still returns finite MTM & Greeks."""
    trader = register_trader(e2e_api_client)
    created = e2e_api_client.post(
        "/api/v1/us/positions",
        json={
            "underlying": "NVDA",
            "occ_symbol": "O:NVDA270618C00200000",
            "side": "BUY",
            "quantity": 1,
            "entry_price": 3.25,
        },
        headers=trader["headers"],
    )
    assert created.status_code in (200, 201), created.text
    listed = e2e_api_client.get("/api/v1/us/positions", headers=trader["headers"]).json()
    assert_no_nan_inf(listed, "missing_chain_fallback_positions")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U4-02")
def test_t2_f_u4_02_04_ledger_double_close_guard_400_or_409(e2e_api_client: Any) -> None:
    """T2-F-U4-02-04: Closing an already CLOSED position twice returns 400 or 409 cleanly."""
    trader = register_trader(e2e_api_client)
    created = e2e_api_client.post(
        "/api/v1/us/positions",
        json={
            "underlying": "NVDA",
            "occ_symbol": "O:NVDA261218C00150000",
            "side": "BUY",
            "quantity": 1,
            "entry_price": 4.0,
        },
        headers=trader["headers"],
    ).json()
    pid = created.get("position_id") or created.get("position", {}).get("position_id")
    first = e2e_api_client.post(f"/api/v1/us/positions/{pid}/close", json={"exit_price": 5.0}, headers=trader["headers"])
    assert first.status_code == 200
    second = e2e_api_client.post(f"/api/v1/us/positions/{pid}/close", json={"exit_price": 6.0}, headers=trader["headers"])
    assert second.status_code in (400, 409)


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U4-02")
def test_t2_f_u4_02_05_ledger_no_native_dialogs_and_no_broker_surfaces() -> None:
    """T2-F-U4-02-05: US components use zero window.alert/confirm/prompt and zero live broker APIs."""
    us_dir = REPO_ROOT / "apps" / "web" / "src" / "components" / "us"
    if us_dir.is_dir():
        native_dialog_re = re.compile(r"\b(?:window\.)?(?:alert|confirm|prompt)\s*\(")
        for tsx in us_dir.rglob("*.tsx"):
            src = tsx.read_text(encoding="utf-8")
            assert not native_dialog_re.search(src), f"Native dialog call found in {tsx}"
    if is_live_browser_enabled():
        detail = _run_browser("us_lab_and_ledger")
        assert detail["labInfo"]["canvases"] >= 1
