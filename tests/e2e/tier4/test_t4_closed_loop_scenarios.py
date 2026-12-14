"""Tier 4 Real-World Closed-Loop E2E Scenarios (T4-01, T4-04, T4-05, T4-06, T4-07, T4-09, T4-10)."""

from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Self
from zoneinfo import ZoneInfo

import httpx
import pytest

from helpers.auth_helpers import login_admin, register_trader
from helpers.contract_helpers import (
    assert_no_nan_inf,
    load_fixture,
    scan_forbidden_terms,
    validate_occ_symbol,
)
from helpers.server_harness import get_ws_us_options_url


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


@pytest.mark.tier4
@pytest.mark.feature("F-U4-01")
@pytest.mark.feature("F-U3-05")
@pytest.mark.feature("F-U4-02")
@pytest.mark.feature("F-U2-04")
def test_t4_01_closed_loop_copilot_to_lab_to_ledger_close_review(e2e_api_client: Any) -> None:
    """T4-01: Register trader -> Copilot OptionStrategyDraft -> Lab simulate -> Record ledger -> Close & Review."""
    trader = register_trader(e2e_api_client)

    analyze_resp = e2e_api_client.post(
        "/api/v1/us/copilot/analyze",
        headers=trader["headers"],
        json={"underlying": "NVDA", "question": "分析当前 GEX 墙位与偏度结构"},
    )
    assert analyze_resp.status_code == 200, analyze_resp.text
    analysis = analyze_resp.json()
    assert_no_nan_inf(analysis, "t4_01_analyze")
    analysis_text = analysis.get("summary") or analysis.get("analysis") or str(analysis)
    assert scan_forbidden_terms(str(analysis_text), scope="global") == []

    draft_resp = e2e_api_client.post(
        "/api/v1/us/copilot/strategy-draft",
        headers=trader["headers"],
        json={"underlying": "NVDA", "prompt": "NVDA 看涨至 155，单笔最大亏损 <= $500"},
    )
    assert draft_resp.status_code == 200, draft_resp.text
    draft = draft_resp.json()
    assert len(draft["legs"]) >= 1
    for leg in draft["legs"]:
        occ = leg.get("occ_symbol") or leg.get("option_symbol") or ""
        assert validate_occ_symbol(occ)

    sim_resp = e2e_api_client.post(
        "/api/v1/us/lab/simulate",
        json={"underlying": "NVDA", "legs": draft["legs"], "iv_shift": -0.15, "dte_offset": 3},
    )
    assert sim_resp.status_code == 200, sim_resp.text
    assert_no_nan_inf(sim_resp.json(), "t4_01_lab_sim")

    rec_resp = e2e_api_client.post(
        "/api/v1/us/positions",
        headers=trader["headers"],
        json={
            "underlying": "NVDA",
            "legs": [
                {
                    "occ_symbol": leg.get("occ_symbol") or leg.get("option_symbol"),
                    "underlying": "NVDA",
                    "side": leg["side"],
                    "quantity": leg.get("quantity", leg.get("contracts", 1)),
                    "entry_price": float(leg.get("entry_price") or leg.get("premium") or 3.0),
                }
                for leg in draft["legs"]
            ],
        },
    )
    assert rec_resp.status_code in (200, 201), rec_resp.text

    ledger_open = e2e_api_client.get("/api/v1/us/positions", headers=trader["headers"]).json()
    assert_no_nan_inf(ledger_open, "t4_01_ledger_open")
    open_rows = [p for p in ledger_open["positions"] if p["status"] == "OPEN"]
    assert len(open_rows) == len(draft["legs"])
    pg = ledger_open["portfolio_greeks"]
    assert all(k in pg for k in ("net_delta", "net_gamma", "net_theta", "net_vega", "total_unrealized_pnl"))

    for pos in open_rows:
        close_resp = e2e_api_client.post(
            f"/api/v1/us/positions/{pos['position_id']}/close",
            headers=trader["headers"],
            json={"exit_price": float(pos["entry_price"]) + 0.4, "review_note": "T4-01 闭环复盘"},
        )
        assert close_resp.status_code == 200, close_resp.text

    ledger_closed = e2e_api_client.get("/api/v1/us/positions", headers=trader["headers"]).json()
    assert all(p["status"] == "CLOSED" for p in ledger_closed["positions"])
    closed = ledger_closed["portfolio_greeks"]
    assert closed["open_count"] == closed["marked_count"] == closed["greeks_count"] == 0
    assert not closed["complete"]
    assert all(closed[key] is None for key in (
        "net_delta", "net_gamma", "net_theta", "net_vega", "total_unrealized_pnl"
    ))
    assert len(ledger_closed["positions"]) == len(open_rows)
    for row in ledger_closed["positions"]:
        sign = 1 if row["side"] == "BUY" else -1
        assert row["realized_pnl"] == pytest.approx(sign * 40 * row["contracts"])
    assert all(p["review_note"] == "T4-01 闭环复盘" for p in ledger_closed["positions"])


