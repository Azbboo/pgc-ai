"""O4 MeoZ Live Enrichment 0-ImportError pure-assertion regression tests.

Covers:
- Strict authentication (unauthenticated HTTP 401 on both new routes)
- Strict A-share symbol / exchange prefix validation (422) & extreme/invalid as_of dates (422)
- Strict point-in-time historical causality (`as_of < today_cn`):
  - `themes/hot-live` executes 0 external MeoZ calls and returns `historical_unavailable`
  - `interactive_qa` excludes future/invalid timestamps
  - `top10_holders` hides future or undated quarters with `holders_status="historical_unavailable"`
  - `ex_rights` excludes unannounced future ex-rights dates
- Positive-only Redis caching (hits reuse cache; upstream errors NEVER write negative cache)
- Redis disconnection graceful degradation (falls back to direct fetch without 500)
"""

from __future__ import annotations

import importlib
import importlib.util
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, create_access_token, hash_password, issue_refresh_token
from app.config import DEFAULT_SCHEMA_PATH, Settings, get_settings
from app.connectors.meoz_adapter import MeoZError
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def _require_module(module_name: str) -> Any:
    """Assert module exists before importing so base_sha fails with pure AssertionError (0 ImportError)."""
    spec = importlib.util.find_spec(module_name)
    assert spec is not None, f"Expected module {module_name} to exist"
    return importlib.import_module(module_name)


