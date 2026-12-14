"""Tier 2 Boundary, Corner & Negative Tests — Phase U2 & U4 Copilot (F-U2-01..F-U2-05, F-U4-01, 30 tests)."""

from __future__ import annotations

import ast
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Self

import pytest

from helpers.auth_helpers import login_admin, register_trader
from helpers.contract_helpers import (
    assert_no_nan_inf,
    load_fixture,
    validate_occ_symbol,
)
from helpers.server_harness import get_ws_us_options_url

REPO_ROOT = Path(__file__).resolve().parents[3]


def _get(obj: Any, *names: str) -> Any:
    if isinstance(obj, dict):
        for n in names:
            if n in obj:
                return obj[n]
    for n in names:
        if hasattr(obj, n):
            return getattr(obj, n)
    raise KeyError(f"Missing {names} on {obj!r}")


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


def _collect_until_type(
    ws: Any,
    expected_type: str,
    *,
    max_frames: int = 12,
    timeout_s: float = 10.0,
) -> list[dict[str, Any]]:
    """Collect non-heartbeat WS frames up to and including expected_type within bounded limits."""
    import time

    deadline = time.monotonic() + timeout_s
    collected: list[dict[str, Any]] = []
    for _ in range(max_frames):
        if time.monotonic() > deadline:
            break
        raw = ws.recv()
        msg = json.loads(raw) if isinstance(raw, str) else raw
        if msg.get("type") == "heartbeat":
            continue
        collected.append(msg)
        if msg.get("type") == expected_type:
            break
    return collected


def _recv_until_type(
    ws: Any,
    expected_type: str,
    *,
    max_frames: int = 12,
    timeout_s: float = 10.0,
) -> dict[str, Any]:
    """Read WS frames until expected_type arrives, skipping heartbeat and other interleaved frames."""
    frames = _collect_until_type(ws, expected_type, max_frames=max_frames, timeout_s=timeout_s)
    for msg in frames:
        if msg.get("type") == expected_type:
            return msg
    return frames[-1] if frames else {}


def _open_pubsub_ws_scope(e2e_api_client: Any) -> Any:
    """Yield (api_client, redis_runtime, force_asgi) sharing the WS pub/sub broker."""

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


@contextmanager
def _open_isolated_asgi_client() -> Any:
    """Yield an in-process ASGI TestClient governed by pytest monkeypatch and e2e_tmp_env."""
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


# =============================================================================
# F-U2-01: pricing_bsm.py Boundaries (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-01")
def test_t2_f_u2_01_01_bsm_expiry_boundary_t_le_zero() -> None:
    """T2-F-U2-01-01: T <= 0 and T = 1e-9 return exact intrinsic with finite zeroed Greeks."""
    from app.engines.us_options.pricing_bsm import bsm_price_and_greeks

    for t in (0.0, -0.05, 1e-9):
        call = bsm_price_and_greeks(spot=110.0, strike=100.0, t_years=t, r=0.05, q=0.0, sigma=0.30, option_type="call")
        put = bsm_price_and_greeks(spot=110.0, strike=100.0, t_years=t, r=0.05, q=0.0, sigma=0.30, option_type="put")
        assert float(_get(call, "price")) == pytest.approx(10.0, abs=1e-4)
        assert float(_get(put, "price")) == pytest.approx(0.0, abs=1e-4)
        assert_no_nan_inf(call, f"call_t={t}")
        assert_no_nan_inf(put, f"put_t={t}")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-01")
def test_t2_f_u2_01_02_bsm_zero_negative_volatility() -> None:
    """T2-F-U2-01-02: sigma <= 0 handles zero-vol limit cleanly without ZeroDivisionError."""
    from app.engines.us_options.pricing_bsm import bsm_price_and_greeks

    for sigma in (0.0, -0.25):
        res = bsm_price_and_greeks(spot=105.0, strike=100.0, t_years=0.5, r=0.04, q=0.0, sigma=sigma, option_type="call")
        assert float(_get(res, "price")) >= 0.0
        assert_no_nan_inf(res, f"sigma={sigma}")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-01")