@pytest.mark.tier4
@pytest.mark.feature("F-U1-04")
@pytest.mark.feature("F-U1-02")
@pytest.mark.feature("F-U2-05")
@pytest.mark.feature("F-U3-04")
def test_t4_04_starter_delayed_vs_advanced_live_zero_fake_ticks(
    e2e_api_client: Any,
) -> None:
    """T4-04: Starter mode vs Advanced live mode propagation, 403 degradation, and zero synthetic ticks."""
    q1 = e2e_api_client.get("/api/v1/us/quotes/SPY")
    assert q1.status_code == 200, q1.text
    q2 = e2e_api_client.get("/api/v1/us/quotes/SPY")
    assert q2.status_code == 200
    d1, d2 = q1.json(), q2.json()
    assert_no_nan_inf(d1, "t4_04_spy_quote")
    assert d1.get("is_delayed") is True
    assert d1.get("delay_minutes") == 15
    # Determinism: offline/starter quote does NOT fabricate jitter between consecutive calls
    assert d1.get("price") == d2.get("price")

    flow_resp = e2e_api_client.get("/api/v1/us/flow")
    assert flow_resp.status_code == 200
    assert_no_nan_inf(flow_resp.json(), "t4_04_flow")

    with _ws_connect_sync(e2e_api_client) as ws:
        msgs = _collect_until_type(ws, "session_status")
        status_msg = next(m for m in msgs if m.get("type") == "session_status")
        assert status_msg["type"] == "session_status"
        assert status_msg["synthetic_ticks"] is False
        assert status_msg["is_delayed"] is True
        assert status_msg["delay_minutes"] == 15

    from app.config import Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from app.engines.us_options.flow_detector import detect_flow_from_trades
    from pydantic import SecretStr

    adv_fixture = load_fixture("massive_advanced_ws_events.json")
    assert isinstance(adv_fixture, dict)
    trade_events = [
        {**e, "option_symbol": e.get("option_symbol") or e.get("sym")}
        for e in adv_fixture["events"]
        if e.get("ev") == "T"
    ]
    flows = detect_flow_from_trades(trade_events, min_notional_usd=50_000.0, is_delayed=False)
    assert any(f.flow_tag == "SWEEP" and f.is_delayed is False for f in flows)

    class _DenyWs:
        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def send(self, _msg: str) -> None:
            return None

        async def recv(self) -> str:
            return json.dumps([{"ev": "status", "status": "auth_failed", "message": "HTTP 403 OPRA entitlement required"}])

    def _http_handler(request: httpx.Request) -> httpx.Response:
        if "/v2/snapshot/" in str(request.url):
            return httpx.Response(403, json={"status": "ERROR", "message": "Forbidden"})
        return httpx.Response(
            200,
            json={"results": [{"o": 595.1, "c": 598.42, "v": 42850120, "t": 1796139000000}]},
        )

    cfg = Settings(
        massive_api_key=SecretStr("ephemeral_secret_never_log"),
        massive_tier="auto",
    )
    http_client = httpx.Client(transport=httpx.MockTransport(_http_handler))
    adapter = MassiveAdapter(
        settings=cfg,
        http_client=http_client,
        ws_connect_fn=lambda _url: _DenyWs(),
    )
    try:
        streamed = asyncio.run(_drain_stream(adapter))
        assert streamed == []
        degraded = adapter.get_underlying_quote("SPY")
        assert degraded.is_delayed is True
        assert degraded.source_mode == "starter_delayed"
        assert "ephemeral_secret_never_log" not in repr(adapter)
        assert "ephemeral_secret_never_log" not in json.dumps(adapter.status_summary())
    finally:
        adapter.close()
        http_client.close()


