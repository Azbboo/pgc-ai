"""Tier 3 Pairwise Backend Integration E2E Tests (T3-01 .. T3-12)."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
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


@pytest.mark.tier3
@pytest.mark.feature("F-U1-01")
@pytest.mark.feature("F-U1-05")
def test_t3_01_alembic_0002_universe_admin_rbac_persistence(e2e_api_client: Any) -> None:
    """T3-01: Upgraded OLTP us_universe_symbols seeds 20-30 symbols & enforces Admin RBAC CRUD."""
    from app.infra.oltp_store import OLTP_TABLES, classify_sql_layer

    assert "us_universe_symbols" in OLTP_TABLES
    assert classify_sql_layer("SELECT * FROM us_universe_symbols") == "oltp"

    guest_resp = e2e_api_client.get("/api/v1/us/universe")
    assert guest_resp.status_code == 200
    items = guest_resp.json()
    if isinstance(items, dict) and "items" in items:
        items = items["items"]
    assert 20 <= len(items) <= 30, f"Expected 20-30 seeded US universe symbols, got {len(items)}"
    symbols = {row["symbol"] for row in items}
    assert {"SPY", "QQQ", "IWM", "NVDA", "BABA"}.issubset(symbols)

    trader = register_trader(e2e_api_client)
    forbidden = e2e_api_client.post(
        "/api/v1/us/universe",
        headers=trader["headers"],
        json={"symbol": "SOFI", "name_cn": "SoFi科技", "sector": "金融科技", "asset_class": "EQUITY"},
    )
    assert forbidden.status_code == 403

    admin = login_admin(e2e_api_client)
    created = e2e_api_client.post(
        "/api/v1/us/universe",
        headers=admin["headers"],
        json={"symbol": "SOFI", "name_cn": "SoFi科技", "sector": "金融科技", "asset_class": "EQUITY"},
    )
    assert created.status_code in (200, 201), created.text

    try:
        after_add = e2e_api_client.get("/api/v1/us/universe").json()
        if isinstance(after_add, dict) and "items" in after_add:
            after_add = after_add["items"]
        assert any(r["symbol"] == "SOFI" for r in after_add)
    finally:
        deleted = e2e_api_client.delete("/api/v1/us/universe/SOFI", headers=admin["headers"])
        assert deleted.status_code == 200

    after_del = e2e_api_client.get("/api/v1/us/universe").json()
    if isinstance(after_del, dict) and "items" in after_del:
        after_del = after_del["items"]
    assert not any(r["symbol"] == "SOFI" for r in after_del)


@pytest.mark.tier3
@pytest.mark.feature("F-U1-01")
@pytest.mark.feature("F-U2-04")
def test_t3_02_occ_22char_symbol_monitor_rule_roundtrip(e2e_api_client: Any) -> None:
    """T3-02: VARCHAR(32) OCC symbol O:GOOGL261218C00185500 stores & queries cleanly via US rules API."""
    from app.services.market_data_service import normalize_symbol

    occ = "O:GOOGL261218C00185500"
    assert len(occ) == 22
    assert validate_occ_symbol(occ)
    assert normalize_symbol(occ, market="US") == occ
    assert normalize_symbol("600519") == "600519.SH"

    trader = register_trader(e2e_api_client)
    create_resp = e2e_api_client.post(
        "/api/v1/us/monitor/rules",
        headers=trader["headers"],
        json={
            "symbol": occ,
            "underlying_symbol": "GOOGL",
            "asset_class": "OPTION",
            "rule_type": "OPTION_PRICE_ABOVE",
            "threshold": 12.5,
            "note": "GOOGL 22位OCC合约突破提醒",
        },
    )
    assert create_resp.status_code in (200, 201), create_resp.text
    created_rule = create_resp.json()
    assert created_rule["symbol"] == occ
    assert created_rule.get("market", "US") == "US"

    listed = e2e_api_client.get("/api/v1/us/monitor/rules", headers=trader["headers"])
    assert listed.status_code == 200
    listed_body = listed.json()
    rules = listed_body if isinstance(listed_body, list) else listed_body.get("items", listed_body.get("rules", []))
    matched = [r for r in rules if r["symbol"] == occ]
    assert len(matched) == 1
    assert not matched[0]["symbol"].endswith((".SH", ".SZ"))
    assert_no_nan_inf(matched, "t3_02_rules")


@pytest.mark.tier3
@pytest.mark.feature("F-U1-02")
@pytest.mark.feature("F-U1-04")
def test_t3_03_redis_single_flight_coalesces_massive_adapter() -> None:
    """T3-03: 8 concurrent cold requests via pgc:us:sf:* trigger only 1 MassiveAdapter.get_option_chain call."""
    import concurrent.futures

    from app.config import Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from app.infra.redis_client import RedisRuntime
    from pydantic import SecretStr

    chain_fx = load_fixture("massive_starter_chain_nvda.json")
    assert isinstance(chain_fx, dict)
    massive_results = [
        {
            "details": {
                "ticker": c["occ_symbol"],
                "contract_type": c["option_type"],
                "strike_price": c["strike"],
                "expiration_date": c["expiration"],
            },
            "greeks": {
                "delta": c.get("delta"),
                "gamma": c.get("gamma"),
                "theta": c.get("theta"),
                "vega": c.get("vega"),
            },
            "day": {"volume": c["volume"], "close": c["last"]},
            "last_quote": {"bid": c["bid"], "ask": c["ask"], "last_updated": 1796139000000000000},
            "last_trade": {"price": c["last"], "sip_timestamp": 1796139000000000000},
            "underlying_asset": {"price": chain_fx["spot_price"]},
            "open_interest": c["open_interest"],
            "implied_volatility": c["iv"],
        }
        for c in chain_fx["contracts"]
    ]

    http_calls = 0
    http_lock = threading.Lock()

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal http_calls
        with http_lock:
            http_calls += 1
        assert "/v3/snapshot/options/NVDA" in str(request.url)
        return httpx.Response(200, json={"status": "OK", "results": massive_results})

    runtime = RedisRuntime("")
    cfg = Settings(massive_api_key=SecretStr("dummy_sf_test_key"), massive_tier="starter")
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = MassiveAdapter(settings=cfg, http_client=http_client)

    call_lock = threading.Lock()
    call_count = 0

    def counted_loader() -> dict[str, Any]:
        nonlocal call_count
        with call_lock:
            call_count += 1
        snap = adapter.get_option_chain("NVDA", "2026-12-18")
        return snap.model_dump()

    try:
        barrier = threading.Barrier(8)

        def worker() -> dict[str, Any]:
            barrier.wait(timeout=5)
            return runtime.single_flight("pgc:us:sf:chain:NVDA:2026-12-18", counted_loader, ttl_seconds=15)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(worker) for _ in range(8)]
            results = [f.result(timeout=10) for f in futures]

        assert len(results) == 8
        assert call_count == 1, f"Expected 1 upstream adapter call, got {call_count}"
        assert http_calls == 1, f"Expected 1 HTTP transport call, got {http_calls}"
        assert all(r["underlying"] == "NVDA" and r["is_delayed"] is True for r in results)
        assert len(results[0]["calls"]) >= 1 and len(results[0]["puts"]) >= 1
        assert_no_nan_inf(results[0], "t3_03_single_flight_chain")
    finally:
        adapter.close()
        http_client.close()


@pytest.mark.tier3
@pytest.mark.feature("F-U1-02")
@pytest.mark.feature("F-U2-05")
def test_t3_04_redis_us_pubsub_fans_out_to_ws_isolated_from_cn_a(e2e_api_client: Any) -> None:
    """T3-04: Publishing to pgc:us:ticks|flow|alerts reaches /ws/us/options while pgc:intraday:events stays isolated."""
    with _open_pubsub_ws_scope(e2e_api_client) as (client, redis_rt, force_asgi):
        trader = register_trader(client)
        user_id = trader["user"]["user_id"]

        with _ws_connect_sync(client, token=trader["access_token"], force_asgi=force_asgi) as ws:
            hello = json.loads(ws.recv())
            assert hello["type"] == "session_status"
            assert hello["synthetic_ticks"] is False

            # Publish A-share intraday event — must NOT arrive on /ws/us/options
            redis_rt.publish_event(
                {"type": "tick", "symbol": "600519.SH", "price": 1500.0},
                channel="pgc:intraday:events",
            )
            # Publish US tick, flow, and user-scoped alert
            redis_rt.publish_event(
                {"type": "us_tick", "synthetic_ticks": False, "is_delayed": True, "delay_minutes": 15, "payload": {"symbol": "NVDA", "price": 145.25}},
                channel="pgc:us:ticks",
            )
            redis_rt.publish_event(
                {"type": "us_flow", "synthetic_ticks": False, "is_delayed": True, "delay_minutes": 15, "payload": {"option_symbol": "O:NVDA261218C00150000", "notional_usd": 600000.0}},
                channel="pgc:us:flow",
            )
            redis_rt.publish_event(
                {"type": "rule_triggered", "target_user_id": user_id, "synthetic_ticks": False, "payload": {"rule_id": "r_t3_04", "symbol": "NVDA", "message": "NVDA 触发看涨墙位"}},
                channel="pgc:us:alerts",
            )

            received_frames = _collect_until_types(ws, {"us_tick", "us_flow", "rule_triggered"})
            for msg in received_frames:
                assert msg.get("synthetic_ticks") is False
                assert msg.get("payload", {}).get("symbol") != "600519.SH"

            received_types = {f["type"] for f in received_frames}
            assert {"us_tick", "us_flow", "rule_triggered"}.issubset(received_types)
            alert_frame = next(f for f in received_frames if f["type"] == "rule_triggered")
            assert "target_user_id" not in alert_frame


@pytest.mark.tier3
@pytest.mark.feature("F-U1-03")
@pytest.mark.feature("F-U1-06")
def test_t3_05_independent_us_duckdb_parquet_eod_no_lock_contention(e2e_tmp_env: dict[str, Any]) -> None:
    """T3-05: quant-worker-us EOD archival writes US DuckDB & monthly Parquet while A-share DuckDB holds open write tx."""
    from app.config import DEFAULT_SCHEMA_PATH
    from app.connectors.us_market.base import (
        UsOptionChainSnapshot,
        UsOptionContract,
        UsQuoteSnapshot,
    )
    from app.storage.duckdb_client import DuckDBClient
    from app.storage.us_duckdb_client import UsDuckDBClient
    from worker.us_main import _archive_eod_snapshot

    cn_db = DuckDBClient(e2e_tmp_env["duckdb_path"], DEFAULT_SCHEMA_PATH)
    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], e2e_tmp_env["us_parquet_dir"])

    chain_fixture = load_fixture("massive_starter_chain_nvda.json")
    assert isinstance(chain_fixture, dict)

    calls: list[UsOptionContract] = []
    puts: list[UsOptionContract] = []
    for c in chain_fixture["contracts"]:
        model = UsOptionContract(
            occ_symbol=c["occ_symbol"],
            underlying=c["underlying"],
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

    quote = UsQuoteSnapshot(
        symbol="NVDA",
        price=float(chain_fixture["spot_price"]),
        prev_close=141.60,
        change=3.40,
        pct_chg=2.4011,
        volume=188420900,
        is_delayed=True,
        delay_minutes=15,
        source_mode="starter_delayed",
    )
    chain = UsOptionChainSnapshot(
        underlying="NVDA",
        expiration=chain_fixture["expiration"],
        spot_price=float(chain_fixture["spot_price"]),
        is_delayed=True,
        delay_minutes=15,
        source_mode="starter_delayed",
        calls=calls,
        puts=puts,
    )

    try:
        # Hold an open uncommitted write transaction on A-share DuckDB simultaneously
        cn_db.execute("BEGIN TRANSACTION")
        cn_db.execute(
            "INSERT OR REPLACE INTO stock_directory (symbol, code, name, cnspell) VALUES ('600519.SH', '600519', '贵州茅台', 'gzmt')"
        )
        result = _archive_eod_snapshot(
            us_db=us_db,
            trade_date="2026-12-01",
            quotes=[quote],
            chains=[chain],
        )
        cn_db.execute("COMMIT")

        assert result["daily_rows"] == 1
        assert result["chain_rows"] == len(chain_fixture["contracts"])

        pq_chain = us_db.read_parquet_table("us_option_chain_eod", month_ym="2026-12")
        assert len(pq_chain) == len(chain_fixture["contracts"])
        parquet_files = list(e2e_tmp_env["us_parquet_dir"].rglob("*.parquet"))
        assert len(parquet_files) >= 2
        assert any("2026-12.parquet" in str(p) for p in parquet_files)
    finally:
        us_db.close()
        cn_db.close()


@pytest.mark.tier3
@pytest.mark.feature("F-U1-03")
@pytest.mark.feature("F-U4-01")
def test_t3_06_us_duckdb_252d_ivr_feeds_copilot_context(e2e_tmp_env: dict[str, Any]) -> None:
    """T3-06: Stored 252D IV history in US DuckDB computes IVR and feeds US Options Copilot context."""
    from app.domains.copilot.us_options_context import build_us_options_context
    from app.storage.us_duckdb_client import UsDuckDBClient

    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], e2e_tmp_env["us_parquet_dir"])
    try:
        # Insert 252 days of IV history: min=0.30, max=0.80, current=0.65 -> IVR = 70.0
        base_d = date(2026, 1, 1)
        iv_rows: list[tuple[str, str, float, float | None, float]] = []
        for day_idx in range(252):
            if day_idx == 0:
                iv = 0.30
            elif day_idx == 1:
                iv = 0.80
            elif day_idx == 251:
                iv = 0.65
            else:
                iv = 0.45
            td = (base_d + timedelta(days=day_idx)).isoformat()
            ivr_val = 70.0 if day_idx == 251 else None
            iv_rows.append((td, "NVDA", iv, ivr_val, 145.0))

        us_db.executemany(
            "INSERT OR REPLACE INTO us_iv_history_daily "
            "(trade_date, underlying, atm_iv_30d, iv_rank_252d, spot_close) "
            "VALUES (?, ?, ?, ?, ?)",
            iv_rows,
        )
        stats = us_db.fetchone_dict(
            """
            SELECT MIN(atm_iv_30d) AS iv_low, MAX(atm_iv_30d) AS iv_high,
                   (SELECT atm_iv_30d FROM us_iv_history_daily
                    WHERE underlying = 'NVDA' ORDER BY trade_date DESC LIMIT 1) AS iv_cur
            FROM us_iv_history_daily
            WHERE underlying = 'NVDA'
            """
        )
        assert stats is not None
        ivr = 100.0 * (float(stats["iv_cur"]) - float(stats["iv_low"])) / (float(stats["iv_high"]) - float(stats["iv_low"]))
        assert abs(ivr - 70.0) < 1e-6

        ctx = build_us_options_context(underlying="NVDA", us_db=us_db)
        ctx_text = ctx if isinstance(ctx, str) else str(ctx)
        assert "70" in ctx_text
        assert "NVDA" in ctx_text
        assert_no_nan_inf(ctx, "t3_06_copilot_context")
        assert scan_forbidden_terms(ctx_text, scope="global") == []
    finally:
        us_db.close()


@pytest.mark.tier3
@pytest.mark.feature("F-U1-04")
@pytest.mark.feature("F-U2-03")
def test_t3_07_massive_dual_mode_feeds_flow_detector() -> None:
    """T3-07: Starter snapshot delta emits is_delayed=True; Advanced OPRA trades emit BLOCK/SWEEP with is_delayed=False."""
    from app.config import Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from app.engines.us_options.flow_detector import (
        detect_flow_from_snapshot_delta,
        detect_flow_from_trades,
    )
    from pydantic import SecretStr

    cur_chain = load_fixture("massive_starter_chain_nvda.json")
    assert isinstance(cur_chain, dict)

    # Create prior chain with lower volume on O:NVDA261218C00150000 (100 -> 1600, OI=500, last=4.02 -> $603k)
    prev_chain = {
        **cur_chain,
        "contracts": [
            {**c, "volume": 100 if c["occ_symbol"] == "O:NVDA261218C00150000" else c["volume"]}
            for c in cur_chain["contracts"]
        ],
    }

    starter_events = detect_flow_from_snapshot_delta(
        prev_chain=prev_chain,
        cur_chain=cur_chain,
        min_notional_usd=50_000.0,
    )
    assert len(starter_events) >= 1
    nvda_ev = next(e for e in starter_events if e.option_symbol == "O:NVDA261218C00150000")
    assert nvda_ev.is_delayed is True
    assert nvda_ev.aggressor == "SNAPSHOT_DELTA"
    assert nvda_ev.vol_gt_oi is True
    assert abs(nvda_ev.notional_usd - 603_000.0) < 1e-3

    # Also verify MassiveAdapter Advanced WS frames feed detect_flow_from_trades with is_delayed=False
    adv_fixture = load_fixture("massive_advanced_ws_events.json")
    assert isinstance(adv_fixture, dict)
    raw_ws_frames = adv_fixture["events"]

    class _MockWs:
        def __init__(self, frames: list[dict[str, Any]]) -> None:
            self._queue: list[str] = [json.dumps(f) for f in frames]

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def send(self, _msg: str) -> None:
            return None

        async def recv(self) -> str:
            if self._queue:
                return self._queue.pop(0)
            await asyncio.sleep(0.05)
            return "[]"

    cfg = Settings(massive_api_key=SecretStr("dummy_adv_flow_key"), massive_tier="advanced")
    http_client = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={})))
    adapter = MassiveAdapter(
        settings=cfg,
        http_client=http_client,
        ws_connect_fn=lambda _url: _MockWs(raw_ws_frames),
    )

    async def _collect_live() -> list[dict[str, Any]]:
        async_stop = asyncio.Event()
        out: list[dict[str, Any]] = []
        async for ev in adapter.stream_live_events(["NVDA", "SPY"], stop_event=async_stop):
            out.append(ev)
            if len(out) >= sum(1 for e in raw_ws_frames if e.get("ev") == "T"):
                async_stop.set()
                break
        return [
            {
                "option_symbol": ev.symbol,
                "underlying": ev.underlying,
                "price": ev.price,
                "size": ev.size,
                "exchange": ev.exchange or "",
                "ts": ev.timestamp_ms,
            }
            for ev in out
        ]

    try:
        live_trades = asyncio.run(_collect_live())
        assert len(live_trades) >= 4
    finally:
        adapter.close()
        http_client.close()

    # Feed fixture trades (with NBBO bid/ask/OI/sym->option_symbol) into detect_flow_from_trades
    trade_events = [
        {**e, "option_symbol": e.get("option_symbol") or e.get("sym")}
        for e in raw_ws_frames
        if e.get("ev") == "T"
    ]
    adv_flows = detect_flow_from_trades(trade_events, min_notional_usd=50_000.0, is_delayed=False)
    assert len(adv_flows) >= 2
    assert all(f.is_delayed is False for f in adv_flows)
    assert any(
        f.option_symbol == "O:NVDA261218C00150000"
        and f.side_sentiment == "BULLISH"
        and f.aggressor == "BUY_ASK"
        and f.flow_tag == "BLOCK"
        for f in adv_flows
    )
    assert any(
        f.option_symbol == "O:SPY261218P00590000"
        and f.flow_tag == "SWEEP"
        and f.side_sentiment == "BEARISH"
        for f in adv_flows
    )
    assert_no_nan_inf(adv_flows, "t3_07_adv_flows")


@pytest.mark.tier3
@pytest.mark.feature("F-U1-04")
@pytest.mark.feature("F-U2-05")
def test_t3_08_adapter_degradation_propagates_to_ws_metadata(e2e_api_client: Any) -> None:
    """T3-08: When Advanced OPRA WS fails/403s, MassiveAdapter degrades to starter_delayed & /ws/us/options reports delay."""
    from app.config import Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from pydantic import SecretStr

    class _DenyWs:
        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def send(self, _msg: str) -> None:
            return None

        async def recv(self) -> str:
            return json.dumps([{"ev": "status", "status": "auth_failed", "message": "not authorized for OPRA"}])

    def _http_handler(request: httpx.Request) -> httpx.Response:
        if "/v2/snapshot/" in str(request.url):
            return httpx.Response(403, json={"status": "ERROR", "message": "403 Forbidden"})
        return httpx.Response(
            200,
            json={"results": [{"o": 595.1, "c": 598.42, "v": 42850120, "t": 1796139000000}]},
        )

    cfg = Settings(
        massive_api_key=SecretStr("dummy_test_key_should_not_leak"),
        massive_tier="auto",
    )
    http_client = httpx.Client(transport=httpx.MockTransport(_http_handler))
    adapter = MassiveAdapter(
        settings=cfg,
        http_client=http_client,
        ws_connect_fn=lambda _url: _DenyWs(),
    )

    async def _drain() -> list[Any]:
        return [ev async for ev in adapter.stream_live_events(["SPY"])]

    try:
        streamed = asyncio.run(_drain())
        assert streamed == []
        quote = adapter.get_underlying_quote("SPY")
        assert quote.is_delayed is True
        assert quote.delay_minutes == 15
        assert quote.source_mode == "starter_delayed"
        assert "dummy_test_key_should_not_leak" not in repr(adapter)
        assert "dummy_test_key_should_not_leak" not in json.dumps(adapter.status_summary())
    finally:
        adapter.close()
        http_client.close()

    with _ws_connect_sync(e2e_api_client) as ws:
        status_msg = json.loads(ws.recv())
        assert status_msg["type"] == "session_status"
        assert status_msg["synthetic_ticks"] is False
        assert isinstance(status_msg["is_delayed"], bool)
        assert isinstance(status_msg["delay_minutes"], int)
        if not os.environ.get("PGC_E2E_MASSIVE_API_KEY", "").strip() and os.environ.get("PGC_E2E_KEEP_KEYS") != "1":
            assert status_msg["is_delayed"] is True
            assert status_msg["delay_minutes"] == 15


@pytest.mark.tier3
@pytest.mark.feature("F-U1-05")
@pytest.mark.feature("F-U3-01")
def test_t3_09_elite_pool_updates_us_search_scope_isolated_from_cn_a(e2e_api_client: Any) -> None:
    """T3-09: Admin adding ORCL to us_universe_symbols updates US pool immediately without polluting A-share search."""
    admin = login_admin(e2e_api_client)
    add_resp = e2e_api_client.post(
        "/api/v1/us/universe",
        headers=admin["headers"],
        json={"symbol": "ORCL", "name_cn": "甲骨文", "sector": "企业软件", "asset_class": "EQUITY"},
    )
    assert add_resp.status_code in (200, 201), add_resp.text
    try:
        us_pool = e2e_api_client.get("/api/v1/us/universe").json()
        if isinstance(us_pool, dict) and "items" in us_pool:
            us_pool = us_pool["items"]
        us_syms = {row["symbol"] for row in us_pool}
        assert "ORCL" in us_syms
        assert "600519.SH" not in us_syms

        # A-share market search must NOT return US options or US-only universe additions
        cn_search = e2e_api_client.get("/api/v1/market/search", params={"q": "ORCL"})
        assert cn_search.status_code == 200
        cn_syms = {row["symbol"] for row in cn_search.json()}
        assert "ORCL" not in cn_syms
    finally:
        e2e_api_client.delete("/api/v1/us/universe/ORCL", headers=admin["headers"])


@pytest.mark.tier3
@pytest.mark.feature("F-U1-06")
@pytest.mark.feature("F-U2-04")
def test_t3_10_ny_session_state_machine_gates_option_rule_evaluation(
    e2e_api_client: Any,
    e2e_tmp_env: dict[str, Any],
) -> None:
    """T3-10: CLOSED weekend session never fires fake price alerts; REGULAR session real tick breach triggers rule."""
    from app.config import DEFAULT_SCHEMA_PATH, Settings
    from app.connectors.us_market.base import (
        UsBar,
        UsExpirationMeta,
        USMarketAdapter,
        UsOptionChainSnapshot,
        UsOptionContract,
        UsQuoteSnapshot,
    )
    from app.domains.us_options.universe_service import ensure_us_universe_seeded
    from app.infra.redis_client import RedisRuntime
    from app.storage.duckdb_client import DuckDBClient
    from app.storage.us_duckdb_client import UsDuckDBClient
    from worker.config import WorkerSettings
    from worker.us_main import UsWorkerHooks, run_us_once
    from worker.us_session import get_us_market_session

    ny_tz = ZoneInfo("America/New_York")
    closed_dt = datetime(2026, 12, 5, 12, 0, tzinfo=ny_tz)  # Saturday
    regular_dt = datetime(2026, 12, 1, 10, 30, tzinfo=ny_tz)  # Tuesday REGULAR

    closed_session = get_us_market_session(closed_dt)
    regular_session = get_us_market_session(regular_dt)
    assert closed_session.session == "CLOSED"
    assert closed_session.is_market_open is False
    assert regular_session.session == "REGULAR"
    assert regular_session.is_market_open is True

    trader = register_trader(e2e_api_client)
    occ = "O:NVDA261218C00150000"
    rule_resp = e2e_api_client.post(
        "/api/v1/us/monitor/rules",
        headers=trader["headers"],
        json={
            "symbol": occ,
            "underlying_symbol": "NVDA",
            "asset_class": "OPTION",
            "rule_type": "OPTION_PRICE_ABOVE",
            "threshold": 4.5,
            "note": "突破 4.5 触发",
        },
    )
    assert rule_resp.status_code in (200, 201), rule_resp.text
    rule = rule_resp.json()

    class _StubAdapter(USMarketAdapter):
        def get_underlying_quote(self, symbol: str) -> UsQuoteSnapshot:
            return UsQuoteSnapshot(symbol=symbol, price=145.0, is_delayed=True, delay_minutes=15)

        def get_underlying_bars(self, symbol: str, period: str = "day", limit: int = 120) -> list[UsBar]:
            return []

        def get_option_expirations(self, underlying: str) -> list[UsExpirationMeta]:
            return [UsExpirationMeta(expiration="2026-12-18", dte=17, is_monthly=True, contract_count=1)]

        def get_option_chain(self, underlying: str, expiration: str) -> UsOptionChainSnapshot:
            return UsOptionChainSnapshot(
                underlying=underlying,
                expiration=expiration,
                spot_price=145.0,
                calls=[
                    UsOptionContract(
                        occ_symbol=occ,
                        underlying=underlying,
                        expiration=expiration,
                        contract_type="call",
                        strike=150.0,
                        mid=5.20,
                        last=5.20,
                    )
                ],
                puts=[],
            )

        async def stream_live_events(self, symbols: Any, *, stop_event: Any = None) -> Any:
            if False:
                yield

    cn_db = DuckDBClient(e2e_tmp_env["duckdb_path"], DEFAULT_SCHEMA_PATH)
    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], e2e_tmp_env["us_parquet_dir"])
    try:
        ensure_us_universe_seeded(cn_db)
        cn_db.execute("UPDATE us_universe_symbols SET enabled = FALSE WHERE symbol != 'NVDA'")
        cfg = Settings(
            DUCKDB_PATH=str(e2e_tmp_env["duckdb_path"]),
            US_DUCKDB_PATH=str(e2e_tmp_env["us_duckdb_path"]),
            US_PARQUET_DIR=str(e2e_tmp_env["us_parquet_dir"]),
        )
        w_cfg = WorkerSettings()

        # Unset MASSIVE_API_KEY skips safely with zero fake ticks or rule triggers
        skipped = run_us_once(cn_db, us_db, cfg, w_cfg, now_utc=closed_dt)
        assert skipped["skipped"] is True
        assert skipped["rules_triggered"] == 0

        observed_sessions: list[bool] = []

        def _session_gated_eval(_q: UsQuoteSnapshot, chain: UsOptionChainSnapshot | None, _st: Any) -> int:
            is_open = observed_sessions[-1] if observed_sessions else False
            if not is_open or chain is None:
                return 0
            matched = [c for c in chain.calls if c.occ_symbol == rule["symbol"] and c.mid >= float(rule["threshold"])]
            return len(matched)

        hooks = UsWorkerHooks(
            on_quote_snapshot=lambda _q, sess: observed_sessions.append(sess.is_market_open),
            on_evaluate_rules=_session_gated_eval,
        )
        res_closed = run_us_once(
            cn_db, us_db, cfg, w_cfg, adapter=_StubAdapter(), redis_runtime=RedisRuntime(""), hooks=hooks, now_utc=closed_dt
        )
        assert res_closed["session"] == "CLOSED"
        assert res_closed["rules_triggered"] == 0

        res_open = run_us_once(
            cn_db, us_db, cfg, w_cfg, adapter=_StubAdapter(), redis_runtime=RedisRuntime(""), hooks=hooks, now_utc=regular_dt
        )
        assert res_open["session"] == "REGULAR"
        assert res_open["rules_triggered"] == 1
    finally:
        us_db.close()
        cn_db.close()


@pytest.mark.tier3
@pytest.mark.feature("F-U2-01")
@pytest.mark.feature("F-U2-02")
def test_t3_11_gex_engine_falls_back_to_pricing_bsm_when_gamma_missing() -> None:
    """T3-11: gex_engine uses pricing_bsm Gamma fallback when upstream chain omits gamma."""
    from app.engines.us_options.gex_engine import compute_gex_structure

    chain_fixture = load_fixture("massive_starter_chain_nvda.json")
    assert isinstance(chain_fixture, dict)

    contracts_no_gamma = [
        {**c, "gamma": None} for c in chain_fixture["contracts"]
    ]
    result = compute_gex_structure(
        spot=chain_fixture["spot_price"],
        contracts=contracts_no_gamma,
        expiration_filter="2026-12-18",
        as_of_date=date(2026, 12, 1),
    )
    assert len(result.per_strike) >= 4
    assert result.call_wall is not None
    assert result.put_wall is not None
    assert result.max_pain is not None
    assert result.total_net_gex != 0.0
    assert_no_nan_inf(result, "t3_11_gex_bsm_fallback")


@pytest.mark.tier3
@pytest.mark.feature("F-U2-01")
@pytest.mark.feature("F-U3-05")
def test_t3_12_lab_simulate_api_matches_pricing_bsm_iv_crush(e2e_api_client: Any) -> None:
    """T3-12: POST /api/v1/us/lab/simulate matches simulate_strategy_payoff under -30% IV crush & T+N."""
    from app.engines.us_options.pricing_bsm import simulate_strategy_payoff

    # Both pricing paths must use the same remaining term. The server derives
    # it from the OCC expiration in New York, regardless of a stale dte field.
    expiry = datetime.now(ZoneInfo("America/New_York")).date() + timedelta(days=17)
    legs = [
        {
            "occ_symbol": f"O:NVDA{expiry:%y%m%d}C00145000",
            "underlying": "NVDA",
            "expiration": expiry.isoformat(),
            "strike": 145.0,
            "option_type": "call",
            "side": "BUY",
            "quantity": 1,
            "entry_price": 5.425,
            "iv": 0.44,
            "dte": 17,
        },
        {
            "occ_symbol": f"O:NVDA{expiry:%y%m%d}C00155000",
            "underlying": "NVDA",
            "expiration": expiry.isoformat(),
            "strike": 155.0,
            "option_type": "call",
            "side": "SELL",
            "quantity": 1,
            "entry_price": 1.92,
            "iv": 0.46,
            "dte": 17,
        },
    ]

    resp = e2e_api_client.post(
        "/api/v1/us/lab/simulate",
        json={
            "underlying": "NVDA",
            "spot_price": 145.0,
            "legs": legs,
            "iv_shift": -0.30,
            "dte_offset": 5,
        },
    )
    assert resp.status_code == 200, resp.text
    api_sim = resp.json()
    assert_no_nan_inf(api_sim, "t3_12_api_lab_sim")

    engine_legs = [{**leg, "contracts": leg["quantity"]} for leg in legs]
    engine_sim = simulate_strategy_payoff(
        legs=engine_legs,
        spot_grid=api_sim["spot_grid"],
        iv_shift=-0.30,
        dte_offset=5,
        r=0.045,
        spot_current=145.0,
    )
    api_exp = api_sim.get("expiration_payoff", api_sim.get("expiration_pnl"))
    api_tn = api_sim.get("t_plus_n_payoff", api_sim.get("tn_pnl"))
    assert api_exp is not None and api_tn is not None
    assert len(api_exp) == len(api_sim["spot_grid"])
    assert len(api_tn) == len(api_sim["spot_grid"])
    for a, b in zip(api_exp, engine_sim.expiration_pnl, strict=True):
        assert abs(float(a) - float(b)) < 1e-2
    for a, b in zip(api_tn, engine_sim.tn_pnl, strict=True):
        assert abs(float(a) - float(b)) < 1e-2
