"""Tier 3 Pairwise Full-Stack (API + WS + Headless Chrome CDP) Tests (T3-13 .. T3-20)."""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from typing import Any, Self

import pytest

from helpers.auth_helpers import register_trader
from helpers.contract_helpers import assert_no_nan_inf, validate_occ_symbol
from helpers.server_harness import (
    get_ws_us_options_url,
    is_live_browser_enabled,
    run_browser_scenario,
)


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
    """Open a WebSocket connection against ASGI TestClient or live server with .recv()/.send()."""
    live_api = os.environ.get("PGC_E2E_API_URL", "").strip()
    if live_api and not force_asgi:
        import websockets.sync.client as ws_sync

        return ws_sync.connect(get_ws_us_options_url(live_api, token=token), open_timeout=8)
    path = "/ws/us/options" + (f"?token={token}" if token else "")
    return _AsgiWsSessionAdapter(e2e_api_client.websocket_connect(path))


def _collect_until_types(
    ws: Any,
    expected_types: set[str],
    *,
    max_frames: int = 20,
    timeout_s: float = 10.0,
) -> list[dict[str, Any]]:
    """Collect non-heartbeat WS frames until all expected_types have arrived within bounded limits."""
    deadline = time.monotonic() + timeout_s
    collected: list[dict[str, Any]] = []
    seen_types: set[str] = set()
    for _ in range(max_frames):
        if time.monotonic() > deadline:
            break
        raw = ws.recv()
        msg = json.loads(raw) if isinstance(raw, str) else raw
        msg_type = msg.get("type")
        if msg_type == "heartbeat":
            continue
        collected.append(msg)
        if isinstance(msg_type, str):
            seen_types.add(msg_type)
        if expected_types.issubset(seen_types):
            break
    return collected


def _collect_until_type(
    ws: Any,
    expected_type: str,
    *,
    max_frames: int = 12,
    timeout_s: float = 10.0,
) -> list[dict[str, Any]]:
    """Collect non-heartbeat WS frames up to and including expected_type within bounded limits."""
    return _collect_until_types(ws, {expected_type}, max_frames=max_frames, timeout_s=timeout_s)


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


@pytest.mark.tier3
@pytest.mark.feature("F-U2-02")
@pytest.mark.feature("F-U3-03")
def test_t3_13_gex_structure_api_and_chart_overlay(e2e_api_client: Any) -> None:
    """T3-13: /options/NVDA/structure provides finite GEX walls/Max Pain matching K-Line & D3 GEX UI."""
    exp_resp = e2e_api_client.get("/api/v1/us/options/NVDA/expirations")
    assert exp_resp.status_code == 200, exp_resp.text
    exps_raw = exp_resp.json()
    exps = exps_raw if isinstance(exps_raw, list) else exps_raw.get("expirations", exps_raw.get("items", []))
    assert len(exps) >= 1
    target_exp = exps[0]["expiration"] if isinstance(exps[0], dict) else exps[0]

    struct_resp = e2e_api_client.get(
        "/api/v1/us/options/NVDA/structure",
        params={"expiration": target_exp},
    )
    assert struct_resp.status_code == 200, struct_resp.text
    structure = struct_resp.json()
    assert_no_nan_inf(structure, "t3_13_gex_structure")
    assert "per_strike" in structure and len(structure["per_strike"]) >= 1
    assert "total_net_gex" in structure
    assert "call_wall" in structure and "put_wall" in structure and "max_pain" in structure

    if is_live_browser_enabled():
        res = run_browser_scenario("us_options_desk")
        assert res["failed"] == 0