async def _drain_stream(adapter: Any) -> list[Any]:
    return [ev async for ev in adapter.stream_live_events(["SPY"])]


@pytest.mark.tier4
@pytest.mark.feature("F-U2-04")
@pytest.mark.feature("F-U2-05")
@pytest.mark.feature("F-U3-06")
@pytest.mark.feature("F-U1-02")
@pytest.mark.usefixtures("rule_clock")
def test_t4_05_option_monitor_rule_eval_to_live_ws_alert(
    e2e_api_client: Any,
    e2e_tmp_env: dict[str, Any],
) -> None:
    """T4-05: Option rule creation -> worker evaluation -> pgc:us:alerts -> owner WS receives, guest does not."""
    occ = "O:NVDA261218C00150000"

    def _create_rules(api_client: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        tr = register_trader(api_client)
        r1 = api_client.post(
            "/api/v1/us/monitor/rules",
            headers=tr["headers"],
            json={
                "symbol": occ,
                "underlying_symbol": "NVDA",
                "asset_class": "OPTION",
                "rule_type": "OPTION_PRICE_ABOVE",
                "threshold": 4.2,
                "note": "看涨期权突破 4.2",
            },
        )
        assert r1.status_code in (200, 201), r1.text
        r2 = api_client.post(
            "/api/v1/us/monitor/rules",
            headers=tr["headers"],
            json={
                "symbol": "NVDA",
                "underlying_symbol": "NVDA",
                "asset_class": "EQUITY",
                "rule_type": "GEX_WALL_TOUCH",
                "threshold": 155.0,
                "note": "触及 Call Wall",
            },
        )
        assert r2.status_code in (200, 201), r2.text
        listed = api_client.get("/api/v1/us/monitor/rules", headers=tr["headers"])
        assert listed.status_code == 200, listed.text
        listed_body = listed.json()
        listed_rows = listed_body if isinstance(listed_body, list) else listed_body.get("items", listed_body.get("rules", []))
        assert any(row.get("rule_id") == r1.json()["rule_id"] for row in listed_rows)
        return tr, r1.json()

    live_api = os.environ.get("PGC_E2E_API_URL", "").strip()
    live_trader: dict[str, Any] | None = None
    live_rule1: dict[str, Any] | None = None
    if live_api:
        live_trader, live_rule1 = _create_rules(e2e_api_client)
        with _ws_connect_sync(e2e_api_client, token=live_trader["access_token"]) as ws_live:
            hello_msgs = _collect_until_type(ws_live, "session_status")
            hello = next(m for m in hello_msgs if m.get("type") == "session_status")
            assert hello["synthetic_ticks"] is False
            ws_live.send(json.dumps({"type": "ping"}))
            pong_msgs = _collect_until_type(ws_live, "pong")
            assert any(m.get("type") == "pong" for m in pong_msgs)
        if hasattr(e2e_api_client, "cookies"):
            e2e_api_client.cookies.clear()

    from app.config import DEFAULT_SCHEMA_PATH, get_settings
    from app.connectors.us_market.base import (
        UsBar,
        UsExpirationMeta,
        USMarketAdapter,
        UsOptionChainSnapshot,
        UsOptionContract,
        UsQuoteSnapshot,
    )
    from app.domains.us_options.rules_service import evaluate_us_monitor_rules
    from app.infra.redis_client import US_TICK_CHANNEL
    from app.storage.duckdb_client import DuckDBClient, get_db
    from app.storage.us_duckdb_client import UsDuckDBClient
    from worker.config import WorkerSettings
    from worker.us_main import build_default_us_hooks, run_us_once
    from worker.us_session import get_us_market_session

    from helpers.trading_day import AT, observed

    regular_dt = AT
    session_info = get_us_market_session(regular_dt)
    assert session_info.session == "REGULAR"
    assert session_info.is_market_open is True

    class _RuleStubAdapter(USMarketAdapter):
        def get_underlying_quote(self, symbol: str) -> UsQuoteSnapshot:
            return UsQuoteSnapshot(
                symbol=symbol, price=145.0, is_delayed=False, delay_minutes=0,
                source_mode="advanced_live", timestamp_et=regular_dt.isoformat()
            )

        def get_underlying_bars(self, symbol: str, period: str = "day", limit: int = 120) -> list[UsBar]:
            return []

        def get_option_expirations(self, underlying: str) -> list[UsExpirationMeta]:
            if underlying.upper() != "NVDA":
                return []
            return [UsExpirationMeta(expiration="2026-12-18", dte=17, is_monthly=True, contract_count=1)]

        def get_option_chain(self, underlying: str, expiration: str) -> UsOptionChainSnapshot:
            calls = (
                [
                    UsOptionContract(
                        occ_symbol=occ,
                        underlying=underlying,
                        expiration=expiration,
                        contract_type="call",
                        strike=150.0,
                        bid=4.80,
                        ask=4.90,
                        quoted_at=regular_dt.isoformat(),
                        traded_at=regular_dt.isoformat(),
                        is_delayed=False,
                        delay_minutes=0,
                        mid=4.85,
                        last=4.85,
                    )
                ]
                if underlying.upper() == "NVDA"
                else []
            )
            return UsOptionChainSnapshot(
                underlying=underlying,
                expiration=expiration,
                spot_price=145.0,
                as_of=regular_dt.isoformat(),
                trade_date=regular_dt.date().isoformat(),
                source_mode="advanced_live",
                is_delayed=False,
                delay_minutes=0,
                calls=calls,
                puts=[],
            )

        async def stream_live_events(self, symbols: Any, *, stop_event: Any = None) -> Any:
            if False:
                yield

    with _open_pubsub_ws_scope(e2e_api_client) as (client, redis_rt, force_asgi):
        if client is e2e_api_client and live_trader is not None and live_rule1 is not None:
            trader, rule1 = live_trader, live_rule1
        else:
            trader, rule1 = _create_rules(client)

        # Clear auth cookies from shared client before opening unauthenticated ws_guest
        if hasattr(client, "cookies"):
            client.cookies.clear()

        cfg = get_settings()
        us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], e2e_tmp_env["us_parquet_dir"])
        local_cn_db: DuckDBClient | None = None
        try:
            with (
                _ws_connect_sync(client, token=trader["access_token"], force_asgi=force_asgi) as ws_owner,
                _ws_connect_sync(client, force_asgi=force_asgi) as ws_guest,
            ):
                owner_hello = next(
                    m for m in _collect_until_type(ws_owner, "session_status") if m.get("type") == "session_status"
                )
                guest_hello = next(
                    m for m in _collect_until_type(ws_guest, "session_status") if m.get("type") == "session_status"
                )
                assert owner_hello["synthetic_ticks"] is False
                assert guest_hello["synthetic_ticks"] is False

                target_db = get_db()
                if not force_asgi and target_db.fetchone_dict(
                    "SELECT rule_id FROM monitor_rules WHERE rule_id = ?",
                    [rule1["rule_id"]],
                ) is None:
                    # External server with shared Redis & separate DuckDB: evaluate against local DuckDB mirror
                    local_cn_db = DuckDBClient(e2e_tmp_env["duckdb_path"], DEFAULT_SCHEMA_PATH)
                    local_cn_db.execute(
                        "INSERT OR IGNORE INTO users (user_id, username, password_hash, display_name, role, status) "
                        "VALUES (?, ?, 'hash', 'trader', 'trader', 'active')",
                        [trader["user"]["user_id"], trader["user"]["username"]],
                    )
                    local_cn_db.execute(
                        "INSERT OR IGNORE INTO monitor_rules "
                        "(rule_id, user_id, market, asset_class, symbol, underlying_symbol, name, rule_type, threshold, note, enabled) "
                        "VALUES (?, ?, 'US', 'OPTION', ?, 'NVDA', ?, 'OPTION_PRICE_ABOVE', 4.2, '看涨期权突破 4.2', TRUE)",
                        [rule1["rule_id"], trader["user"]["user_id"], occ, occ],
                    )
                    target_db = local_cn_db

                hooks = build_default_us_hooks(target_db, cfg, redis_rt)
                summary = run_us_once(
                    target_db,
                    us_db,
                    cfg,
                    WorkerSettings(),
                    adapter=_RuleStubAdapter(),
                    redis_runtime=redis_rt,
                    hooks=hooks,
                    now_utc=regular_dt,
                )
                assert summary["rules_triggered"] == 1

                # Confirm cooldown prevents duplicate alert immediately after evaluation
                dup_hits = evaluate_us_monitor_rules(
                    target_db,
                    at=regular_dt,
                    quotes={occ: observed(5.1, 0.45)},
                    structures={"NVDA": {"spot_price": 145.0}},
                    rt=redis_rt,
                    publish=True,
                )
                assert all(h["rule_id"] != rule1["rule_id"] for h in dup_hits)

                # Causal barrier: public tick after owner-scoped alert proves guest never receives rule_triggered
                redis_rt.publish_event(
                    {
                        "type": "us_tick",
                        "synthetic_ticks": False,
                        "is_delayed": True,
                        "delay_minutes": 15,
                        "payload": {"symbol": "SPY", "price": 598.42},
                    },
                    channel=US_TICK_CHANNEL,
                )

                owner_msgs = _collect_until_type(ws_owner, "rule_triggered", max_frames=80)
                owner_alert = next(m for m in owner_msgs if m.get("type") == "rule_triggered")
                assert owner_alert["synthetic_ticks"] is False
                assert "target_user_id" not in owner_alert
                assert owner_alert["payload"]["rule_id"] == rule1["rule_id"]

                guest_tick_msgs = _collect_until_type(ws_guest, "us_tick", max_frames=80)
                ws_guest.send(json.dumps({"type": "ping"}))
                guest_pong_msgs = _collect_until_type(ws_guest, "pong", max_frames=80)
                guest_msgs = [*guest_tick_msgs, *guest_pong_msgs]
                assert any(m.get("type") == "us_tick" for m in guest_tick_msgs)
                assert any(m.get("type") == "pong" for m in guest_pong_msgs)
                assert all(m.get("type") != "rule_triggered" for m in guest_msgs)
        finally:
            if local_cn_db is not None:
                local_cn_db.close()
            us_db.close()


