"""M3 Tests: US Options Routes, RBAC, CN_A Isolation, OCC Persistence & Ledger MTM."""

from __future__ import annotations

import math
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.config as cfg_mod
from app.domains.us_options.baseline_fixtures import build_baseline_expirations
from app.domains.us_options.expirations import monthly_day
from app.main import create_app
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import reset_db_singleton
from app.storage.us_duckdb_client import reset_us_duckdb_singleton
from tests._us_test_helpers import seed_test_us_symbol


def _assert_finite_json(obj: Any, path: str = "root") -> None:
    if isinstance(obj, float):
        assert math.isfinite(obj), f"Non-finite float at {path}: {obj}"
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _assert_finite_json(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            _assert_finite_json(v, f"{path}[{idx}]")


@pytest.fixture()
def m3_client(public_workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("DUCKDB_PATH", str(tmp_path / "cn_test.duckdb"))
    monkeypatch.setenv("US_DUCKDB_PATH", str(tmp_path / "us_test.duckdb"))
    monkeypatch.setenv("US_PARQUET_DIR", str(tmp_path / "us_parquet"))
    monkeypatch.setenv("ADMIN_BOOTSTRAP_USERNAME", "admin_m3")
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", "AdminM3Pass!999")
    monkeypatch.setenv("ENABLE_EMBEDDED_SCHEDULERS", "false")
    cfg_mod.get_settings.cache_clear()
    reset_db_singleton(None)
    reset_us_duckdb_singleton(None)
    seed_test_us_symbol(tmp_path / "us_test.duckdb", tmp_path / "us_parquet", "NVDA")
    app = create_app()
    with TestClient(app) as client:
        yield client
    reset_us_duckdb_singleton(None)
    reset_db_singleton(None)
    cfg_mod.get_settings.cache_clear()


def _register_trader(client: TestClient, username: str) -> dict[str, Any]:
    res = client.post(
        "/api/v1/auth/register",
        json={"username": username, "password": "TraderPass!123", "display_name": username},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    return {
        "user": body["user"],
        "token": body["access_token"],
        "headers": {"Authorization": f"Bearer {body['access_token']}"},
    }


def _login_admin(client: TestClient) -> dict[str, Any]:
    res = client.post(
        "/api/v1/auth/login",
        json={"username": "admin_m3", "password": "AdminM3Pass!999"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    return {"user": body["user"], "headers": {"Authorization": f"Bearer {body['access_token']}"}}


def test_normalize_symbol_market_aware() -> None:
    assert normalize_symbol("600519") == "600519.SH"
    assert normalize_symbol("300750") == "300750.SZ"
    assert normalize_symbol("nvda", market="US") == "NVDA"
    assert normalize_symbol("O:NVDA261218C00150000") == "O:NVDA261218C00150000"
    assert normalize_symbol("O:GOOGL261218C00185500", market="US") == "O:GOOGL261218C00185500"


def test_zero_raw_sql_and_zero_secret_leaks_in_m3_routes() -> None:
    route_path = Path(__file__).resolve().parents[1] / "app" / "routes" / "us_options.py"
    src = route_path.read_text(encoding="utf-8")
    forbidden = re.findall(r"\.(fetchall_dicts|fetchone_dict|fetch_scalar|execute|executemany)\s*\(", src)
    assert forbidden == []
    assert "MASSIVE_API_KEY" not in src


def test_us_universe_rbac_and_market_endpoints(public_workspace, m3_client: TestClient) -> None:
    with TestClient(m3_client.app) as guest_client:
        assert guest_client.post("/api/v1/us/universe", json={"symbol": "ORCL", "name_cn": "甲骨文"}).status_code == 401

    trader = _register_trader(m3_client, "m3_trader_rbac")
    admin = _login_admin(m3_client)

    assert (
        m3_client.post(
            "/api/v1/us/universe",
            json={"symbol": "ORCL", "name_cn": "甲骨文"},
            headers=trader["headers"],
        ).status_code
        == 403
    )

    add = m3_client.post(
        "/api/v1/us/universe",
        json={"symbol": "orcl", "name_cn": "甲骨文", "sector": "企业软件", "asset_class": "EQUITY"},
        headers=admin["headers"],
    )
    assert add.status_code == 200
    assert add.json()["symbol"] == "ORCL"

    assert m3_client.get("/api/v1/us/quotes/ORCL").status_code == 200
    assert m3_client.get("/api/v1/us/quotes/UNKNOWN_OUTSIDER_99").status_code == 404
    assert m3_client.get("/api/v1/us/options/NVDA/chain?expiration=bad-date").status_code == 422

    chain = m3_client.get("/api/v1/us/options/NVDA/chain").json()
    _assert_finite_json(chain)
    assert len(chain["calls"]) >= 3 and len(chain["puts"]) >= 3

    struct = m3_client.get("/api/v1/us/options/NVDA/structure").json()
    _assert_finite_json(struct)
    assert struct["call_wall"] is not None and struct["put_wall"] is not None and struct["max_pain"] is not None

    # Flow filters
    flow_all = m3_client.get("/api/v1/us/flow?underlying=NVDA").json()
    _assert_finite_json(flow_all)
    assert all(ev["underlying"] == "NVDA" for ev in flow_all["events"])
    assert m3_client.get("/api/v1/us/flow?min_premium=999999999").json()["events"] == []

    # Admin patch & delete universe cleanup
    assert m3_client.patch("/api/v1/us/universe/ORCL", json={"enabled": False}, headers=admin["headers"]).json()["enabled"] is False
    assert m3_client.delete("/api/v1/us/universe/ORCL", headers=admin["headers"]).json()["deleted"] is True


def test_cn_a_isolation_and_occ_rule_persistence(m3_client: TestClient) -> None:
    trader = _register_trader(m3_client, "m3_trader_iso")
    occ = "O:GOOGL261218C00185500"
    assert len(occ) == 22

    r = m3_client.post(
        "/api/v1/us/monitor/rules",
        json={
            "symbol": occ,
            "underlying_symbol": "GOOGL",
            "asset_class": "OPTION",
            "rule_type": "OPTION_PRICE_ABOVE",
            "threshold": 8.5,
            "note": "22位OCC合约隔离测试",
        },
        headers=trader["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["symbol"] == occ

    cn_rules = m3_client.get("/api/v1/monitor/rules", headers=trader["headers"]).json()
    assert all(item["symbol"] != occ for item in cn_rules)

    us_rules = m3_client.get("/api/v1/us/monitor/rules", headers=trader["headers"]).json()
    assert any(item["symbol"] == occ for item in us_rules)

    assert (
        m3_client.post(
            "/api/v1/us/monitor/rules",
            json={"symbol": occ, "rule_type": "OPTION_PRICE_ABOVE", "threshold": 0.0},
            headers=trader["headers"],
        ).status_code
        == 422
    )


def test_us_lab_and_positions_ledger_mtm_bsm_fallback_double_close(public_workspace, m3_client: TestClient) -> None:
    # Use the seeded monthly contract and a later off-chain month even after calendar rollover.
    listed = date.fromisoformat(build_baseline_expirations("NVDA")[-1].expiration)
    near = listed.strftime("%y%m%d")
    far = monthly_day(listed.year + 1, listed.month).strftime("%y%m%d")
    # Guest isolation (fresh unauthenticated client)
    with TestClient(m3_client.app) as guest_client:
        assert guest_client.get("/api/v1/us/positions").json()["positions"] == []
        assert (
            guest_client.post(
                "/api/v1/us/positions",
                json={"underlying": "NVDA", "occ_symbol": f"O:NVDA{near}C00150000", "entry_price": 4.0},
            ).status_code
            == 401
        )

    trader_a = _register_trader(m3_client, "m3_ledger_a")
    trader_b = _register_trader(m3_client, "m3_ledger_b")

    assert m3_client.post("/api/v1/us/lab/simulate", json={"underlying": "NVDA", "legs": []}).status_code == 422

    sim = m3_client.post(
        "/api/v1/us/lab/simulate",
        json={
            "underlying": "NVDA",
            "spot_price": 145.0,
            "legs": [
                {"occ_symbol": f"O:NVDA{near}C00145000", "side": "BUY", "quantity": 1, "entry_price": 5.4},
                {"occ_symbol": f"O:NVDA{near}C00155000", "side": "SELL", "quantity": 1, "entry_price": 1.9},
            ],
        },
    )
    assert sim.status_code == 200
    _assert_finite_json(sim.json())

    # Multi-leg create including an off-chain far-dated OCC to exercise BSM fallback
    created = m3_client.post(
        "/api/v1/us/positions",
        json={
            "underlying": "NVDA",
            "strategy_id": "strat-m3-test",
            "legs": [
                {"occ_symbol": f"O:NVDA{near}C00145000", "side": "BUY", "quantity": 1, "entry_price": 5.0},
                {"occ_symbol": f"O:NVDA{far}C00200000", "side": "BUY", "quantity": 1, "entry_price": 3.25},
            ],
        },
        headers=trader_a["headers"],
    )
    assert created.status_code == 200, created.text
    pos_list = m3_client.get("/api/v1/us/positions", headers=trader_a["headers"]).json()
    _assert_finite_json(pos_list)
    assert len(pos_list["positions"]) == 2
    assert pos_list["portfolio_greeks"]["net_delta"] > 0.0

    pid = pos_list["positions"][0]["position_id"]
    # Cross-user close blocked
    assert (
        m3_client.post(
            f"/api/v1/us/positions/{pid}/close",
            json={"exit_price": 6.0},
            headers=trader_b["headers"],
        ).status_code
        == 404
    )
    # First close succeeds, second close returns 409
    c1 = m3_client.post(
        f"/api/v1/us/positions/{pid}/close",
        json={"exit_price": 6.5, "review_note": "M3 止盈复盘"},
        headers=trader_a["headers"],
    )
    assert c1.status_code == 200
    assert c1.json()["status"] == "CLOSED"
    c2 = m3_client.post(
        f"/api/v1/us/positions/{pid}/close",
        json={"exit_price": 7.0},
        headers=trader_a["headers"],
    )
    assert c2.status_code == 409


def test_us_positions_malformed_expiration_returns_422(m3_client: TestClient) -> None:
    trader = _register_trader(m3_client, "m3_pos_bad_exp")
    for bad_exp in ("invalid-dt", "2026-02-30", "2026-12-18-garbage"):
        single = m3_client.post(
            "/api/v1/us/positions",
            json={
                "underlying": "NVDA",
                "occ_symbol": "O:NVDA261218C00150000",
                "expiration": bad_exp,
                "entry_price": 4.0,
            },
            headers=trader["headers"],
        )
        assert single.status_code == 422, (bad_exp, single.text)

        multi = m3_client.post(
            "/api/v1/us/positions",
            json={
                "underlying": "NVDA",
                "legs": [
                    {
                        "occ_symbol": "O:NVDA261218C00150000",
                        "expiration": bad_exp,
                        "side": "BUY",
                        "quantity": 1,
                        "entry_price": 4.0,
                    }
                ],
            },
            headers=trader["headers"],
        )
        assert multi.status_code == 422, (bad_exp, multi.text)