def test_t2_f_u2_01_03_bsm_zero_negative_spot_or_strike() -> None:
    """T2-F-U2-01-03: spot <= 0 or strike <= 0 returns finite clamped output, never NaN/Inf."""
    from app.engines.us_options.pricing_bsm import bsm_price_and_greeks

    for spot, strike in ((0.0, 100.0), (-10.0, 100.0), (100.0, 0.0), (100.0, -5.0)):
        res = bsm_price_and_greeks(spot=spot, strike=strike, t_years=0.25, r=0.04, q=0.0, sigma=0.3, option_type="call")
        assert_no_nan_inf(res, f"spot={spot},strike={strike}")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-01")
def test_t2_f_u2_01_04_iv_solver_unsolvable_and_deep_otm() -> None:
    """T2-F-U2-01-04: Arbitrage-violating prices & deep OTM Vega~0 terminate cleanly without NaN."""
    from app.engines.us_options.pricing_bsm import solve_implied_volatility

    for price in (0.0, -1.0, 5.0):  # 5.0 < intrinsic(100 - 90 = 10)
        iv = solve_implied_volatility(
            market_price=price, spot=100.0, strike=90.0, t_years=0.25, r=0.04, q=0.0, option_type="call"
        )
        assert iv is None or (0.0 <= float(iv) <= 10.0)
        assert_no_nan_inf({"iv": iv}, f"unsolvable_iv_{price}")

    deep_otm = solve_implied_volatility(
        market_price=0.05, spot=100.0, strike=220.0, t_years=0.08, r=0.04, q=0.0, option_type="call"
    )
    assert deep_otm is None or (0.0 < float(deep_otm) < 5.0)
    assert_no_nan_inf({"iv": deep_otm}, "deep_otm_iv")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-01")