@pytest.mark.tier4
@pytest.mark.feature("F-U1-05")
@pytest.mark.feature("F-U1-03")
@pytest.mark.feature("F-U1-06")
@pytest.mark.feature("F-U3-02")
def test_t4_06_admin_elite_pool_worker_duckdb_parquet_refresh(
    e2e_api_client: Any,
    e2e_tmp_env: dict[str, Any],
) -> None:
    """T4-06: Admin adds ORCL -> worker ingestion persists US DuckDB & Parquet -> API serves ORCL -> Admin cleans up."""
    admin = login_admin(e2e_api_client)
    add_resp = e2e_api_client.post(
        "/api/v1/us/universe",
        headers=admin["headers"],
        json={"symbol": "ORCL", "name_cn": "甲骨文", "sector": "企业软件", "asset_class": "EQUITY"},
    )
    assert add_resp.status_code in (200, 201), add_resp.text

    try:
        from app.connectors.us_market.base import (
            UsOptionChainSnapshot,
            UsOptionContract,
            UsQuoteSnapshot,
        )
        from app.storage.us_duckdb_client import UsDuckDBClient
        from worker.us_main import _archive_eod_snapshot

        us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], e2e_tmp_env["us_parquet_dir"])
        try:
            chain_fixture = load_fixture("massive_starter_chain_nvda.json")
            assert isinstance(chain_fixture, dict)
            calls: list[UsOptionContract] = []
            puts: list[UsOptionContract] = []
            for c in chain_fixture["contracts"]:
                model = UsOptionContract(
                    occ_symbol=c["occ_symbol"].replace("O:NVDA", "O:ORCL"),
                    underlying="ORCL",
                    expiration=c["expiration"],
                    contract_type=c["option_type"],
                    strike=c["strike"],
                    bid=c["bid"],
                    ask=c["ask"],
                    mid=c["mid"],
                    last=c["last"],
                    volume=c["volume"],
                    open_interest=c["open_interest"],
                    implied_volatility=c.get("iv"),
                    delta=c.get("delta"),
                    gamma=c.get("gamma"),
                    theta=c.get("theta"),
                    vega=c.get("vega"),
                    is_delayed=True,
                    delay_minutes=15,
                )
                if c["option_type"] == "call":
                    calls.append(model)
                else:
                    puts.append(model)

            orcl_quote = UsQuoteSnapshot(
                symbol="ORCL",
                price=182.50,
                prev_close=180.00,
                change=2.50,
                pct_chg=1.3889,
                volume=9500000,
                is_delayed=True,
                delay_minutes=15,
                source_mode="starter_delayed",
            )
            orcl_chain = UsOptionChainSnapshot(
                underlying="ORCL",
                expiration=chain_fixture["expiration"],
                spot_price=182.50,
                is_delayed=True,
                delay_minutes=15,
                source_mode="starter_delayed",
                calls=calls,
                puts=puts,
            )
            res = _archive_eod_snapshot(
                us_db=us_db,
                trade_date="2026-12-01",
                quotes=[orcl_quote],
                chains=[orcl_chain],
            )
            assert res["daily_rows"] == 1
            assert res["chain_rows"] >= 1
            assert len(list(e2e_tmp_env["us_parquet_dir"].rglob("*.parquet"))) >= 1
            pq_rows = us_db.read_parquet_table("us_option_chain_eod", month_ym="2026-12")
            assert any(r["underlying"] == "ORCL" for r in pq_rows)
        finally:
            us_db.close()

        q_resp = e2e_api_client.get("/api/v1/us/quotes/ORCL")
        assert q_resp.status_code == 200, q_resp.text
        assert_no_nan_inf(q_resp.json(), "t4_06_orcl_quote")
    finally:
        del_resp = e2e_api_client.delete("/api/v1/us/universe/ORCL", headers=admin["headers"])
        assert del_resp.status_code == 200