@pytest.mark.tier3
@pytest.mark.feature("F-U2-02")
@pytest.mark.feature("F-U3-06")
def test_t3_14_gex_wall_touch_rule_and_ws_delivery(e2e_api_client: Any) -> None:
    """T3-14: GEX_WALL_TOUCH rule created against call_wall delivers rule_triggered over /ws/us/options to owner."""
    struct_resp = e2e_api_client.get("/api/v1/us/options/NVDA/structure")
    assert struct_resp.status_code == 200
    call_wall = struct_resp.json().get("call_wall") or 155.0

    with _open_pubsub_ws_scope(e2e_api_client) as (client, redis_rt, force_asgi):
        trader = register_trader(client)
        create_resp = client.post(
            "/api/v1/us/monitor/rules",
            headers=trader["headers"],
            json={
                "symbol": "NVDA",
                "underlying_symbol": "NVDA",
                "asset_class": "EQUITY",
                "rule_type": "GEX_WALL_TOUCH",
                "threshold": float(call_wall),
                "note": "NVDA 触及 Call Wall 阻力墙",
            },
        )
        assert create_resp.status_code in (200, 201), create_resp.text
        rule = create_resp.json()

        # Clear auth cookies from shared client before opening unauthenticated ws_guest
        if hasattr(client, "cookies"):
            client.cookies.clear()

        with (
            _ws_connect_sync(client, token=trader["access_token"], force_asgi=force_asgi) as ws_owner,
            _ws_connect_sync(client, force_asgi=force_asgi) as ws_guest,
        ):
            owner_hello = json.loads(ws_owner.recv())
            guest_hello = json.loads(ws_guest.recv())
            assert owner_hello["type"] == "session_status"
            assert owner_hello["synthetic_ticks"] is False
            assert guest_hello["type"] == "session_status"
            assert guest_hello["synthetic_ticks"] is False

            redis_rt.publish_event(
                {
                    "type": "rule_triggered",
                    "target_user_id": trader["user"]["user_id"],
                    "synthetic_ticks": False,
                    "payload": {
                        "rule_id": rule["rule_id"],
                        "symbol": "NVDA",
                        "rule_type": "GEX_WALL_TOUCH",
                        "threshold": float(call_wall),
                    },
                },
                channel="pgc:us:alerts",
            )
            # Causal barrier: public tick after owner-scoped alert proves guest never receives rule_triggered
            redis_rt.publish_event(
                {
                    "type": "us_tick",
                    "synthetic_ticks": False,
                    "is_delayed": True,
                    "delay_minutes": 15,
                    "payload": {"symbol": "SPY", "price": 598.42},
                },
                channel="pgc:us:ticks",
            )

            owner_msgs = _collect_until_type(ws_owner, "rule_triggered")
            owner_alert = next(m for m in owner_msgs if m.get("type") == "rule_triggered")
            assert owner_alert["synthetic_ticks"] is False
            assert "target_user_id" not in owner_alert
            assert owner_alert["payload"]["rule_id"] == rule["rule_id"]

            guest_tick_msgs = _collect_until_type(ws_guest, "us_tick")
            ws_guest.send(json.dumps({"type": "ping"}))
            guest_pong_msgs = _collect_until_type(ws_guest, "pong")
            guest_msgs = [*guest_tick_msgs, *guest_pong_msgs]
            assert any(m.get("type") == "us_tick" for m in guest_tick_msgs)
            assert any(m.get("type") == "pong" for m in guest_pong_msgs)
            assert all(m.get("type") != "rule_triggered" for m in guest_msgs)


