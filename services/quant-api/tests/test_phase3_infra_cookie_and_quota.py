"""Phase 3 Infrastructure, HttpOnly Cookie + Rotating Refresh Token, Single-Flight, Quota & Dual-Layer Storage Tests."""

from __future__ import annotations

import asyncio
import importlib.util
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth.security import ACCESS_COOKIE_NAME, REFRESH_COOKIE_NAME
from app.config import DEFAULT_SCHEMA_PATH
from app.infra.oltp_store import (
    DualLayerStorageClient,
    classify_sql_layer,
    translate_duckdb_sql_to_postgres,
)
from app.infra.redis_client import INTRADAY_EVENTS_CHANNEL, RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def phase3_client(public_workspace, tmp_path):
    db = DuckDBClient(tmp_path / "phase3_test.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    reset_redis_runtime(RedisRuntime(""))
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_redis_runtime(None)
    reset_db_singleton(None)


def test_httponly_cookie_auth_refresh_rotation_and_logout_revocation(phase3_client) -> None:
    client, _db = phase3_client

    # 1. Register issues HttpOnly access & refresh cookies
    reg = client.post(
        "/api/v1/auth/register",
        json={"username": "cookie_trader", "password": "password123", "display_name": "CookieTrader"},
    )
    assert reg.status_code == 200
    set_cookie_hdrs = reg.headers.get_list("set-cookie")
    joined = "\n".join(set_cookie_hdrs).lower()
    assert f"{ACCESS_COOKIE_NAME}=" in joined and "httponly" in joined
    assert f"{REFRESH_COOKIE_NAME}=" in joined

    first_refresh = client.cookies.get(REFRESH_COOKIE_NAME)
    assert first_refresh

    # 2. Authenticate /auth/me via HttpOnly cookie ONLY (zero Authorization Bearer header!)
    me_res = client.get("/api/v1/auth/me")
    assert me_res.status_code == 200
    assert me_res.json()["user"]["username"] == "cookie_trader"

    # 3. Rotate refresh token via /auth/refresh
    ref_res = client.post("/api/v1/auth/refresh")
    assert ref_res.status_code == 200
    rotated_refresh = client.cookies.get(REFRESH_COOKIE_NAME)
    assert rotated_refresh and rotated_refresh != first_refresh

    # 4. Replaying the old (already rotated) refresh token MUST fail with 401
    replay = client.post("/api/v1/auth/refresh", cookies={REFRESH_COOKIE_NAME: first_refresh})
    assert replay.status_code == 401

    # 5. Logout revokes the active refresh token & clears cookies
    lo = client.post("/api/v1/auth/logout")
    assert lo.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.post("/api/v1/auth/refresh", cookies={REFRESH_COOKIE_NAME: rotated_refresh}).status_code == 401


def test_redis_runtime_single_flight_coalesces_concurrent_misses() -> None:
    rt = RedisRuntime("")
    calls = 0
    lock = threading.Lock()

    def slow_upstream() -> dict[str, int]:
        nonlocal calls
        time.sleep(0.08)
        with lock:
            calls += 1
        return {"bars": 120}

    results: list[dict[str, int]] = []

    def worker() -> None:
        results.append(rt.single_flight("kline:test:600410.SH", slow_upstream, ttl_seconds=30.0))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 8
    assert all(r == {"bars": 120} for r in results)
    assert calls == 1


def test_copilot_quota_enforces_429_for_guest_and_bypasses_admin(phase3_client, monkeypatch) -> None:
    client, db = phase3_client
    import app.config as cfg_mod

    monkeypatch.setenv("LLM_QUOTA_PER_HOUR_GUEST", "2")
    monkeypatch.setenv("LLM_QUOTA_PER_HOUR_USER", "3")
    cfg_mod.get_settings.cache_clear()

    # Guest allowed twice, 3rd call hits 429
    for _ in range(2):
        r = client.post("/api/v1/agents/diagnose", json={"symbol": "600410.SH", "question": "测试额度"})
        assert r.status_code == 200
    blocked = client.post("/api/v1/agents/diagnose", json={"symbol": "600410.SH", "question": "超额测试"})
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers

    # Admin bypasses quota
    reg = client.post("/api/v1/auth/register", json={"username": "quota_admin", "password": "password123"})
    uid = reg.json()["user"]["user_id"]
    db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [uid])
    hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    for _ in range(4):
        ok = client.post(
            "/api/v1/agents/diagnose",
            headers=hdr,
            json={"symbol": "600410.SH", "question": "管理员测试"},
        )
        assert ok.status_code == 200


def test_pubsub_local_fanout_and_oltp_olap_routing(tmp_path) -> None:
    # 1. Verify Pub/Sub event delivery
    rt = RedisRuntime("")
    received: list[dict] = []

    async def _run_pubsub() -> None:
        async def _consumer() -> None:
            async for ev in rt.subscribe_events(channel=INTRADAY_EVENTS_CHANNEL):
                received.append(ev)
                break

        task = asyncio.create_task(_consumer())
        await asyncio.sleep(0.02)
        delivered = rt.publish_event({"type": "heartbeat", "label": "实时同步"}, channel=INTRADAY_EVENTS_CHANNEL)
        assert delivered == 1
        await asyncio.wait_for(task, timeout=2.0)

    asyncio.run(_run_pubsub())
    assert received == [{"type": "heartbeat", "label": "实时同步"}]

    # 2. Verify OLTP/OLAP SQL routing & PostgreSQL upsert translation
    assert classify_sql_layer("SELECT * FROM users WHERE user_id = ?") == "oltp"
    assert classify_sql_layer("INSERT INTO refresh_tokens (token_id) VALUES (?)") == "oltp"
    assert classify_sql_layer("SELECT * FROM screener_daily_snapshot WHERE trade_date = ?") == "olap"
    assert classify_sql_layer("SELECT * FROM user_watchlists w JOIN screener_daily_snapshot s ON w.symbol = s.symbol") == "hybrid"

    pg_sql, binds = translate_duckdb_sql_to_postgres(
        "INSERT OR REPLACE INTO user_watchlists (user_id, market, symbol, group_name) VALUES (?, ?, ?, ?)",
        ["u1", "CN_A", "600410.SH", "核心"],
    )
    assert "ON CONFLICT (user_id, market, symbol) DO UPDATE SET group_name = EXCLUDED.group_name" in pg_sql
    assert binds == {"p0": "u1", "p1": "CN_A", "p2": "600410.SH", "p3": "核心"}

    # Verify DualLayerStorageClient delegates OLTP queries to oltp store and OLAP queries to olap store
    class _SpyStore:
        def __init__(self, tag: str) -> None:
            self.tag = tag
            self.calls: list[str] = []

        def fetch_scalar(self, sql: str, params=None):
            self.calls.append(sql)
            return self.tag

        def close(self) -> None:
            pass

    olap_spy = _SpyStore("olap")
    oltp_spy = _SpyStore("oltp")
    dual = DualLayerStorageClient(olap_spy, oltp_spy)  # type: ignore[arg-type]
    assert dual.fetch_scalar("SELECT COUNT(*) FROM users") == "oltp"
    assert dual.fetch_scalar("SELECT COUNT(*) FROM daily_quotes") == "olap"

    # 3. Verify Alembic initial PostgreSQL migration script loads cleanly
    mig_path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0001_initial_oltp_schema.py"
    spec = importlib.util.spec_from_file_location("m0001", mig_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0001_initial_oltp"
    assert callable(mod.upgrade) and callable(mod.downgrade)