@pytest.mark.tier4
@pytest.mark.feature("F-U1-05")
@pytest.mark.feature("F-U2-04")
@pytest.mark.feature("F-U3-06")
@pytest.mark.feature("F-U4-02")
def test_t4_07_guest_readonly_isolation_and_rbac_rejection(e2e_api_client: Any) -> None:
    """T4-07: Guest reads public US endpoints (200) & gets [] on private GETs + 401 on writes; Trader gets 403 on admin & 404/403 cross-user."""
    # Guest public reads
    assert e2e_api_client.get("/api/v1/us/universe").status_code == 200
    assert e2e_api_client.get("/api/v1/us/quotes/NVDA").status_code == 200
    assert e2e_api_client.get("/api/v1/us/flow").status_code == 200

    # Guest user-scoped reads must be empty (never leak demo user)
    g_strat = e2e_api_client.get("/api/v1/us/strategies")
    assert g_strat.status_code == 200
    g_strat_body = g_strat.json()
    g_strat_rows = g_strat_body if isinstance(g_strat_body, list) else g_strat_body.get("items", g_strat_body.get("strategies", []))
    assert g_strat_rows == []
    g_pos = e2e_api_client.get("/api/v1/us/positions")
    assert g_pos.status_code == 200
    pos_body = g_pos.json()
    pos_list = pos_body["positions"] if isinstance(pos_body, dict) else pos_body
    assert pos_list == []
    g_rules = e2e_api_client.get("/api/v1/us/monitor/rules")
    assert g_rules.status_code == 200
    g_rules_body = g_rules.json()
    g_rules_rows = g_rules_body if isinstance(g_rules_body, list) else g_rules_body.get("items", g_rules_body.get("rules", []))
    assert g_rules_rows == []

    # Guest mutations must return 401
    assert e2e_api_client.post("/api/v1/us/strategies", json={"underlying": "NVDA", "strategy_name": "x", "strategy_type": "CUSTOM", "legs": []}).status_code == 401
    assert e2e_api_client.post("/api/v1/us/positions", json={"underlying": "NVDA", "occ_symbol": "O:NVDA261218C00150000", "side": "BUY", "quantity": 1, "entry_price": 4.0}).status_code == 401
    assert e2e_api_client.post("/api/v1/us/monitor/rules", json={"symbol": "NVDA", "rule_type": "GEX_WALL_TOUCH", "threshold": 150.0}).status_code == 401
    assert e2e_api_client.post("/api/v1/us/universe", json={"symbol": "SOFI", "name_cn": "SoFi科技", "sector": "金融科技", "asset_class": "EQUITY"}).status_code == 401

    # Trader A vs Trader B isolation + Admin RBAC 403
    trader_a = register_trader(e2e_api_client)
    trader_b = register_trader(e2e_api_client)

    pos_a = e2e_api_client.post(
        "/api/v1/us/positions",
        headers=trader_a["headers"],
        json={"underlying": "NVDA", "occ_symbol": "O:NVDA261218C00150000", "side": "BUY", "quantity": 1, "entry_price": 4.0},
    )
    assert pos_a.status_code in (200, 201), pos_a.text
    pos_id = pos_a.json()["position_id"] if "position_id" in pos_a.json() else pos_a.json()["positions"][0]["position_id"]

    # Trader B cannot see or close Trader A's position
    b_list = e2e_api_client.get("/api/v1/us/positions", headers=trader_b["headers"]).json()
    b_rows = b_list["positions"] if isinstance(b_list, dict) else b_list
    assert all(p["position_id"] != pos_id for p in b_rows)
    b_close = e2e_api_client.post(
        f"/api/v1/us/positions/{pos_id}/close",
        headers=trader_b["headers"],
        json={"exit_price": 5.0, "review_note": "越权尝试"},
    )
    assert b_close.status_code in (403, 404)

    # Non-admin Trader gets 403 on all /api/v1/us/universe write endpoints
    assert e2e_api_client.post("/api/v1/us/universe", headers=trader_a["headers"], json={"symbol": "SOFI", "name_cn": "SoFi科技", "sector": "金融科技", "asset_class": "EQUITY"}).status_code == 403
    assert e2e_api_client.patch("/api/v1/us/universe/NVDA", headers=trader_a["headers"], json={"enabled": False}).status_code == 403
    assert e2e_api_client.delete("/api/v1/us/universe/NVDA", headers=trader_a["headers"]).status_code == 403


