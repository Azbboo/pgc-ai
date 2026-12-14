"""M3 Tests: /ws/us/options Gateway, US Options Copilot, Option Rules & Worker Hooks."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import app.config as cfg_mod
import app.domains.copilot.us_copilot_service as us_cop
from app.connectors.us_market.base import (
    UsBar,
    UsExpirationMeta,
    USMarketAdapter,
    UsOptionChainSnapshot,
    UsOptionContract,
    UsQuoteSnapshot,
)
from app.domains.copilot.us_options_context import build_us_options_context
from app.domains.us_options.rules_service import evaluate_us_monitor_rules
from app.infra.redis_client import US_ALERT_CHANNEL, get_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import get_db, reset_db_singleton
from app.storage.us_duckdb_client import UsDuckDBClient, reset_us_duckdb_singleton
from tests._us_test_helpers import seed_test_us_symbol


@pytest.fixture()
def m3_ws_client(public_workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("DUCKDB_PATH", str(tmp_path / "cn_ws.duckdb"))
    monkeypatch.setenv("US_DUCKDB_PATH", str(tmp_path / "us_ws.duckdb"))
    monkeypatch.setenv("US_PARQUET_DIR", str(tmp_path / "us_parquet"))
    monkeypatch.setenv("ADMIN_BOOTSTRAP_USERNAME", "admin_ws")
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", "AdminWsPass!999")
    monkeypatch.setenv("ENABLE_EMBEDDED_SCHEDULERS", "false")
    cfg_mod.get_settings.cache_clear()
    reset_db_singleton(None)
    reset_us_duckdb_singleton(None)
    seed_test_us_symbol(tmp_path / "us_ws.duckdb", tmp_path / "us_parquet", "NVDA")
    app = create_app()
    with TestClient(app) as client:
        yield client
    reset_us_duckdb_singleton(None)
    reset_db_singleton(None)
    cfg_mod.get_settings.cache_clear()


def _register(client: TestClient, name: str) -> dict[str, Any]:
    r = client.post(
        "/api/v1/auth/register",
        json={"username": name, "password": "TraderPass!123", "display_name": name},
    )
    assert r.status_code == 200
    return r.json()


def test_ws_us_options_guest_invalid_jwt_alert_isolation_and_cleanup(public_workspace, m3_ws_client: TestClient) -> None:
    user_a = _register(m3_ws_client, "ws_user_a")
    user_b = _register(m3_ws_client, "ws_user_b")
    rt = get_redis_runtime()

    # Invalid JWT falls back to guest cleanly
    with m3_ws_client.websocket_connect("/ws/us/options?token=bad.invalid.jwt") as ws_bad:
        hello = ws_bad.receive_json()
        assert hello["type"] == "session_status"
        assert hello["synthetic_ticks"] is False
        ws_bad.send_text("not-json-{{{")
        ws_bad.send_json({"type": "ping"})
        pong = ws_bad.receive_json()
        assert pong["type"] == "pong"
        assert pong["synthetic_ticks"] is False

    # User-scoped alert isolation (explicit guest client has no cookies)
    with (
        m3_ws_client.websocket_connect(f"/ws/us/options?token={user_a['access_token']}") as ws_a,
        m3_ws_client.websocket_connect(f"/ws/us/options?token={user_b['access_token']}") as ws_b,
        TestClient(m3_ws_client.app) as guest_http,
    ):
        with guest_http.websocket_connect("/ws/us/options") as ws_g:
            assert ws_a.receive_json()["type"] == "session_status"
            assert ws_b.receive_json()["type"] == "session_status"
            assert ws_g.receive_json()["type"] == "session_status"

            rt.publish_event(
                {
                    "type": "rule_triggered",
                    "target_user_id": user_a["user"]["user_id"],
                    "synthetic_ticks": False,
                    "payload": {"rule_id": "r_only_a", "symbol": "NVDA"},
                },
                channel=US_ALERT_CHANNEL,
            )
            rt.publish_event(
                {"type": "us_tick", "synthetic_ticks": False, "payload": {"symbol": "SPY", "price": 598.42}},
                channel="pgc:us:ticks",
            )
            a_frames = [ws_a.receive_json(), ws_a.receive_json()]
            alert = next(f for f in a_frames if f["type"] == "rule_triggered")
            assert "target_user_id" not in alert
            assert alert["payload"]["rule_id"] == "r_only_a"
            assert ws_b.receive_json()["type"] == "us_tick"
            assert ws_g.receive_json()["type"] == "us_tick"

    for ch in ("pgc:us:ticks", "pgc:us:flow", "pgc:us:alerts"):
        assert len(rt._local_subs.get(ch, set())) == 0
        assert len(rt._local_multi_subs.get(ch, set())) == 0


def test_copilot_context_ivr_and_invalid_llm_recovery(
    m3_ws_client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    us_db = UsDuckDBClient(tmp_path / "ivr_test.duckdb", tmp_path / "ivr_pq")
    try:
        rows = []
        base = datetime(2026, 1, 1, tzinfo=UTC).date()
        for i in range(60):
            iv = 0.20 if i == 0 else (0.70 if i == 1 else (0.55 if i == 59 else 0.40))
            rows.append(((base + timedelta(days=i)).isoformat(), "NVDA", iv, None, 145.0))
        us_db.executemany(
            "INSERT OR REPLACE INTO us_iv_history_daily (trade_date, underlying, atm_iv_30d, iv_rank_252d, spot_close) "
            "VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        ctx = build_us_options_context(underlying="NVDA", us_db=us_db)
        assert ctx["ivr"] == pytest.approx(70.0, abs=0.1)
    finally:
        us_db.close()

    monkeypatch.setenv("LLM_API_KEY", "dummy_secret_key")

    async def _bad_llm(*_args: Any, **_kwargs: Any) -> str:
        return json.dumps({"underlying": "NVDA", "legs": [{"occ_symbol": "BAD", "side": "BUY"}]})

    monkeypatch.setattr(us_cop, "_call_llm_json", _bad_llm)

    trader = _register(m3_ws_client, "cop_user")
    headers = {"Authorization": f"Bearer {trader['access_token']}"}
    resp = m3_ws_client.post(
        "/api/v1/us/copilot/strategy-draft",
        json={"underlying": "NVDA", "prompt": "NVDA 看涨价差，最大亏损 <= $300"},
        headers=headers,
    )
    assert resp.status_code == 200
    draft = resp.json()
    assert draft["underlying"] == "NVDA"
    assert len(draft["legs"]) >= 1
    assert "dummy_secret_key" not in json.dumps(draft)

    # Analyze persists US history isolated under market=US
    an = m3_ws_client.post(
        "/api/v1/us/copilot/analyze",
        json={"underlying": "NVDA", "question": "分析GEX结构"},
        headers=headers,
    )
    assert an.status_code == 200
    hist = m3_ws_client.get("/api/v1/agents/history?symbol=NVDA&market=US", headers=headers).json()
    assert len(hist) >= 2
    assert all(m["market"] == "US" for m in hist)


def test_evaluate_us_rules_cooldown_and_worker_hooks(m3_ws_client: TestClient) -> None:
    import sys

    worker_root = str(Path(__file__).resolve().parents[2] / "quant-worker")
    if worker_root not in sys.path:
        sys.path.insert(0, worker_root)

    from worker.config import WorkerSettings
    from worker.us_main import build_default_us_hooks, run_us_once

    trader = _register(m3_ws_client, "rule_eval_user")
    headers = {"Authorization": f"Bearer {trader['access_token']}"}
    occ = "O:NVDA261218C00150000"
    created = m3_ws_client.post(
        "/api/v1/us/monitor/rules",
        json={
            "symbol": occ,
            "underlying_symbol": "NVDA",
            "asset_class": "OPTION",
            "rule_type": "OPTION_PRICE_ABOVE",
            "threshold": 4.0,
        },
        headers=headers,
    ).json()
    rid = created["rule_id"]

    base=datetime(2026,12,1,10,5,tzinfo=ZoneInfo("America/New_York"))
    get_db().execute("UPDATE monitor_rules SET created_at=? WHERE rule_id=?", [datetime(2026,12,1,14),rid])
    assert not evaluate_us_monitor_rules(quotes={occ:{"price":6.0}},at=base)
    point={"source_mode":"advanced_live","is_delayed":False,"delay_minutes":0,"price":6.0,"iv":0.5,"timestamp_et":base.isoformat()}
    first=evaluate_us_monitor_rules(quotes={occ:point},at=base)
    later=base+timedelta(seconds=1)
    second=evaluate_us_monitor_rules(quotes={occ:{**point,"price":6.5,"timestamp_et":later.isoformat()}},at=later)
    assert any(a["rule_id"] == rid for a in first)
    assert all(a["rule_id"] != rid for a in second)

    # Verify UsWorkerHooks gates closed sessions and triggers open sessions
    db = get_db()
    db.execute("UPDATE us_universe_symbols SET enabled = FALSE WHERE symbol != 'NVDA'")
    db.execute("UPDATE monitor_rules SET last_triggered_at = NULL WHERE rule_id = ?", [rid])

    class _StubAdapter(USMarketAdapter):
        live=False
        def get_underlying_quote(self, symbol: str) -> UsQuoteSnapshot:
            if self.live:
                return UsQuoteSnapshot(symbol=symbol,price=145,source_mode="advanced_live",is_delayed=False,delay_minutes=0,timestamp_et=open_dt.isoformat())
            return UsQuoteSnapshot(symbol=symbol, price=145.0, is_delayed=True, delay_minutes=15)

        def get_underlying_bars(self, symbol: str, period: str = "day", limit: int = 120) -> list[UsBar]:
            return []

        def get_option_expirations(self, underlying: str) -> list[UsExpirationMeta]:
            return [UsExpirationMeta(expiration=f"2026-12-{day:02d}",dte=day-1,contract_count=1) for day in [4,11,18]]

        def get_option_chain(self, underlying: str, expiration: str) -> UsOptionChainSnapshot:
            return UsOptionChainSnapshot(
                underlying=underlying,
                expiration=expiration,
                spot_price=145.0,
                source_mode="advanced_live" if self.live else "starter_delayed",
                is_delayed=not self.live,delay_minutes=0 if self.live else 15,
                as_of=open_dt.isoformat() if self.live else "",
                calls=[
                    UsOptionContract(
                        occ_symbol=occ,
                        underlying=underlying,
                        expiration=expiration,
                        contract_type="call",
                        strike=150.0,
                        mid=5.5,
                        last=5.5,traded_at=open_dt.isoformat() if self.live else "",
                        is_delayed=not self.live,delay_minutes=0 if self.live else 15,
                        volume=1600,
                        open_interest=500,
                        implied_volatility=0.45,
                    )
                ],
                puts=[],
            )

        async def stream_live_events(self, symbols: Any, *, stop_event: Any = None) -> Any:
            if False:
                yield

    cfg = cfg_mod.get_settings()
    rt = get_redis_runtime(cfg)
    hooks = build_default_us_hooks(db, cfg, rt)
    closed_dt = datetime(2026, 12, 5, 12, 0, tzinfo=ZoneInfo("America/New_York"))
    open_dt = datetime(2026, 12, 1, 10, 45, tzinfo=ZoneInfo("America/New_York"))

    res_closed = run_us_once(db, None, cfg, WorkerSettings(), adapter=_StubAdapter(), redis_runtime=rt, hooks=hooks, now_utc=closed_dt)
    assert res_closed["rules_triggered"] == 0

    delayed=run_us_once(db,None,cfg,WorkerSettings(),adapter=_StubAdapter(),redis_runtime=rt,hooks=hooks,now_utc=open_dt)
    assert delayed["rules_triggered"]==0
    _StubAdapter.live=True
    res_open = run_us_once(db, None, cfg, WorkerSettings(), adapter=_StubAdapter(), redis_runtime=rt, hooks=hooks, now_utc=open_dt)
    assert res_open["rules_triggered"] == 1


def test_ws_us_options_immediate_publish_and_empty_target_uid_blocked(m3_ws_client: TestClient) -> None:
    user_a = _register(m3_ws_client, "ws_imm_user")
    rt = get_redis_runtime()

    with m3_ws_client.websocket_connect(f"/ws/us/options?token={user_a['access_token']}") as ws_a:
        hello = ws_a.receive_json()
        assert hello["type"] == "session_status"

        # Immediately publish right after session_status (no sleep) — subscription must already be active
        rt.publish_event(
            {
                "type": "rule_triggered",
                "target_user_id": "",
                "synthetic_ticks": False,
                "payload": {"rule_id": "r_empty_uid", "symbol": "NVDA"},
            },
            channel=US_ALERT_CHANNEL,
        )
        rt.publish_event(
            {
                "type": "rule_triggered",
                "synthetic_ticks": False,
                "payload": {"rule_id": "r_missing_uid", "symbol": "NVDA"},
            },
            channel=US_ALERT_CHANNEL,
        )
        rt.publish_event(
            {"type": "us_tick", "synthetic_ticks": False, "payload": {"symbol": "QQQ", "price": 512.34}},
            channel="pgc:us:ticks",
        )
        frame = ws_a.receive_json()
        assert frame["type"] == "us_tick"
        assert frame["payload"]["symbol"] == "QQQ"
        assert frame["synthetic_ticks"] is False


def test_copilot_draft_forbidden_terms_cross_occ_and_degenerate_chain(
    m3_ws_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    trader = _register(m3_ws_client, "cop_guard_user")
    headers = {"Authorization": f"Bearer {trader['access_token']}"}
    monkeypatch.setenv("LLM_API_KEY", "dummy_secret_key")

    def _valid_payload() -> dict[str, Any]:
        return {
            "draft_id": "draft-llm-ok",
            "underlying": "NVDA",
            "underlying_symbol": "NVDA",
            "spot_price": 145.0,
            "strategy_name": "NVDA 牛市看涨价差",
            "strategy_type": "BULL_CALL_SPREAD",
            "market_view": "温和看涨",
            "max_loss_usd": 250.0,
            "max_loss_estimate": 250.0,
            "max_profit_usd": 750.0,
            "breakevens": [147.5],
            "rationale": "基于 GEX 关键位构建定义风险价差。",
            "risk_warnings": ["注意 Theta 时间衰减。"],
            "legs": [
                {
                    "occ_symbol": "O:NVDA261218C00145000",
                    "option_symbol": "O:NVDA261218C00145000",
                    "underlying": "NVDA",
                    "option_type": "call",
                    "side": "BUY",
                    "strike": 145.0,
                    "expiration": "2026-12-18",
                    "dte": 16,
                    "quantity": 1,
                    "contracts": 1,
                    "entry_price": 5.5,
                    "ref_price": 5.5,
                    "iv": 0.45,
                }
            ],
            "is_delayed": True,
            "delay_minutes": 15,
            "engine_mode": "大模型",
        }

    # 1. Clean LLM draft is accepted as 大模型
    async def _llm_clean(*_a: Any, **_kw: Any) -> str:
        return json.dumps(_valid_payload(), ensure_ascii=False)

    monkeypatch.setattr(us_cop, "_call_llm_json", _llm_clean)
    ok_res = m3_ws_client.post(
        "/api/v1/us/copilot/strategy-draft",
        json={"underlying": "NVDA", "prompt": "NVDA 看涨"},
        headers=headers,
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["engine_mode"] == "大模型"

    # 2. Forbidden terms in strategy_name, market_view, risk_warnings -> fallback
    for patch_fn in (
        lambda p: p.__setitem__("strategy_name", "NVDA Massive API 策略"),
        lambda p: p.__setitem__("market_view", "基于 Redis 行情看涨"),
        lambda p: p.__setitem__("risk_warnings", ["内部工程调试警告"]),
    ):
        payload = _valid_payload()
        patch_fn(payload)

        async def _llm_bad_term(*_a: Any, _p: dict[str, Any] = payload, **_kw: Any) -> str:
            return json.dumps(_p, ensure_ascii=False)

        monkeypatch.setattr(us_cop, "_call_llm_json", _llm_bad_term)
        res = m3_ws_client.post(
            "/api/v1/us/copilot/strategy-draft",
            json={"underlying": "NVDA", "prompt": "NVDA 看涨"},
            headers=headers,
        )
        assert res.status_code == 200
        body = res.json()
        assert body["engine_mode"] == "内置量化策略引擎"
        assert not us_cop._draft_has_forbidden_terms(us_cop.OptionStrategyDraft.model_validate(body))

    # 3. Cross-underlying OCC in occ_symbol or option_symbol -> fallback
    for leg_patch in (
        lambda lg: lg.__setitem__("occ_symbol", "O:SPY261218C00500000"),
        lambda lg: lg.__setitem__("option_symbol", "O:SPY261218C00500000"),
    ):
        payload = _valid_payload()
        leg_patch(payload["legs"][0])

        async def _llm_cross_occ(*_a: Any, _p: dict[str, Any] = payload, **_kw: Any) -> str:
            return json.dumps(_p, ensure_ascii=False)

        monkeypatch.setattr(us_cop, "_call_llm_json", _llm_cross_occ)
        res = m3_ws_client.post(
            "/api/v1/us/copilot/strategy-draft",
            json={"underlying": "NVDA", "prompt": "NVDA 看涨"},
            headers=headers,
        )
        assert res.status_code == 200
        body = res.json()
        assert body["engine_mode"] == "内置量化策略引擎"
        assert all(lg["occ_symbol"].startswith("O:NVDA") for lg in body["legs"])

    # 4. Degenerate chain fallbacks (calls=[] & puts=[...], and single-put bearish)
    ctx = {"underlying": "NVDA", "spot_price": 145.0, "ivr": 55.0, "is_delayed": True, "delay_minutes": 15}
    put_one = {
        "occ_symbol": "O:NVDA261218P00140000",
        "underlying": "NVDA",
        "contract_type": "put",
        "strike": 140.0,
        "expiration": "2026-12-18",
        "mid": 3.2,
        "implied_volatility": 0.48,
    }
    call_one = {
        "occ_symbol": "O:NVDA261218C00150000",
        "underlying": "NVDA",
        "contract_type": "call",
        "strike": 150.0,
        "expiration": "2026-12-18",
        "mid": 4.1,
        "implied_volatility": 0.45,
    }

    bull_puts_only = us_cop._quant_strategy_draft_fallback(
        ctx,
        {"expiration": "2026-12-18", "spot_price": 145.0, "calls": [], "puts": [put_one]},
        "温和看涨策略",
        None,
        "内置量化策略引擎",
    )
    assert len(bull_puts_only.legs) == 1
    assert bull_puts_only.legs[0].option_type == "put"

    bear_single_put = us_cop._quant_strategy_draft_fallback(
        ctx,
        {"expiration": "2026-12-18", "spot_price": 145.0, "calls": [call_one], "puts": [put_one]},
        "看跌回调策略",
        None,
        "内置量化策略引擎",
    )
    assert len(bear_single_put.legs) == 1
    assert bear_single_put.legs[0].option_type == "put"
    assert bear_single_put.legs[0].side == "BUY"


def test_ws_us_options_clean_cancellation_no_unretrieved_task_exception(
    m3_ws_client: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Cancelling us_options_ws while receive_text disconnects must never leak unretrieved Task exceptions."""
    import asyncio
    import gc
    import logging

    from fastapi import WebSocketDisconnect

    from app.ws.us_options_ws import us_options_ws

    caplog.set_level(logging.ERROR, logger="asyncio")

    # 1. Test Starlette TestClient connect/disconnect cycle cleanly
    with m3_ws_client.websocket_connect("/ws/us/options") as ws_a, m3_ws_client.websocket_connect("/ws/us/options") as ws_b:
        assert ws_a.receive_json()["type"] == "session_status"
        assert ws_b.receive_json()["type"] == "session_status"

    # 2. Directly reproduce ASGI cancellation racing with WebSocketDisconnect in receive_text()
    async def _exercise_cancel_race() -> list[dict[str, Any]]:
        loop = asyncio.get_running_loop()
        loop_errors: list[dict[str, Any]] = []
        orig_handler = loop.get_exception_handler()
        loop.set_exception_handler(lambda _lp, ctx: loop_errors.append(ctx))
        try:
            recv_started = asyncio.Event()
            release_disconnect = asyncio.Event()

            class _FakeWebSocket:
                cookies: dict[str, str] = {}

                async def accept(self) -> None:
                    return None

                async def send_json(self, _data: dict[str, Any]) -> None:
                    return None

                async def receive_text(self) -> str:
                    recv_started.set()
                    await release_disconnect.wait()
                    raise WebSocketDisconnect(code=1000)

                async def close(self, code: int = 1000) -> None:
                    return None

            ws_task = asyncio.create_task(us_options_ws(_FakeWebSocket(), token=None))  # type: ignore[arg-type]
            await recv_started.wait()
            # Trigger disconnect right as outer handler task is cancelled
            release_disconnect.set()
            ws_task.cancel()
            await asyncio.gather(ws_task, return_exceptions=True)
            gc.collect()
            await asyncio.sleep(0)
            return loop_errors
        finally:
            loop.set_exception_handler(orig_handler)

    errors = asyncio.run(_exercise_cancel_race())
    assert errors == [], f"Unexpected asyncio loop errors: {errors}"
    assert not any(
        "Task exception was never retrieved" in rec.getMessage()
        for rec in caplog.records
    )
    rt = get_redis_runtime()
    for ch in ("pgc:us:ticks", "pgc:us:flow", "pgc:us:alerts"):
        assert len(rt._local_multi_subs.get(ch, set())) == 0
