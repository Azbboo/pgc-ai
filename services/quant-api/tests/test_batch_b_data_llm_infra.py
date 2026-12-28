"""Batch B verification tests: MeoZ Flagship QFQ/Risk, Massive Reference + US Events, Multi-Provider LLM Failover, DualLayer Hybrid Guard."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, create_access_token, hash_password, issue_refresh_token
from app.config import DEFAULT_SCHEMA_PATH, Settings, get_settings
from app.connectors import meoz_flagship
from app.connectors.meoz_adapter import MeoZForbiddenError
from app.connectors.us_market import massive_reference, us_events_calendar
from app.domains.admin.settings_store import KEY_LLM_CONFIG, get_setting
from app.domains.copilot.llm_gateway import call_openai_chat_metered
from app.domains.copilot.us_options_context import format_us_analyze_prompt_context
from app.infra.oltp_store import DualLayerStorageClient
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.services import llm_config_service
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def client_and_db(public_workspace, tmp_path: Path):
    reset_redis_runtime(None)
    db = DuckDBClient(tmp_path / "batch_b.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)
    db.close()


def _admin_headers(db: DuckDBClient, username: str = "batch_b_admin") -> dict[str, str]:
    uid = f"u-{username}"
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute("DELETE FROM users WHERE user_id = ? OR username = ?", [uid, username])
    db.execute(
        """
        INSERT INTO users (
            user_id, username, display_name, password_hash, role,
            status, token_version, must_change_password, created_at
        )
        VALUES (?, ?, ?, ?, 'admin', 'active', 1, FALSE, ?)
        """,
        [uid, username, "Admin", hash_password("BatchBPass123!"), now],
    )
    sid = str(uuid.uuid4())
    cfg = get_settings()
    issue_refresh_token(db, uid, cfg, session_id=sid, token_version=1, device_label="TestClient")
    tok = create_access_token(
        AuthUser(user_id=uid, username=username, display_name="Admin", role="admin"),
        cfg,
        token_version=1,
        session_id=sid,
    )
    return {"Authorization": f"Bearer {tok}"}


# --- B1: MeoZ Flagship QFQ Adjustment, 403 Downgrade & Endpoints ---


def test_b1_qfq_adjustment_math_and_zero_guard() -> None:
    bars = [
        {
            "iso": "2026-01-02",
            "open": 20.0,
            "high": 22.0,
            "low": 19.0,
            "close": 21.0,
            "prev_close": 20.0,
            "pct_chg": 5.0,
            "vol": 1000.0,
        },
        {
            "iso": "2026-01-03",
            "open": 10.5,
            "high": 11.0,
            "low": 10.0,
            "close": 10.8,
            "prev_close": 10.5,
            "pct_chg": 2.86,
            "vol": 2000.0,
        },
    ]
    # 2-for-1 split on 2026-01-03 -> factor doubles from 1.0 to 2.0
    adj, changed = meoz_flagship.apply_qfq_adjustment(bars, {"2026-01-02": 1.0, "2026-01-03": 2.0})
    assert changed is True
    assert adj[0]["close"] == pytest.approx(10.5, rel=1e-4)
    assert adj[0]["open"] == pytest.approx(10.0, rel=1e-4)
    assert adj[0]["pct_chg"] == 5.0  # pct_chg never distorted
    assert adj[0]["vol"] == 1000.0
    assert adj[1]["close"] == pytest.approx(10.8, rel=1e-4)

    # Zero factor guard -> no division by zero
    same, changed_zero = meoz_flagship.apply_qfq_adjustment(bars, {"2026-01-02": 0.0, "2026-01-03": 0.0})
    assert changed_zero is False
    assert same == bars


def test_b1_flagship_403_downgrade_and_market_routes(monkeypatch: pytest.MonkeyPatch, client_and_db) -> None:
    client, _db = client_and_db
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(meoz_flagship, "get_redis_runtime", lambda _cfg=None: rt)

    calls = {"n": 0}

    class _FakeForbiddenAdapter:
        def query(self, *_args: Any, **_kwargs: Any) -> list[dict[str, Any]]:
            calls["n"] += 1
            raise MeoZForbiddenError("plan restricted")

        def close(self) -> None:
            return None

    cfg_with_key = Settings(meoz_api_key="test-meoz-secret-value")  # type: ignore[arg-type]
    monkeypatch.setattr(meoz_flagship, "get_meoz_adapter", lambda _cfg=None: _FakeForbiddenAdapter())

    rows1, ok1 = meoz_flagship._safe_flagship_query(
        "daily_auc_detail", params={"symbols": "600410"}, settings=cfg_with_key
    )
    rows2, ok2 = meoz_flagship._safe_flagship_query(
        "daily_auc_detail", params={"symbols": "600410"}, settings=cfg_with_key
    )
    assert (rows1, ok1) == ([], False)
    assert (rows2, ok2) == ([], False)
    assert calls["n"] == 1  # second call short-circuited by 6h Redis capability cache

    r_k = client.get(
        "/api/v1/market/kline/600410.SH", params={"period": "day", "range": "6m", "adjust": "none"}
    )
    assert r_k.status_code == 200
    assert r_k.json()["adjust_mode"] == "none"
    assert r_k.json()["adj_applied"] is False

    r_f = client.get("/api/v1/market/fundamentals/600410.SH")
    assert r_f.status_code == 200
    body_f = r_f.json()
    assert body_f["symbol"] == "600410.SH"
    assert "flow_5m" in body_f and "auction_ticks" in body_f

    r_e = client.get("/api/v1/market/emotion-minute", headers=_admin_headers(_db))
    assert r_e.status_code == 200
    assert "points" in r_e.json()


# --- B2: Massive Reference & Free-Tier US Events Calendar ---


def test_b2_massive_reference_and_us_events_graceful_and_parsed(
    monkeypatch: pytest.MonkeyPatch, client_and_db
) -> None:
    client, _db = client_and_db
    rt = RedisRuntime(redis_url="")
    cfg_empty = Settings(massive_api_key=None, fmp_api_key=None, finnhub_api_key=None)  # type: ignore[arg-type]

    # Honest zero-fake degradation when keys are absent
    assert massive_reference.fetch_us_news("NVDA", settings=cfg_empty, rt=rt) == []
    assert massive_reference.fetch_us_financials("NVDA", settings=cfg_empty, rt=rt) == []
    assert massive_reference.fetch_us_corporate_actions("NVDA", settings=cfg_empty, rt=rt) == {
        "dividends": [],
        "splits": [],
    }
    earn_empty = us_events_calendar.fetch_us_earnings_calendar("NVDA", settings=cfg_empty, rt=rt)
    assert earn_empty["source"] == "unconfigured"
    assert earn_empty["next_earnings"] is None
    assert earn_empty["iv_crush_risk"] is False

    # Earnings IV-crush parsing (within 14 days vs >14 days)
    near_dt = (us_events_calendar.today_et() + timedelta(days=5)).isoformat()
    far_dt = (us_events_calendar.today_et() + timedelta(days=30)).isoformat()
    parsed_near = us_events_calendar._parse_earnings_rows(
        "NVDA",
        [{"date": near_dt, "hour": "amc", "epsEstimate": 0.85, "quarter": 4, "year": 2026}],
        "finnhub",
    )
    assert parsed_near["days_to_earnings"] == 5
    assert parsed_near["iv_crush_risk"] is True
    assert parsed_near["next_earnings"]["eps_estimate"] == 0.85

    parsed_far = us_events_calendar._parse_earnings_rows(
        "AAPL",
        [{"date": far_dt, "hour": "bmo", "epsEstimate": 1.62}],
        "fmp",
    )
    assert parsed_far["days_to_earnings"] == 30
    assert parsed_far["iv_crush_risk"] is False

    # Copilot prompt surfaces earnings IV-crush warning
    prompt_txt = format_us_analyze_prompt_context(
        {
            "underlying": "NVDA",
            "spot_price": 135.0,
            "pct_chg": 1.5,
            "ivr": 62.0,
            "expirations": [{"expiration": near_dt, "dte": 5}],
            "call_wall": 145.0,
            "put_wall": 125.0,
            "zero_gamma_flip": 132.0,
            "max_pain": 135.0,
            "total_net_gex": 1200000.0,
            "recent_flow_30m": [],
            "upcoming_earnings": parsed_near,
            "recent_news": [{"title": "NVIDIA launches next-gen Rubin rack"}],
        }
    )
    assert "IV Crush" in prompt_txt
    assert "Rubin" in prompt_txt

    # Live HTTP route `/api/v1/us/events/NVDA`
    monkeypatch.setattr(
        us_events_calendar,
        "get_us_symbol_events_bundle",
        lambda sym, settings=None, rt=None: {
            "symbol": sym,
            "earnings": parsed_near,
            "macro": {"events": [], "source": "unconfigured"},
            "news": [],
            "corporate_actions": {"dividends": [], "splits": []},
            "financials": [],
            "market_status": {"market": "closed", "upcoming_holidays": []},
        },
    )
    # Also patch the imported reference inside app.routes.us_options
    from app.routes import us_options as us_opt_route

    monkeypatch.setattr(
        us_opt_route,
        "get_us_symbol_events_bundle",
        lambda sym, settings=None, rt=None: {
            "symbol": sym,
            "earnings": parsed_near,
            "macro": {"events": [], "source": "unconfigured"},
            "news": [],
            "corporate_actions": {"dividends": [], "splits": []},
            "financials": [],
            "market_status": {"market": "closed", "upcoming_holidays": []},
        },
    )
    ev_resp = client.get("/api/v1/us/events/NVDA")
    assert ev_resp.status_code == 200, ev_resp.text
    ev_data = ev_resp.json()
    assert ev_data["symbol"] == "NVDA"
    assert ev_data["earnings"]["iv_crush_risk"] is True


# --- B3: Multi-Provider LLM Tier Routing, Encrypted Storage & Failover ---


def test_b3_multi_provider_tier_routes_encryption_redaction_and_failover(
    monkeypatch: pytest.MonkeyPatch,
    client_and_db,
) -> None:
    client, db = client_and_db
    admin_h = _admin_headers(db, username="b3_llm_admin")
    secret_primary = "sk-primary-secret-99999"
    secret_reason = "sk-reasoning-provider-88888"
    secret_fb = "sk-fallback-provider-77777"

    try:
        r_put = client.put(
            "/api/v1/agents/config",
            headers=admin_h,
            json={
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-chat",
                "api_key": secret_primary,
                "tier_routes": {
                    "reasoning": {
                        "base_url": "https://openrouter.ai/api/v1",
                        "model": "deepseek/deepseek-r1",
                        "api_key": secret_reason,
                        "enabled": True,
                    },
                    "fallback": {
                        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                        "model": "qwen-max",
                        "api_key": secret_fb,
                        "enabled": True,
                    },
                },
            },
        )
        assert r_put.status_code == 200, r_put.text
        resp_text = r_put.text
        assert secret_primary not in resp_text
        assert secret_reason not in resp_text
        assert secret_fb not in resp_text
        tr = r_put.json()["tier_routes"]
        assert tr["reasoning"]["has_api_key"] is True
        assert tr["reasoning"]["model"] == "deepseek/deepseek-r1"
        assert tr["fallback"]["has_api_key"] is True

        # Verify DB persistence encrypts per-tier keys with enc:v1:
        raw_saved = get_setting(db, KEY_LLM_CONFIG, {})
        assert str(raw_saved["api_key"]).startswith("enc:v1:")
        assert str(raw_saved["tier_routes"]["reasoning"]["api_key"]).startswith("enc:v1:")
        assert str(raw_saved["tier_routes"]["fallback"]["api_key"]).startswith("enc:v1:")
        assert secret_reason not in str(raw_saved)
        assert secret_fb not in str(raw_saved)

        # Reload from DB cleanly & verify route chain priority
        llm_config_service._runtime_llm_cfg.clear()
        llm_config_service.load_persisted_llm_config(db)
        chain = llm_config_service.resolve_llm_route_chain("reasoning", db=db)
        assert chain[0] == ("https://openrouter.ai/api/v1", "deepseek/deepseek-r1", secret_reason)
        assert ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-max", secret_fb) in chain

        # Verify zero secret leakage in admin audit logs
        logs_r = client.get(
            "/api/v1/admin/logs", headers=admin_h, params={"category": "admin_action", "limit": 20}
        )
        assert logs_r.status_code == 200
        for secret in (secret_primary, secret_reason, secret_fb):
            assert secret not in logs_r.text

        # Test automatic failover in call_openai_chat_metered (503 primary -> 200 fallback)
        called_urls: list[str] = []

        class _FakeResp:
            def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
                self.status_code = status_code
                self._payload = payload

            def json(self) -> dict[str, Any]:
                return self._payload

        class _FakeAsyncClient:
            def __init__(self, **_kwargs: Any) -> None:
                pass

            async def __aenter__(self) -> _FakeAsyncClient:
                return self

            async def __aexit__(self, *_args: Any) -> None:
                return None

            async def post(self, url: str, **_kwargs: Any) -> _FakeResp:
                called_urls.append(url)
                if "openrouter.ai" in url:
                    return _FakeResp(503, {"error": "overloaded"})
                return _FakeResp(
                    200,
                    {
                        "choices": [{"message": {"content": "降级容灾模型研判成功"}}],
                        "usage": {"prompt_tokens": 20, "completion_tokens": 12},
                    },
                )

        from app.domains.copilot import llm_gateway

        monkeypatch.setattr(llm_gateway.httpx, "AsyncClient", _FakeAsyncClient)
        txt, p_tok, c_tok = asyncio.run(
            call_openai_chat_metered(
                base_url=chain[0][0],
                model=chain[0][1],
                api_key=chain[0][2],
                messages=[{"role": "user", "content": "诊断 600410"}],
                bypass_request_guard=True,
                fallback_routes=chain[1:],
            )
        )
        assert txt == "降级容灾模型研判成功"
        assert (p_tok, c_tok) == (20, 12)
        assert len(called_urls) == 2
        assert "openrouter.ai" in called_urls[0]
    finally:
        # Clean up runtime/persisted test secrets
        client.put(
            "/api/v1/agents/config",
            headers=admin_h,
            json={"api_key": "", "tier_routes": {"reasoning": None, "fallback": None}},
        )


# --- B4: DualLayerStorageClient Strict Hybrid SQL Rejection ---


def test_b4_dual_layer_rejects_hybrid_oltp_olap_sql() -> None:
    class _StubLayer:
        def __init__(self, name: str) -> None:
            self.name = name

        def fetchall_dicts(self, sql: str, _params: Any = None) -> list[dict[str, Any]]:
            return [{"layer": self.name, "sql": sql}]

    dual = DualLayerStorageClient(_StubLayer("olap"), _StubLayer("oltp"))  # type: ignore[arg-type]

    oltp_res = dual.fetchall_dicts("SELECT user_id FROM users WHERE status = 'active'")
    olap_res = dual.fetchall_dicts("SELECT symbol FROM daily_quotes LIMIT 5")
    assert oltp_res[0]["layer"] == "oltp"
    assert olap_res[0]["layer"] == "olap"

    with pytest.raises(RuntimeError, match="Hybrid OLTP\\+OLAP SQL is forbidden"):
        dual.fetchall_dicts(
            "SELECT u.user_id, q.close FROM users u JOIN daily_quotes q ON u.user_id = q.symbol"
        )