@pytest.mark.tier4
@pytest.mark.feature("F-U1-06")
@pytest.mark.feature("F-U2-05")
@pytest.mark.feature("F-U3-01")
def test_t4_09_ny_session_lifecycle_dst_and_index_extended(e2e_api_client: Any) -> None:
    """T4-09: NY session machine accurately tracks winter EST, summer EDT, 16:00-16:15 INDEX_EXTENDED, and WS status."""
    from worker.us_session import get_us_market_session

    ny = ZoneInfo("America/New_York")

    # Summer EDT (UTC-4 -> BJT +12h): 09:30 EDT = 21:30 BJT
    summer_open = get_us_market_session(datetime(2026, 7, 15, 9, 30, tzinfo=ny))
    assert summer_open.session == "REGULAR"
    assert summer_open.is_market_open is True
    assert summer_open.is_dst is True
    assert summer_open.timezone_abbr == "EDT"
    assert "21:30" in summer_open.bjt_time_str

    # Winter EST (UTC-5 -> BJT +13h): 16:05 EST = 05:05+1 BJT (INDEX_EXTENDED)
    winter_ext = get_us_market_session(datetime(2026, 12, 1, 16, 5, tzinfo=ny))
    assert winter_ext.session == "INDEX_EXTENDED"
    assert winter_ext.is_market_open is True
    assert winter_ext.is_dst is False
    assert winter_ext.timezone_abbr == "EST"
    assert "05:05" in winter_ext.bjt_time_str

    # Weekend CLOSED
    weekend = get_us_market_session(datetime(2026, 12, 5, 12, 0, tzinfo=ny))
    assert weekend.session == "CLOSED"
    assert weekend.is_market_open is False

    # Verify /ws/us/options session_status carries valid session metadata & synthetic_ticks=False
    with _ws_connect_sync(e2e_api_client) as ws:
        msgs = _collect_until_type(ws, "session_status")
        frame = next(m for m in msgs if m.get("type") == "session_status")
        assert frame["type"] == "session_status"
        assert frame["synthetic_ticks"] is False
        assert isinstance(frame.get("session"), dict)
        assert "session" in frame["session"]


