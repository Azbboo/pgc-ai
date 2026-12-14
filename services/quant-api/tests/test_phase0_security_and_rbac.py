"""Phase 0 Security, RBAC, Multi-Tenant Isolation, Production Fail-Fast & Truthful WS Tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def sec_client(public_workspace, tmp_path):
    db = DuckDBClient(tmp_path / "phase0_sec.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)


def test_production_rejects_default_or_weak_jwt_secret() -> None:
    weak_prod = Settings(PGC_ENV="production")
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        weak_prod.validate_security_posture()

    short_staging = Settings(PGC_ENV="staging", JWT_SECRET_KEY=SecretStr("too-short"))
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        short_staging.validate_security_posture()

    strong_prod = Settings(
        PGC_ENV="production",
        JWT_SECRET_KEY=SecretStr("a" * 48),
    )
    strong_prod.validate_security_posture()


def test_guest_read_only_isolation_zero_demo_data_leak(sec_client) -> None:
    client, _db = sec_client

    # Anonymous visitors MUST receive empty user-scoped collections, never user-demo-trader data
    assert client.get("/api/v1/research-pool").json() == []
    assert client.get("/api/v1/intel/clips").json() == []
    assert client.get("/api/v1/intel/authors/scorecard").json() == []
    assert client.get("/api/v1/monitor/rules").json() == []
    wl = client.get("/api/v1/watchlist").json()
    assert wl["items"] == []

    # Anonymous mutations MUST fail with 401
    assert client.post("/api/v1/research-pool/add", json={"symbols": ["600410.SH"]}).status_code == 401
    assert client.post("/api/v1/research-pool/reanalyze").status_code == 401
    assert client.post("/api/v1/research-pool/audit").status_code == 401
    assert (
        client.post(
            "/api/v1/intel/clips/parse",
            json={"raw_text": "华胜天成 600410"},
        ).status_code
        == 401
    )
    assert client.delete("/api/v1/intel/clips/nonexistent").status_code == 401


def test_admin_rbac_guards_all_platform_mutations(demo_market_data, sec_client) -> None:
    client, db = sec_client

    # 1. Anonymous requests to admin endpoints MUST return 401
    assert client.post("/api/v1/strategy/evolution/run", json={}).status_code == 401
    assert client.post("/api/v1/strategy/evolution/proposals/p1/action", json={"action": "adopt"}).status_code == 401
    assert client.post("/api/v1/strategy/versions/v1/rollback").status_code == 401
    assert client.post("/api/v1/screener/refresh").status_code == 401
    assert client.post("/api/v1/intel/refresh", json={"mode": "all"}).status_code == 401
    assert client.post("/api/v1/system/reseed").status_code == 401
    assert client.post("/api/v1/system/sync").status_code == 401
    assert client.post("/api/v1/market/sync-directory").status_code == 401
    assert client.put("/api/v1/agents/config", json={"model": "test"}).status_code == 401

    # 2. Ordinary registered trader MUST receive 403 on all admin endpoints
    reg = client.post("/api/v1/auth/register", json={"username": "normal_trader", "password": "password123"})
    assert reg.status_code == 200
    trader_hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    uid = reg.json()["user"]["user_id"]

    assert client.post("/api/v1/strategy/evolution/run", headers=trader_hdr, json={}).status_code == 403
    assert (
        client.post("/api/v1/strategy/evolution/proposals/p1/action", headers=trader_hdr, json={"action": "adopt"}).status_code
        == 403
    )
    assert client.post("/api/v1/strategy/versions/v1/rollback", headers=trader_hdr).status_code == 403
    assert client.post("/api/v1/screener/refresh", headers=trader_hdr).status_code == 403
    assert client.post("/api/v1/intel/refresh", headers=trader_hdr, json={"mode": "all"}).status_code == 403
    assert client.post("/api/v1/system/reseed", headers=trader_hdr).status_code == 403
    assert client.post("/api/v1/system/sync", headers=trader_hdr).status_code == 403
    assert client.post("/api/v1/market/sync-directory", headers=trader_hdr).status_code == 403
    assert client.put("/api/v1/agents/config", headers=trader_hdr, json={"model": "test"}).status_code == 403

    # 3. After promoting to admin in DB, live role lookup unlocks admin routes immediately
    db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [uid])
    reseed_res = client.post("/api/v1/system/reseed", headers=trader_hdr)
    assert reseed_res.status_code == 200


def test_legacy_v1_v2_routes_removed_and_ws_no_synthetic_ticks(sec_client) -> None:
    client, _db = sec_client
    assert client.get("/api/v1/stocks/pool", params={"trade_date": "2026-11-27"}).status_code == 404
    assert client.get("/api/v1/stocks/search", params={"q": "600410"}).status_code == 404
    assert client.post("/api/v1/stocks/odds-calc", json={"trig": 10, "stop": 9, "target": 12}).status_code == 404
    assert client.get("/api/v1/overview/snapshot").status_code == 404

    with client.websocket_connect("/ws/v1/intraday-flash") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "session_status"
        assert hello["synthetic_ticks"] is False
        assert hello["mode"] == "snapshot"