@pytest.fixture(scope="module")
def _module_env(tmp_path_factory: pytest.TempPathFactory):
    reset_redis_runtime(None)
    db = DuckDBClient(tmp_path_factory.mktemp("o4_enrich") / "o4_enrich.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_redis_runtime(None)
    reset_db_singleton(None)
    db.close()


@pytest.fixture()
def env(_module_env):
    reset_redis_runtime(None)
    return _module_env


def _user_headers(db: DuckDBClient, username: str = "o4_trader") -> dict[str, str]:
    uid = f"u-{username}"
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute("DELETE FROM users WHERE user_id = ? OR username = ?", [uid, username])
    db.execute(
        """
        INSERT INTO users (
            user_id, username, display_name, password_hash, role,
            status, token_version, must_change_password, created_at
        )
        VALUES (?, ?, ?, ?, 'trader', 'active', 1, FALSE, ?)
        """,
        [uid, username, "Trader", hash_password("O4Pass123!"), now],
    )
    sid = str(uuid.uuid4())
    cfg = get_settings()
    issue_refresh_token(db, uid, cfg, session_id=sid, token_version=1, device_label="O4Test")
    tok = create_access_token(
        AuthUser(user_id=uid, username=username, display_name="Trader", role="trader"),
        cfg,
        token_version=1,
        session_id=sid,
    )
    return {"Authorization": f"Bearer {tok}"}


def test_unauthenticated_requests_return_401(env) -> None:
    client, _db = env
    r1 = client.get("/api/v1/market/enrichment/600519.SH")
    r2 = client.get("/api/v1/market/themes/hot-live")
    assert r1.status_code == 401
    assert r2.status_code == 401


@pytest.mark.parametrize(
    "bad_symbol",
    ["600519.SZ", "000001.SH", "300750.BJ", "920001.SH", "INVALID", "12345.SH"],
)
def test_invalid_symbol_or_exchange_mismatch_returns_422(env, bad_symbol: str) -> None:
    client, db = env
    headers = _user_headers(db)
    resp = client.get(f"/api/v1/market/enrichment/{bad_symbol}", headers=headers)
    assert resp.status_code == 422


@pytest.mark.parametrize(
    "bad_date",
    ["0001-01-01", "1989-12-31", "2100-01-01", "2026-02-30", "2026-13-01", "not-a-date"],
)
def test_invalid_or_extreme_as_of_date_returns_422(env, bad_date: str) -> None:
    client, db = env
    headers = _user_headers(db)
    r1 = client.get("/api/v1/market/enrichment/600519.SH", params={"as_of": bad_date}, headers=headers)
    r2 = client.get("/api/v1/market/themes/hot-live", params={"as_of": bad_date}, headers=headers)
    assert r1.status_code == 422
    assert r2.status_code == 422


def test_historical_theme_hot_live_makes_zero_meoz_calls(monkeypatch: pytest.MonkeyPatch, env) -> None:
    client, db = env
    conn_mod = _require_module("app.connectors.meoz_live_enrichment")
    svc_mod = _require_module("app.domains.market.live_enrichment_service")

    calls = {"n": 0}

    def _forbidden_call(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        calls["n"] += 1
        raise AssertionError("Historical themes/hot-live MUST NOT call MeoZ!")

    monkeypatch.setattr(conn_mod, "fetch_theme_hot_kp", _forbidden_call)
    monkeypatch.setattr(svc_mod.sessions, "now_cn", lambda: datetime(2026, 12, 28, 10, 30, tzinfo=svc_mod._CN_TZ))

    headers = _user_headers(db)
    resp = client.get("/api/v1/market/themes/hot-live", params={"as_of": "2026-12-20"}, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_historical"] is True
    assert body["status"] == "historical_unavailable"
    assert body["items"] == []
    assert calls["n"] == 0


def test_historical_enrichment_blocks_future_qa_holders_and_ex_rights(
    monkeypatch: pytest.MonkeyPatch, env
) -> None:
    client, db = env
    conn_mod = _require_module("app.connectors.meoz_live_enrichment")
    svc_mod = _require_module("app.domains.market.live_enrichment_service")
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(svc_mod, "get_redis_runtime", lambda _cfg=None: rt)
    monkeypatch.setattr(svc_mod.sessions, "now_cn", lambda: datetime(2026, 12, 28, 14, 0, tzinfo=svc_mod._CN_TZ))

    # Even if upstream leaks future or undated records, service MUST strictly strip them.
    monkeypatch.setattr(
        conn_mod,
        "fetch_interactive_qa",
        lambda *_a, **_kw: {
            "status": "ok",
            "items": [],
            "raw_items": [
                {
                    "qa_id": "past-ok",
                    "question": "三季度产能如何？",
                    "answer": "产能利用率保持高位。",
                    "question_time": "2026-10-10 09:30:00",
                    "answer_time": "2026-10-10 23:59:59",
                    "event_date": "2026-10-10",
                    "published_at": "2026-10-10 23:59:59",
                },
                {
                    "qa_id": "future-leak",
                    "question": "四季度订单暴增了吗？",
                    "answer": "未来公告内容不应泄漏。",
                    "question_time": "2026-10-11 00:00:01",
                    "answer_time": "2026-10-11 08:00:00",
                    "event_date": "2026-10-11",
                    "published_at": "2026-10-11 08:00:00",
                },
                {
                    "qa_id": "no-time-leak",
                    "question": "缺失时间的问题",
                    "answer": "缺失时间的回答",
                    "question_time": None,
                    "answer_time": None,
                    "event_date": None,
                    "published_at": None,
                },
                {
                    "qa_id": "bad-time-leak",
                    "question": "越界时间",
                    "answer": "非法日期",
                    "question_time": "2026-02-30 10:00:00",
                    "answer_time": "2026-02-30 12:00:00",
                    "event_date": "2026-02-30",
                    "published_at": "2026-02-30 12:00:00",
                },
            ],
        },
    )
    # Holders only has future announcement + undated row -> MUST hide & mark historical_unavailable
    monkeypatch.setattr(
        conn_mod,
        "fetch_top10_float_holders",
        lambda *_a, **_kw: {
            "status": "ok",
            "rows": [
                {
                    "report_date": "2026-09-30",
                    "announce_date": "2026-10-28",
                    "rank": 1,
                    "holder_name": "中央汇金资产管理有限责任公司",
                    "hold_ratio_pct": 8.12,
                },
                {
                    "report_date": "2026-06-30",
                    "announce_date": None,
                    "rank": 2,
                    "holder_name": "无披露日机构",
                    "hold_ratio_pct": 3.45,
                },
            ],
        },
    )
    monkeypatch.setattr(
        conn_mod,
        "fetch_stock_ex_rights",
        lambda *_a, **_kw: {
            "status": "ok",
            "items": [],
            "raw_items": [
                {
                    "ex_date": "2026-06-18",
                    "ann_date": "2026-06-10",
                    "cash_div_per_10": 12.5,
                    "bonus_per_10": 0.0,
                    "transfer_per_10": 0.0,
                    "rights_per_10": 0.0,
                    "plan_summary": "每10股派12.5元",
                },
                {
                    "ex_date": "2026-11-15",
                    "ann_date": None,
                    "cash_div_per_10": 5.0,
                    "bonus_per_10": 0.0,
                    "transfer_per_10": 0.0,
                    "rights_per_10": 0.0,
                    "plan_summary": "每10股派5元",
                },
            ],
        },
    )

    headers = _user_headers(db)
    resp = client.get("/api/v1/market/enrichment/600519.SH", params={"as_of": "2026-10-10"}, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_historical"] is True
    assert [it["qa_id"] for it in body["interactive_qa"]["items"]] == ["past-ok"]
    assert body["holders_status"] == "historical_unavailable"
    assert body["top10_holders"]["status"] == "historical_unavailable"
    assert body["top10_holders"]["items"] == []
    assert [it["ex_date"] for it in body["ex_rights"]["items"]] == ["2026-06-18"]


def test_redis_positive_cache_hit_and_never_negative_caches_errors(
    monkeypatch: pytest.MonkeyPatch, env
) -> None:
    client, db = env
    conn_mod = _require_module("app.connectors.meoz_live_enrichment")
    svc_mod = _require_module("app.domains.market.live_enrichment_service")
    rt = RedisRuntime(redis_url="")
    monkeypatch.setattr(svc_mod, "get_redis_runtime", lambda _cfg=None: rt)

    state = {"fail": True, "hot_calls": 0, "qa_calls": 0}

    def _fake_hot(limit: int = 20, **_kw: Any) -> dict[str, Any]:
        state["hot_calls"] += 1
        if state["fail"]:
            return {"status": "unavailable", "items": [], "updated_at": None, "note": "上游超时"}
        return {
            "status": "ok",
            "updated_at": "2026-12-28 10:15:00",
            "items": [
                {
                    "rank": 1,
                    "theme_symbol": "801807k",
                    "theme_name": "商业航天",
                    "board_date": "2026-12-28",
                    "updated_at": "2026-12-28 10:15:00",
                    "pct_chg": 4.25,
                }
            ][:limit],
            "note": None,
        }

    def _fake_qa(*_a: Any, **_kw: Any) -> dict[str, Any]:
        state["qa_calls"] += 1
        if state["fail"]:
            return {"status": "unavailable", "items": [], "raw_items": [], "note": "超时"}
        item = {
            "qa_id": "qa-1",
            "question": "是否涉及商业航天？",
            "answer": "公司已有相关配套业务。",
            "question_time": "2026-12-27 10:00:00",
            "answer_time": "2026-12-27 17:00:00",
            "event_date": "2026-12-27",
            "published_at": "2026-12-27 17:00:00",
            "revision_no": 1,
            "version_ambiguous": False,
        }
        return {"status": "ok", "items": [item], "raw_items": [item]}

    monkeypatch.setattr(conn_mod, "fetch_theme_hot_kp", _fake_hot)
    monkeypatch.setattr(conn_mod, "fetch_interactive_qa", _fake_qa)
    monkeypatch.setattr(conn_mod, "fetch_top10_float_holders", lambda *_a, **_kw: {"status": "ok", "rows": []})
    monkeypatch.setattr(conn_mod, "fetch_stock_ex_rights", lambda *_a, **_kw: {"status": "ok", "items": []})

    headers = _user_headers(db)
    # 1st call fails -> MUST NOT negative-cache
    r_fail = client.get("/api/v1/market/themes/hot-live", headers=headers)
    assert r_fail.status_code == 200
    assert r_fail.json()["status"] == "unavailable"
    assert state["hot_calls"] == 1

    r_qa_fail = client.get("/api/v1/market/enrichment/000001.SZ", headers=headers)
    assert r_qa_fail.status_code == 200
    assert r_qa_fail.json()["qa_status"] == "unavailable"
    assert state["qa_calls"] == 1

    # Upstream recovers -> 2nd call MUST hit upstream (not locked out by negative cache), 3rd hits Redis!
    state["fail"] = False
    r_ok1 = client.get("/api/v1/market/themes/hot-live", headers=headers)
    r_ok2 = client.get("/api/v1/market/themes/hot-live", headers=headers)
    assert r_ok1.json()["status"] == "ok"
    assert r_ok1.json()["items"][0]["theme_name"] == "商业航天"
    assert r_ok2.json()["items"][0]["theme_name"] == "商业航天"
    assert state["hot_calls"] == 2

    r_qa_ok1 = client.get("/api/v1/market/enrichment/000001.SZ", headers=headers)
    r_qa_ok2 = client.get("/api/v1/market/enrichment/000001.SZ", headers=headers)
    assert r_qa_ok1.json()["qa_status"] == "ok"
    assert r_qa_ok2.json()["interactive_qa"]["items"][0]["qa_id"] == "qa-1"
    assert state["qa_calls"] == 2


def test_redis_disconnect_degrades_gracefully_without_500(monkeypatch: pytest.MonkeyPatch, env) -> None:
    client, db = env
    conn_mod = _require_module("app.connectors.meoz_live_enrichment")
    svc_mod = _require_module("app.domains.market.live_enrichment_service")

    class _BrokenRedis:
        def get_json(self, _key: str) -> Any:
            raise ConnectionError("Redis connection refused")

        def set_json(self, _key: str, _val: Any, *, ttl_seconds: float = 60.0) -> bool:
            raise ConnectionError("Redis connection refused")

    monkeypatch.setattr(svc_mod, "get_redis_runtime", lambda _cfg=None: _BrokenRedis())
    monkeypatch.setattr(
        conn_mod,
        "fetch_theme_hot_kp",
        lambda **_kw: {
            "status": "ok",
            "updated_at": "2026-12-28 10:30:00",
            "items": [{"rank": 1, "theme_symbol": "801900k", "theme_name": "人形机器人"}],
        },
    )

    headers = _user_headers(db)
    resp = client.get("/api/v1/market/themes/hot-live", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert resp.json()["items"][0]["theme_name"] == "人形机器人"


def test_connector_adapter_error_and_params_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    conn_mod = _require_module("app.connectors.meoz_live_enrichment")
    seen: list[tuple[str, dict[str, Any], bool]] = []

    class _FakeAdapter:
        def query(
            self,
            apiname: str,
            params: dict[str, Any] | None = None,
            fields: str | None = None,
            *,
            force_history: bool = False,
            **_kw: Any,
        ) -> list[dict[str, Any]]:
            seen.append((apiname, dict(params or {}), force_history))
            if apiname == "interactive_qa":
                raise MeoZError("upstream timeout", status_code=504, apiname=apiname)
            if apiname == "theme_hot_kp":
                assert params == {}, "theme_hot_kp params MUST be strictly empty dict"
                return [{"date": "20261228", "rank": 1, "theme_symbol": "801807k", "theme_name": "低空经济", "updated_at": "2026-12-28 10:00:00"}]
            if apiname == "stock_ex_rights":
                return [{"symbol": "600519", "ex_date": "20260620", "cash_div_tax": 3.0, "bonus_ratio": 0.0, "transfer_ratio": 0.0, "rights_ratio": 0.0, "dr": 1.018}]
            return []

        def close(self) -> None:
            return None

    cfg = Settings(meoz_api_key="test-secret-do-not-leak")  # type: ignore[arg-type]
    monkeypatch.setattr(conn_mod, "get_meoz_adapter", lambda _cfg=None: _FakeAdapter())

    qa_res = conn_mod.fetch_interactive_qa("600519.SH", settings=cfg)
    assert qa_res["status"] == "unavailable"
    assert qa_res["items"] == []

    hot_res = conn_mod.fetch_theme_hot_kp(settings=cfg)
    assert hot_res["status"] == "ok"
    assert hot_res["items"][0]["theme_name"] == "低空经济"

    ex_res = conn_mod.fetch_stock_ex_rights("600519.SH", settings=cfg)
    assert ex_res["status"] == "ok"
    assert ex_res["items"][0]["plan_summary"] == "每10股派30元"
    assert any(api == "stock_ex_rights" and fh is True for api, _, fh in seen)