@pytest.mark.tier4
@pytest.mark.feature("F-U2-01")
@pytest.mark.feature("F-U2-02")
@pytest.mark.feature("F-U3-05")
@pytest.mark.feature("F-U4-02")
def test_t4_10_multileg_vol_crush_expiry_scenario(e2e_api_client: Any) -> None:
    """T4-10: Long Straddle under -35% IV crush & DTE->0 yields negative Vega impact, V-shape expiry, & balanced Greeks."""
    trader = register_trader(e2e_api_client)
    straddle_legs = [
        {
            "occ_symbol": "O:NVDA261218C00145000",
            "underlying": "NVDA",
            "expiration": "2026-12-18",
            "strike": 145.0,
            "option_type": "call",
            "side": "BUY",
            "quantity": 1,
            "entry_price": 5.425,
            "iv": 0.44,
            "dte": 17,
        },
        {
            "occ_symbol": "O:NVDA261218P00145000",
            "underlying": "NVDA",
            "expiration": "2026-12-18",
            "strike": 145.0,
            "option_type": "put",
            "side": "BUY",
            "quantity": 1,
            "entry_price": 5.025,
            "iv": 0.44,
            "dte": 17,
        },
    ]

    sim_base = e2e_api_client.post(
        "/api/v1/us/lab/simulate",
        json={"underlying": "NVDA", "spot_price": 145.0, "legs": straddle_legs, "iv_shift": 0.0, "dte_offset": 0},
    ).json()
    sim_crush = e2e_api_client.post(
        "/api/v1/us/lab/simulate",
        json={"underlying": "NVDA", "spot_price": 145.0, "legs": straddle_legs, "iv_shift": -0.35, "dte_offset": 16},
    ).json()
    assert_no_nan_inf(sim_base, "t4_10_base")
    assert_no_nan_inf(sim_crush, "t4_10_crush")

    # At ATM center of grid, IV crush + theta decay reduces T+N payoff vs baseline
    base_tn = sim_base.get("t_plus_n_payoff", sim_base.get("tn_pnl"))
    crush_tn = sim_crush.get("t_plus_n_payoff", sim_crush.get("tn_pnl"))
    assert base_tn is not None and crush_tn is not None
    mid_idx = len(base_tn) // 2
    assert float(crush_tn[mid_idx]) < float(base_tn[mid_idx])
    # Expiration V-shape: outer wings exceed ATM minimum
    exp_curve = sim_base.get("expiration_payoff", sim_base.get("expiration_pnl"))
    assert exp_curve is not None
    assert exp_curve[0] > exp_curve[mid_idx] and exp_curve[-1] > exp_curve[mid_idx]

    rec = e2e_api_client.post(
        "/api/v1/us/positions",
        headers=trader["headers"],
        json={
            "underlying": "NVDA",
            "legs": [
                {
                    "occ_symbol": leg["occ_symbol"],
                    "underlying": "NVDA",
                    "side": leg["side"],
                    "quantity": leg["quantity"],
                    "entry_price": leg["entry_price"],
                }
                for leg in straddle_legs
            ],
        },
    )
    assert rec.status_code in (200, 201), rec.text
    ledger = e2e_api_client.get("/api/v1/us/positions", headers=trader["headers"]).json()
    assert_no_nan_inf(ledger, "t4_10_ledger")
    pg = ledger["portfolio_greeks"]
    assert abs(float(pg["net_delta"])) < 35.0  # Long ATM straddle is near delta-neutral
    assert float(pg["net_vega"]) > 0.0

    for pos in ledger["positions"]:
        if pos["status"] == "OPEN":
            e2e_api_client.post(
                f"/api/v1/us/positions/{pos['position_id']}/close",
                headers=trader["headers"],
                json={"exit_price": float(pos["entry_price"]), "review_note": "跨式波动率推演平仓"},
            )