@pytest.mark.tier3
@pytest.mark.feature("F-U2-03")
@pytest.mark.feature("F-U3-04")
def test_t3_15_flow_detector_api_filtering_and_radar_ui(e2e_api_client: Any) -> None:
    """T3-15: /api/v1/us/flow supports underlying/min_premium/sentiment/vol_gt_oi_only filtering & radar UI."""
    resp = e2e_api_client.get(
        "/api/v1/us/flow",
        params={"underlying": "NVDA", "min_premium": 50000, "vol_gt_oi_only": False},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert_no_nan_inf(payload, "t3_15_flow")
    events = (
        payload["items"]
        if isinstance(payload, dict) and "items" in payload
        else (payload.get("events", []) if isinstance(payload, dict) else payload)
    )
    assert isinstance(events, list)
    for ev in events:
        assert ev.get("underlying") == "NVDA"
        assert float(ev.get("notional_usd", ev.get("notional", 0))) >= 50000

    impossible = e2e_api_client.get("/api/v1/us/flow", params={"min_premium": 999_999_999})
    assert impossible.status_code == 200
    imp_items = impossible.json()
    if isinstance(imp_items, dict):
        imp_items = imp_items.get("items", imp_items.get("events", []))
    assert imp_items == []

    if is_live_browser_enabled():
        res = run_browser_scenario("us_flow_radar")
        assert res["failed"] == 0


@pytest.mark.tier3
@pytest.mark.feature("F-U2-04")
@pytest.mark.feature("F-U4-02")
def test_t3_16_occ_chain_contract_to_ledger_mtm_and_portfolio_greeks(e2e_api_client: Any, monkeypatch) -> None:
    """T3-16: Recording an OCC leg from /options/NVDA/chain computes live MTM PnL and portfolio_greeks."""
    exps_raw = e2e_api_client.get("/api/v1/us/options/NVDA/expirations").json()
    exps = exps_raw if isinstance(exps_raw, list) else exps_raw.get("expirations", exps_raw.get("items", []))
    exp = exps[0]["expiration"] if isinstance(exps[0], dict) else exps[0]
    chain = e2e_api_client.get("/api/v1/us/options/NVDA/chain", params={"expiration": exp}).json()
    contracts = chain.get("contracts") or [*(chain.get("calls") or []), *(chain.get("puts") or [])]
    assert len(contracts) >= 1
    leg = contracts[0]
    assert validate_occ_symbol(leg["occ_symbol"])

    from app.domains.us_options import marks, positions_service

    from helpers.trading_day import AT, DecisionClock

    monkeypatch.setattr(positions_service, "datetime", DecisionClock)
    trader = register_trader(e2e_api_client)
    entry_px = max(0.5, float(leg.get("mid") or leg.get("last") or 2.0) - 0.5)
    create_pos = e2e_api_client.post(
        "/api/v1/us/positions",
        headers=trader["headers"],
        json={
            "underlying": "NVDA",
            "occ_symbol": leg["occ_symbol"],
            "side": "BUY",
            "quantity": 2,
            "entry_price": entry_px,
        },
    )
    assert create_pos.status_code in (200, 201), create_pos.text

    ledger = e2e_api_client.get("/api/v1/us/positions", headers=trader["headers"]).json()
    assert_no_nan_inf(ledger, "t3_16_positions_ledger")
    assert "portfolio_greeks" in ledger
    pg = ledger["portfolio_greeks"]
    assert pg["open_count"] == 1
    if chain.get("source_mode") == "historical":
        assert pg["marked_count"] == 0
        assert pg["total_unrealized_pnl"] is None and not pg["complete"]
        assert ledger["positions"][0]["mark_reason"] in {"历史快照", "报价早于开仓"}
    if not os.environ.get("PGC_E2E_API_URL", "").strip():
        # Supply an actual post-entry observation in the isolated process only.
        def fresh(book, symbol, expiry):
            assert (symbol, expiry) == ("NVDA", exp)
            book.now = AT
            after = {**leg, "quoted_at": AT.isoformat(), "mid": entry_px + 0.5,
                     "is_delayed": False, "delay_minutes": 0}
            return dict(
                underlying=symbol, expiration=expiry, as_of=AT.isoformat(),
                source_mode="advanced_live", trade_date=AT.date().isoformat(),
                is_delayed=False, delay_minutes=0,
                lookup={leg["occ_symbol"].removeprefix("O:"): after}
            )

        monkeypatch.setattr(marks.QuoteBook, "_fetch", fresh)
        ledger = e2e_api_client.get("/api/v1/us/positions", headers=trader["headers"]).json()
        pg = ledger["portfolio_greeks"]
        assert pg["marked_count"] == 1 and pg["complete"]
        assert pg["total_unrealized_pnl"] == pytest.approx(100)
        assert ledger["positions"][0]["unrealized_pnl"] == pytest.approx(100)
    for key in ("net_delta", "net_gamma", "net_theta", "net_vega", "total_unrealized_pnl"):
        assert key in pg and isinstance(pg[key], (int, float))
    assert len(ledger["positions"]) >= 1


@pytest.mark.tier3
@pytest.mark.browser
@pytest.mark.feature("F-U3-01")
@pytest.mark.feature("F-U3-03")
def test_t3_17_color_scheme_toggle_updates_kline_and_d3_gex_charts() -> None:
    """T3-17: Toggling red-up <-> green-up updates DOM tokens, K-line, and D3 GEX SVG bars in headless Chrome."""
    if not is_live_browser_enabled():
        pytest.skip("Browser check skipped because PGC_E2E_LIVE=1 / PGC_E2E_WEB_URL is not active.")
    res = run_browser_scenario("color_toggle_and_terminology")
    assert res["failed"] == 0
    assert res["results"][0]["detail"]["toggledColor"]["scheme"] == "green-up"


@pytest.mark.tier3
@pytest.mark.feature("F-U3-02")
@pytest.mark.feature("F-U3-05")
def test_t3_18_tchain_occ_contract_handoff_to_lab_and_saved_strategy(e2e_api_client: Any) -> None:
    """T3-18: Contract selected from T-chain simulates in /lab/simulate & saves via /api/v1/us/strategies."""
    exps_raw = e2e_api_client.get("/api/v1/us/options/NVDA/expirations").json()
    exps = exps_raw if isinstance(exps_raw, list) else exps_raw.get("expirations", exps_raw.get("items", []))
    exp = exps[0]["expiration"] if isinstance(exps[0], dict) else exps[0]
    chain = e2e_api_client.get("/api/v1/us/options/NVDA/chain", params={"expiration": exp}).json()
    contracts = chain.get("contracts") or [*(chain.get("calls") or []), *(chain.get("puts") or [])]
    call_leg = next(
        c for c in contracts
        if str(c.get("option_type") or c.get("contract_type") or "").lower() == "call"
    )

    leg_payload = {
        "occ_symbol": call_leg["occ_symbol"],
        "underlying": "NVDA",
        "expiration": call_leg["expiration"],
        "strike": float(call_leg["strike"]),
        "option_type": "call",
        "side": "BUY",
        "quantity": 1,
        "entry_price": float(call_leg.get("mid") or call_leg.get("ask") or 3.0),
        "iv": float(call_leg.get("iv") or call_leg.get("implied_volatility") or 0.45),
        "dte": max(1, int(chain.get("dte", 14))),
    }

    sim = e2e_api_client.post(
        "/api/v1/us/lab/simulate",
        json={"underlying": "NVDA", "spot_price": float(chain["spot_price"]), "legs": [leg_payload]},
    )
    assert sim.status_code == 200, sim.text
    assert_no_nan_inf(sim.json(), "t3_18_sim")

    trader = register_trader(e2e_api_client)
    saved = e2e_api_client.post(
        "/api/v1/us/strategies",
        headers=trader["headers"],
        json={
            "underlying": "NVDA",
            "strategy_name": "T链单腿看涨模板",
            "strategy_type": "LONG_CALL",
            "legs": [leg_payload],
            "notes": "从 T 型链一键载入沙盘测试",
        },
    )
    assert saved.status_code in (200, 201), saved.text
    listed_raw = e2e_api_client.get("/api/v1/us/strategies", headers=trader["headers"]).json()
    listed = listed_raw if isinstance(listed_raw, list) else listed_raw.get("items", listed_raw.get("strategies", []))
    assert any(s["strategy_name"] == "T链单腿看涨模板" for s in listed)


@pytest.mark.tier3
@pytest.mark.feature("F-U4-01")
@pytest.mark.feature("F-U3-05")
def test_t3_19_copilot_option_strategy_draft_loads_into_lab_simulate(e2e_api_client: Any) -> None:
    """T3-19: AI Copilot OptionStrategyDraft feeds straight into /api/v1/us/lab/simulate cleanly."""
    trader = register_trader(e2e_api_client)
    draft_resp = e2e_api_client.post(
        "/api/v1/us/copilot/strategy-draft",
        headers=trader["headers"],
        json={"underlying": "NVDA", "prompt": "NVDA 下周温和看涨到 155，单笔最大亏损不超过 500 美元"},
    )
    assert draft_resp.status_code == 200, draft_resp.text
    draft = draft_resp.json()
    assert_no_nan_inf(draft, "t3_19_draft")
    assert draft["underlying"] == "NVDA"
    assert len(draft["legs"]) >= 1
    for leg in draft["legs"]:
        occ = leg.get("occ_symbol") or leg.get("option_symbol") or ""
        assert validate_occ_symbol(occ)
        assert leg["side"] in ("BUY", "SELL")
        assert int(leg.get("quantity", leg.get("contracts", 0))) >= 1

    sim_resp = e2e_api_client.post(
        "/api/v1/us/lab/simulate",
        json={"underlying": "NVDA", "legs": draft["legs"], "iv_shift": -0.1, "dte_offset": 2},
    )
    assert sim_resp.status_code == 200, sim_resp.text
    assert_no_nan_inf(sim_resp.json(), "t3_19_draft_sim")


@pytest.mark.tier3
@pytest.mark.feature("F-U3-05")
@pytest.mark.feature("F-U4-02")
def test_t3_20_lab_multileg_spread_record_and_close_review(e2e_api_client: Any) -> None:
    """T3-20: Recording a 2-leg spread from Lab aggregates Greeks in ledger and closes cleanly with review_note."""
    trader = register_trader(e2e_api_client)
    exps_raw = e2e_api_client.get("/api/v1/us/options/NVDA/expirations").json()
    exps = exps_raw if isinstance(exps_raw, list) else exps_raw.get("expirations", exps_raw.get("items", []))
    exp = exps[0]["expiration"] if isinstance(exps[0], dict) else exps[0]
    chain = e2e_api_client.get("/api/v1/us/options/NVDA/chain", params={"expiration": exp}).json()
    raw_calls = chain.get("calls") or [
        c for c in (chain.get("contracts") or [])
        if str(c.get("option_type") or c.get("contract_type") or "").lower() == "call"
    ]
    calls = sorted(raw_calls, key=lambda x: float(x["strike"]))
    assert len(calls) >= 2
    low_c, high_c = calls[0], calls[1]

    rec_resp = e2e_api_client.post(
        "/api/v1/us/positions",
        headers=trader["headers"],
        json={
            "underlying": "NVDA",
            "legs": [
                {
                    "occ_symbol": low_c["occ_symbol"],
                    "underlying": "NVDA",
                    "side": "BUY",
                    "quantity": 1,
                    "entry_price": float(low_c.get("mid") or 5.0),
                },
                {
                    "occ_symbol": high_c["occ_symbol"],
                    "underlying": "NVDA",
                    "side": "SELL",
                    "quantity": 1,
                    "entry_price": float(high_c.get("mid") or 2.0),
                },
            ],
        },
    )
    assert rec_resp.status_code in (200, 201), rec_resp.text

    ledger = e2e_api_client.get("/api/v1/us/positions", headers=trader["headers"]).json()
    open_positions = [p for p in ledger["positions"] if p["status"] == "OPEN"]
    assert len(open_positions) >= 2
    assert_no_nan_inf(ledger["portfolio_greeks"], "t3_20_open_greeks")

    for pos in open_positions:
        close_resp = e2e_api_client.post(
            f"/api/v1/us/positions/{pos['position_id']}/close",
            headers=trader["headers"],
            json={"exit_price": float(pos["entry_price"]) + 0.5, "review_note": "垂直价差按计划止盈平仓"},
        )
        assert close_resp.status_code == 200, close_resp.text

    after_close = e2e_api_client.get("/api/v1/us/positions", headers=trader["headers"]).json()
    assert all(p["status"] == "CLOSED" for p in after_close["positions"])
    assert all("垂直价差按计划止盈平仓" in (p.get("review_note") or "") for p in after_close["positions"])

    if is_live_browser_enabled():
        res = run_browser_scenario("us_lab_and_ledger")
        assert res["failed"] == 0