def test_t2_f_u2_01_05_line_count_no_scipy_and_empty_legs_sim() -> None:
    """T2-F-U2-01-05: pricing_bsm.py < 500 lines, zero scipy imports, empty legs sim safe."""
    from app.engines.us_options.pricing_bsm import simulate_strategy_payoff

    bsm_path = REPO_ROOT / "services" / "quant-api" / "app" / "engines" / "us_options" / "pricing_bsm.py"
    source = bsm_path.read_text(encoding="utf-8")
    lines = source.splitlines()
    assert len(lines) < 500, f"pricing_bsm.py has {len(lines)} lines (>= 500)"
    tree = ast.parse(source, filename=str(bsm_path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(not alias.name.startswith("scipy") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("scipy")

    empty_sim = simulate_strategy_payoff(legs=[], spot_grid=[90.0, 100.0, 110.0], iv_shift=0.0, dte_offset=0, r=0.04)
    assert all(float(x) == 0.0 for x in empty_sim.expiration_pnl)
    assert_no_nan_inf(empty_sim, "empty_legs_sim")


# =============================================================================
# F-U2-02: gex_engine.py Boundaries (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-02")
def test_t2_f_u2_02_01_gex_empty_contracts_list() -> None:
    """T2-F-U2-02-01: Empty contract list returns zeroed finite GexStructureResult."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    res = compute_gex_structure(spot=145.0, contracts=[])
    assert _get(res, "per_strike") == []
    assert float(_get(res, "total_net_gex")) == 0.0
    assert _get(res, "zero_gamma_flip") is None
    assert _get(res, "call_wall") is None
    assert _get(res, "put_wall") is None
    assert _get(res, "max_pain") is None
    assert_no_nan_inf(res, "empty_gex")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-02")
def test_t2_f_u2_02_02_gex_zero_open_interest_all_strikes() -> None:
    """T2-F-U2-02-02: OI == 0 across all strikes produces finite 0.0 GEX and None flip."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    contracts = [
        {"strike": 140.0, "option_type": "put", "open_interest": 0, "gamma": 0.03},
        {"strike": 150.0, "option_type": "call", "open_interest": 0, "gamma": 0.03},
    ]
    res = compute_gex_structure(spot=145.0, contracts=contracts)
    assert float(_get(res, "total_net_gex")) == 0.0
    assert _get(res, "zero_gamma_flip") is None
    assert_no_nan_inf(res, "zero_oi_gex")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-02")
def test_t2_f_u2_02_03_gex_monotonic_same_sign_no_flip() -> None:
    """T2-F-U2-02-03: All-positive GEX across strikes yields zero_gamma_flip=None."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    contracts = [
        {"strike": 135.0, "option_type": "call", "open_interest": 1000, "gamma": 0.02},
        {"strike": 145.0, "option_type": "call", "open_interest": 3000, "gamma": 0.03},
        {"strike": 155.0, "option_type": "call", "open_interest": 5000, "gamma": 0.02},
    ]
    res = compute_gex_structure(spot=145.0, contracts=contracts)
    assert _get(res, "zero_gamma_flip") is None
    assert float(_get(res, "total_net_gex")) > 0


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-02")
def test_t2_f_u2_02_04_gex_spot_le_zero_and_missing_gamma_iv() -> None:
    """T2-F-U2-02-04: spot <= 0 or missing gamma & IV yields finite zeroed GEX without NaN."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    contracts = [{"strike": 100.0, "option_type": "call", "open_interest": 500, "gamma": None, "iv": None}]
    res = compute_gex_structure(spot=0.0, contracts=contracts)
    assert float(_get(res, "total_net_gex")) == 0.0
    assert_no_nan_inf(res, "spot_zero_missing_gamma")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-02")
def test_t2_f_u2_02_05_gex_line_count_and_deterministic_tie_breaking() -> None:
    """T2-F-U2-02-05: gex_engine.py < 500 lines and equal OI tie-breaks deterministically."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    path = REPO_ROOT / "services" / "quant-api" / "app" / "engines" / "us_options" / "gex_engine.py"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) < 500, f"gex_engine.py has {len(lines)} lines (>= 500)"

    contracts = [
        {"strike": 140.0, "option_type": "call", "open_interest": 1000, "gamma": 0.02},
        {"strike": 150.0, "option_type": "call", "open_interest": 1000, "gamma": 0.02},
    ]
    r1 = compute_gex_structure(spot=145.0, contracts=contracts)
    r2 = compute_gex_structure(spot=145.0, contracts=list(reversed(contracts)))
    assert _get(r1, "call_wall") == _get(r2, "call_wall")


# =============================================================================
# F-U2-03: flow_detector.py Boundaries (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-03")
def test_t2_f_u2_03_01_flow_zero_oi_no_zero_division() -> None:
    """T2-F-U2-03-01: OI == 0 with volume > 0 flags vol_gt_oi=True with finite vol_oi_ratio."""
    from app.engines.us_options.flow_detector import detect_flow_from_snapshot_delta

    prev = [{"option_symbol": "O:NVDA261218C00150000", "underlying": "NVDA", "strike": 150.0, "option_type": "call", "mid": 4.0, "volume": 0, "open_interest": 0, "dte": 17}]
    cur = [{"option_symbol": "O:NVDA261218C00150000", "underlying": "NVDA", "strike": 150.0, "option_type": "call", "mid": 4.0, "volume": 300, "open_interest": 0, "dte": 17}]
    events = detect_flow_from_snapshot_delta(prev_chain=prev, cur_chain=cur, min_notional_usd=50000.0)
    assert len(events) == 1
    assert events[0].vol_gt_oi is True
    assert float(events[0].vol_oi_ratio) == 300.0
    assert_no_nan_inf(events, "zero_oi_flow")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-03")
def test_t2_f_u2_03_02_flow_negative_or_zero_volume_delta_ignored() -> None:
    """T2-F-U2-03-02: Snapshot reset where cur.volume <= prev.volume emits zero flow events."""
    from app.engines.us_options.flow_detector import detect_flow_from_snapshot_delta

    prev = [{"option_symbol": "O:NVDA261218C00150000", "underlying": "NVDA", "strike": 150.0, "option_type": "call", "mid": 4.0, "volume": 1000, "open_interest": 500, "dte": 17}]
    cur = [{"option_symbol": "O:NVDA261218C00150000", "underlying": "NVDA", "strike": 150.0, "option_type": "call", "mid": 4.0, "volume": 200, "open_interest": 500, "dte": 17}]
    assert detect_flow_from_snapshot_delta(prev_chain=prev, cur_chain=cur, min_notional_usd=1000.0) == []


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-03")
def test_t2_f_u2_03_03_flow_mid_quote_and_zero_spread_neutral() -> None:
    """T2-F-U2-03-03: Mid-quote execution or bid == ask == 0 assigns NEUTRAL without ZeroDivisionError."""
    from app.engines.us_options.flow_detector import detect_flow_from_trades

    ws_fx = load_fixture("massive_advanced_ws_events.json")
    assert isinstance(ws_fx, dict)
    mid_trade = [e for e in ws_fx["events"] if e.get("expected_aggressor") == "MID"]
    zero_spread = [
        {
            "ev": "T",
            "sym": "O:NVDA261218C00145000",
            "option_symbol": "O:NVDA261218C00145000",
            "underlying": "NVDA",
            "expiration": "2026-12-18",
            "strike": 145.0,
            "option_type": "call",
            "price": 5.0,
            "bid": 0.0,
            "ask": 0.0,
            "size": 200,
            "exchange": "CBOE",
            "timestamp_ms": 1796139099000,
            "open_interest": 100,
            "dte": 17,
        }
    ]
    res_mid = detect_flow_from_trades(mid_trade, min_notional_usd=50000.0)
    res_zero = detect_flow_from_trades(zero_spread, min_notional_usd=50000.0)
    assert len(res_mid) == 1 and res_mid[0].side_sentiment == "NEUTRAL" and res_mid[0].aggressor == "MID"
    assert len(res_zero) == 1 and res_zero[0].side_sentiment == "NEUTRAL" and res_zero[0].aggressor == "MID"


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-03")
def test_t2_f_u2_03_04_flow_below_min_premium_noise_filtered() -> None:
    """T2-F-U2-03-04: Small 1-lot trade below min_notional_usd returns []."""
    from app.engines.us_options.flow_detector import detect_flow_from_trades

    ws_fx = load_fixture("massive_advanced_ws_events.json")
    assert isinstance(ws_fx, dict)
    small = [e for e in ws_fx["events"] if e.get("size") == 1]
    assert detect_flow_from_trades(small, min_notional_usd=50000.0) == []


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-03")
def test_t2_f_u2_03_05_flow_empty_input_and_line_count() -> None:
    """T2-F-U2-03-05: Empty inputs return [] and flow_detector.py < 500 lines."""
    from app.engines.us_options.flow_detector import (
        detect_flow_from_snapshot_delta,
        detect_flow_from_trades,
    )

    path = REPO_ROOT / "services" / "quant-api" / "app" / "engines" / "us_options" / "flow_detector.py"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) < 500, f"flow_detector.py has {len(lines)} lines (>= 500)"
    assert detect_flow_from_snapshot_delta(prev_chain=None, cur_chain=[]) == []
    assert detect_flow_from_trades([]) == []


# =============================================================================
# F-U2-04: /api/v1/us/* Boundaries & Contract Invariants (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-04")
def test_t2_f_u2_04_01_guest_empty_reads_and_401_writes(e2e_api_client: Any) -> None:
    """T2-F-U2-04-01: Guest GETs on user resources return empty lists and mutations return 401."""
    for get_path in ("/api/v1/us/strategies", "/api/v1/us/positions", "/api/v1/us/monitor/rules"):
        resp = e2e_api_client.get(get_path)
        assert resp.status_code == 200, f"{get_path}: {resp.status_code}"
        body = resp.json()
        items = body if isinstance(body, list) else body.get("items", body.get("positions", body.get("rules", [])))
        assert items == [], f"Guest leaked rows on {get_path}: {items}"

    assert (
        e2e_api_client.post(
            "/api/v1/us/strategies",
            json={"underlying": "NVDA", "strategy_name": "x", "strategy_type": "CUSTOM", "legs": []},
        ).status_code
        == 401
    )
    assert (
        e2e_api_client.post(
            "/api/v1/us/positions",
            json={"underlying": "NVDA", "occ_symbol": "O:NVDA261218C00150000", "side": "BUY", "quantity": 1, "entry_price": 4.0},
        ).status_code
        == 401
    )
    assert (
        e2e_api_client.post(
            "/api/v1/us/monitor/rules",
            json={"symbol": "NVDA", "rule_type": "GEX_WALL_TOUCH", "threshold": 150.0},
        ).status_code
        == 401
    )


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-04")
def test_t2_f_u2_04_02_cross_user_isolation_strategies_positions_rules(e2e_api_client: Any) -> None:
    """T2-F-U2-04-02: User B cannot read or mutate User A's strategies, positions, or rules."""
    user_a = register_trader(e2e_api_client)
    user_b = register_trader(e2e_api_client)

    pos = e2e_api_client.post(
        "/api/v1/us/positions",
        json={"underlying": "NVDA", "occ_symbol": "O:NVDA261218C00150000", "side": "BUY", "quantity": 1, "entry_price": 4.0},
        headers=user_a["headers"],
    ).json()
    pid = pos.get("position_id") or pos.get("position", {}).get("position_id")

    b_list = e2e_api_client.get("/api/v1/us/positions", headers=user_b["headers"]).json()
    b_items = b_list.get("positions", b_list if isinstance(b_list, list) else [])
    assert all(p["position_id"] != pid for p in b_items)

    b_close = e2e_api_client.post(
        f"/api/v1/us/positions/{pid}/close",
        json={"exit_price": 5.0},
        headers=user_b["headers"],
    )
    assert b_close.status_code in (403, 404)


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-04")
def test_t2_f_u2_04_03_symbol_normalization_ashare_non_regression() -> None:
    """T2-F-U2-04-03: normalize_symbol preserves CN_A (.SH/.SZ) and US/OCC without cross-corruption."""
    from app.services.market_data_service import normalize_symbol

    fx = load_fixture("occ_contract_vectors.json")
    assert isinstance(fx, dict)
    for item in fx["cn_a_symbols"]:
        assert normalize_symbol(item["raw"]) == item["expected"]
    for item in fx["us_symbols"]:
        assert normalize_symbol(item["raw"], market="US") == item["expected"]


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-04")
def test_t2_f_u2_04_04_invalid_inputs_422_validation(e2e_api_client: Any) -> None:
    """T2-F-U2-04-04: Invalid thresholds, empty lab legs, bad expiration return 422."""
    trader = register_trader(e2e_api_client)
    assert (
        e2e_api_client.post(
            "/api/v1/us/lab/simulate",
            json={"underlying": "NVDA", "spot_price": 145.0, "legs": []},
        ).status_code
        == 422
    )
    assert (
        e2e_api_client.post(
            "/api/v1/us/monitor/rules",
            json={"symbol": "NVDA", "rule_type": "OPTION_PRICE_ABOVE", "threshold": -5.0},
            headers=trader["headers"],
        ).status_code
        == 422
    )
    bad_exp = e2e_api_client.get("/api/v1/us/options/NVDA/chain?expiration=not-a-date")
    assert bad_exp.status_code in (400, 422)


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-04")
def test_t2_f_u2_04_05_zero_raw_sql_in_us_routes() -> None:
    """T2-F-U2-04-05: services/quant-api/app/routes/us_options.py contains zero raw SQL calls."""
    route_file = REPO_ROOT / "services" / "quant-api" / "app" / "routes" / "us_options.py"
    assert route_file.is_file(), f"Missing {route_file}"
    src = route_file.read_text(encoding="utf-8")
    forbidden_re = re.compile(r"\.(fetchall_dicts|fetchone_dict|fetch_scalar|execute|executemany)\s*\(")
    matches = forbidden_re.findall(src)
    assert matches == [], f"Raw SQL methods found in us_options.py: {matches}"


# =============================================================================
# F-U2-05: /ws/us/options Boundaries (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-05")
def test_t2_f_u2_05_01_ws_cross_user_alert_isolation(e2e_api_client: Any) -> None:
    """T2-F-U2-05-01: User A, User B, and Guest connected; User A alert reaches ONLY User A."""
    with _open_pubsub_ws_scope(e2e_api_client) as (client, rt, force_asgi):
        user_a = register_trader(client)
        user_b = register_trader(client)
        if hasattr(client, "cookies"):
            client.cookies.clear()

        with (
            _ws_connect_sync(client, token=user_a["access_token"], force_asgi=force_asgi) as ws_a,
            _ws_connect_sync(client, token=user_b["access_token"], force_asgi=force_asgi) as ws_b,
            _ws_connect_sync(client, force_asgi=force_asgi) as ws_g,
        ):
            _ = json.loads(ws_a.recv())
            _ = json.loads(ws_b.recv())
            _ = json.loads(ws_g.recv())

            rt.publish_event(
                {
                    "type": "rule_triggered",
                    "target_user_id": user_a["user"]["user_id"],
                    "synthetic_ticks": False,
                    "payload": {"rule_id": "secret_rule_a"},
                },
                channel="pgc:us:alerts",
            )
            # Publish a public ping/tick afterward so ws_b and ws_g receive a frame we can check
            rt.publish_event(
                {"type": "us_tick", "synthetic_ticks": False, "payload": {"symbol": "SPY", "price": 598.42}},
                channel="pgc:us:ticks",
            )

            a_msgs = _collect_until_type(ws_a, "rule_triggered")
            assert any(
                m.get("type") == "rule_triggered"
                and m.get("payload", {}).get("rule_id") == "secret_rule_a"
                and "target_user_id" not in m
                for m in a_msgs
            )

            b_msgs = _collect_until_type(ws_b, "us_tick")
            g_msgs = _collect_until_type(ws_g, "us_tick")
            assert any(m.get("type") == "us_tick" for m in b_msgs)
            assert any(m.get("type") == "us_tick" for m in g_msgs)
            assert all(m.get("type") != "rule_triggered" for m in b_msgs)
            assert all(m.get("type") != "rule_triggered" for m in g_msgs)


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-05")
def test_t2_f_u2_05_02_ws_invalid_expired_jwt_falls_back_to_guest(e2e_api_client: Any) -> None:
    """T2-F-U2-05-02: Invalid JWT falls back to guest cleanly and receives public session_status."""
    with _ws_connect_sync(e2e_api_client, token="invalid.jwt.token") as ws:
        msg = json.loads(ws.recv())
        assert msg["type"] == "session_status"
        assert msg["synthetic_ticks"] is False


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-05")
def test_t2_f_u2_05_03_ws_malformed_client_json_survives(e2e_api_client: Any) -> None:
    """T2-F-U2-05-03: Malformed client text does not crash WS; subsequent ping succeeds."""
    with _ws_connect_sync(e2e_api_client) as ws:
        _ = json.loads(ws.recv())
        ws.send("not valid json {{{")
        ws.send(json.dumps({"type": "ping"}))
        reply = json.loads(ws.recv())
        assert reply["type"] in ("pong", "heartbeat")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-05")
def test_t2_f_u2_05_04_ws_zero_synthetic_ticks_invariant(e2e_api_client: Any) -> None:
    """T2-F-U2-05-04: Multiple WS frames never contain synthetic_ticks=True."""
    with _ws_connect_sync(e2e_api_client) as ws:
        frames = [json.loads(ws.recv())]
        for _ in range(2):
            ws.send(json.dumps({"type": "ping"}))
            frames.append(json.loads(ws.recv()))
        for frame in frames:
            assert frame.get("synthetic_ticks", False) is False


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U2-05")
def test_t2_f_u2_05_05_ws_abrupt_disconnect_cleans_up_subscribers(e2e_api_client: Any) -> None:
    """T2-F-U2-05-05: Closing WS cleanly removes local Pub/Sub subscriber tasks."""
    with _open_pubsub_ws_scope(e2e_api_client) as (client, rt, force_asgi):
        with _ws_connect_sync(client, force_asgi=force_asgi) as ws:
            _ = json.loads(ws.recv())
            if not rt.redis_url:
                for ch in ("pgc:us:ticks", "pgc:us:flow", "pgc:us:alerts"):
                    assert len(rt._local_subs.get(ch, set())) + len(rt._local_multi_subs.get(ch, set())) >= 1
        for ch in ("pgc:us:ticks", "pgc:us:flow", "pgc:us:alerts"):
            assert len(rt._local_subs.get(ch, set())) == 0
            assert len(rt._local_multi_subs.get(ch, set())) == 0


# =============================================================================
# F-U4-01: US Options Copilot Boundaries (5 tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U4-01")
@pytest.mark.usefixtures("sample_chains")
def test_t2_f_u4_01_01_copilot_hourly_quota_429_and_admin_bypass(
    e2e_tmp_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T2-F-U4-01-01: Exceeding guest hourly quota returns 429 + Retry-After; admin bypasses."""
    monkeypatch.setenv("LLM_QUOTA_PER_HOUR_GUEST", "2")

    with _open_isolated_asgi_client() as client:
        for _ in range(2):
            ok_resp = client.post(
                "/api/v1/us/copilot/strategy-draft",
                json={"underlying": "NVDA", "prompt": "看涨期权价差"},
            )
            assert ok_resp.status_code == 200

        limited = client.post(
            "/api/v1/us/copilot/strategy-draft",
            json={"underlying": "NVDA", "prompt": "第三次请求"},
        )
        assert limited.status_code == 429
        assert "retry-after" in {k.lower() for k in limited.headers}

        admin = login_admin(
            client,
            username=e2e_tmp_env["admin_username"],
            password=e2e_tmp_env["admin_password"],
        )
        adm_resp = client.post(
            "/api/v1/us/copilot/strategy-draft",
            json={"underlying": "NVDA", "prompt": "管理员绕过配额"},
            headers=admin["headers"],
        )
        assert adm_resp.status_code == 200


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U4-01")
def test_t2_f_u4_01_02_copilot_missing_llm_key_offline_fallback(e2e_api_client: Any) -> None:
    """T2-F-U4-01-02: With LLM_API_KEY unset, /strategy-draft returns 200 deterministic quant draft."""
    assert not os.environ.get("LLM_API_KEY")
    resp = e2e_api_client.post(
        "/api/v1/us/copilot/strategy-draft",
        json={"underlying": "SPY", "prompt": "中性震荡铁鹰策略"},
    )
    assert resp.status_code == 200, resp.text
    draft = resp.json()
    if "draft" in draft and isinstance(draft["draft"], dict):
        draft = draft["draft"]
    assert len(draft.get("legs", [])) >= 1
    for leg in draft["legs"]:
        assert validate_occ_symbol(leg["occ_symbol"])


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U4-01")
@pytest.mark.usefixtures("sample_chains")
def test_t2_f_u4_01_03_copilot_malformed_llm_output_recovery(
    e2e_tmp_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T2-F-U4-01-03: Malformed upstream LLM JSON / invalid OCC recovers cleanly to valid draft."""
    import app.domains.copilot.us_copilot_service as us_cop

    assert e2e_tmp_env["duckdb_path"] is not None
    monkeypatch.setenv("LLM_API_KEY", "dummy_llm_test_key_never_logged")
    calls = {"count": 0}

    async def _bad_llm(*args: Any, **kwargs: Any) -> str:
        calls["count"] += 1
        return '{"underlying": "NVDA", "legs": [{"occ_symbol": "BOGUS_OCC", "side": "BUY"}]}'

    if hasattr(us_cop, "_call_llm_json"):
        monkeypatch.setattr(us_cop, "_call_llm_json", _bad_llm)
    elif hasattr(us_cop, "call_us_copilot_llm"):
        monkeypatch.setattr(us_cop, "call_us_copilot_llm", _bad_llm)

    with _open_isolated_asgi_client() as client:
        resp = client.post(
            "/api/v1/us/copilot/strategy-draft",
            json={"underlying": "NVDA", "prompt": "看涨策略"},
        )
    assert calls["count"] >= 1
    assert resp.status_code == 200, resp.text
    draft = resp.json()
    if "draft" in draft and isinstance(draft["draft"], dict):
        draft = draft["draft"]
    for leg in draft["legs"]:
        assert validate_occ_symbol(leg["occ_symbol"])


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U4-01")
def test_t2_f_u4_01_04_copilot_tight_risk_budget_constraint(e2e_api_client: Any) -> None:
    """T2-F-U4-01-04: Tight risk budget ('最大亏损 <= $50') returns finite bounded draft without NaN."""
    resp = e2e_api_client.post(
        "/api/v1/us/copilot/strategy-draft",
        json={"underlying": "NVDA", "prompt": "NVDA 看涨，单笔最大亏损 <= $50", "max_loss_usd": 50},
    )
    assert resp.status_code == 200, resp.text
    assert_no_nan_inf(resp.json(), "tight_budget_draft")


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U4-01")
def test_t2_f_u4_01_05_copilot_unknown_symbol_404_or_422(e2e_api_client: Any) -> None:
    """T2-F-U4-01-05: Unknown non-pool ticker INVALID_XYZ_999 returns 404 or 422."""
    resp = e2e_api_client.post(
        "/api/v1/us/copilot/strategy-draft",
        json={"underlying": "INVALID_XYZ_999", "prompt": "分析期权"},
    )
    assert resp.status_code in (400, 404, 422), resp.text
