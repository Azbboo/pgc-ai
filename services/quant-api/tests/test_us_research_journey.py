"""Q152-7, offline service integration. Test-only data, never live prices or real accounts."""

from __future__ import annotations

import math
import secrets
import socket
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app
from app.storage.duckdb_client import reset_db_singleton
from app.storage.us_duckdb_client import reset_us_duckdb_singleton
from tests._us_test_helpers import seed_test_us_symbol

ROOT = "/api/v1/us"
TEST_ORIGIN = "http://q152-offline.test:18152"


@pytest.fixture()
def offline_research_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """ASGI transport has its own virtual origin. No socket or service is shared with the workspace."""
    def forbid_connect(*_args: object, **_kwargs: object) -> None:
        pytest.fail("A test-only US scenario must not connect to any real service")

    monkeypatch.setattr(socket.socket, "connect", forbid_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", forbid_connect)
    for key in ("ADMIN_BOOTSTRAP_USERNAME", "ADMIN_BOOTSTRAP_PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    us_path, parquet = tmp_path / "q152-us-test.duckdb", tmp_path / "q152-test-parquet"
    monkeypatch.setenv("DUCKDB_PATH", str(tmp_path / "q152-account-test.duckdb"))
    monkeypatch.setenv("US_DUCKDB_PATH", str(us_path))
    monkeypatch.setenv("US_PARQUET_DIR", str(parquet))
    monkeypatch.setenv("PGC_DEFAULT_REGISTRATION_MODE", "open")
    monkeypatch.setenv("PGC_ALLOW_GUEST_WORKSPACE", "false")
    monkeypatch.setenv("ENABLE_EMBEDDED_SCHEDULERS", "false")
    monkeypatch.setenv("AUTO_SEED_FALLBACK", "false")
    get_settings.cache_clear()
    cfg = get_settings()
    assert not cfg.has_meoz_api_key() and not cfg.has_massive_api_key()
    reset_db_singleton(None)
    reset_us_duckdb_singleton(None)
    try:
        seed_test_us_symbol(us_path, parquet, "NVDA")
        with TestClient(create_app(), base_url=TEST_ORIGIN) as client:
            yield client
    finally:
        reset_us_duckdb_singleton(None)
        reset_db_singleton(None)
        get_settings.cache_clear()


def _register_test_account(client: TestClient, name: str) -> dict[str, str]:
    client.cookies.clear()
    response = client.post(
        "/api/v1/auth/register",
        json={"username": name, "display_name": "离线测试账户", "password": secrets.token_urlsafe(18) + "A1a"},
    )
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_underlying_chain_simulation_ledger_and_review(offline_research_client: TestClient) -> None:
    client = offline_research_client
    owner = _register_test_account(client, "q152_test_owner")
    pool = client.get(f"{ROOT}/universe", headers=owner).json()
    symbol = next(row["symbol"] for row in pool if row["symbol"] == "NVDA" and row["enabled"])
    quote = client.get(f"{ROOT}/quotes/{symbol}?period=day", headers=owner).json()
    assert quote["symbol"] == symbol and quote["price"] > 0 and quote["bars"]
    assert quote["is_delayed"] and quote["delay_minutes"] > 0

    options = f"{ROOT}/options/{symbol}"
    dates = client.get(f"{options}/expirations", headers=owner).json()["expirations"]
    expiry = next(row for row in dates if row["dte"] > 0)
    chain = client.get(f"{options}/chain", params={"expiration": expiry["expiration"]}, headers=owner).json()
    assert chain["underlying"] == symbol and chain["expiration"] == expiry["expiration"]
    assert chain["calls"] and chain["puts"] and chain["is_delayed"]
    contract = min(chain["calls"], key=lambda row: abs(row["strike"] - chain["spot_price"]))
    assert contract["expiration"] == expiry["expiration"] and contract["underlying"] == symbol
    assert contract["mid"] > 0 and contract["iv"] > 0

    leg = {
        "underlying": symbol, "occ_symbol": contract["occ_symbol"], "option_type": contract["option_type"],
        "strike": contract["strike"], "expiration": contract["expiration"], "side": "BUY",
        "contracts": 2, "entry_price": round(contract["mid"], 2), "iv": contract["iv"],
    }
    lab = client.post(
        f"{ROOT}/lab/simulate", headers=owner,
        json={"underlying": symbol, "spot_price": chain["spot_price"], "legs": [leg]},
    )
    assert lab.status_code == 200
    sim = lab.json()
    assert sim["underlying"] == symbol and sim["spot_price"] == chain["spot_price"]
    assert sim["net_entry_cost"] == pytest.approx(leg["entry_price"] * 200)
    assert len(sim["spot_grid"]) == len(sim["expiration_pnl"]) == len(sim["tn_pnl"]) > 1
    assert all(math.isfinite(v) for v in sim["expiration_pnl"] + sim["tn_pnl"])
    positions = f"{ROOT}/positions"
    assert not client.get(positions, headers=owner).json()["positions"]

    created = client.post(
        positions, headers=owner,
        json={"underlying": symbol, "strategy_group_id": "q152-test-group", "legs": [leg]},
    )
    assert created.status_code == 200
    opened, = client.get(positions, headers=owner).json()["positions"]
    assert opened["status"] == "OPEN" and opened["strategy_group_id"] == "q152-test-group"
    assert opened["occ_symbol"] == leg["occ_symbol"] and opened["entry_price"] == leg["entry_price"]
    assert opened["contracts"] == leg["contracts"]
    pid = opened["position_id"]
    assert pid == created.json()["positions"][0]["position_id"]
    # Explicit simulated exit for a known +$50 result, never a real transaction.
    close = client.post(f"{positions}/{pid}/close", headers=owner, json={"exit_price": leg["entry_price"] + 0.25})
    assert close.status_code == 200
    note = "离线测试样例，仅核对合约和结算口径"
    assert client.patch(f"{positions}/{pid}", headers=owner, json={"review_note": note}).status_code == 200
    settled, = client.get(positions, headers=owner).json()["positions"]
    assert settled["status"] == "CLOSED" and settled["closed_at"] and settled["realized_pnl"] == 50
    assert settled["position_id"] == pid and settled["review_note"] == note
    assert client.post(f"{positions}/{pid}/close", headers=owner, json={"exit_price": 0}).status_code == 409

    other = _register_test_account(client, "q152_test_other")
    assert not client.get(positions, headers=other).json()["positions"]
    assert client.patch(f"{positions}/{pid}", headers=other, json={"review_note": "测试"}).status_code == 404
    assert client.get(positions, headers=owner).json()["positions"][0]["review_note"] == note


def test_expired_snapshots_do_not_become_zero_dte(offline_research_client: TestClient, monkeypatch):
    client = offline_research_client
    owner = _register_test_account(client, "q152_test_archive")
    future = (date.today() + timedelta(days=365)).isoformat()
    monkeypatch.setattr(
        "app.domains.us_options.market_service.get_ny_session_dict",
        lambda: {"et_time_str": f"{future} 12:00:00"},
    )
    # Every expiry in this dedicated fixture is now in the past.
    dates = client.get(f"{ROOT}/options/NVDA/expirations", headers=owner)
    assert dates.status_code == 200 and not dates.json()["expirations"]
    chain = client.get(f"{ROOT}/options/NVDA/chain", headers=owner)
    assert chain.status_code == 200 and chain.json()["source_mode"] == "unavailable"
    assert not chain.json()["contracts"]

def test_retries_preserve_two_legs_and_original_thesis(offline_research_client: TestClient):
    """Interrupted responses can be retried only with the original member and content."""
    from concurrent.futures import ThreadPoolExecutor

    client = offline_research_client
    url = f"{ROOT}/positions"
    owner = _register_test_account(client, "q152_retry_owner")
    other = _register_test_account(client, "q152_retry_other")
    body = {
        "underlying": "NVDA", "request_id": "af" * 16,
        "legs": [
            {"occ_symbol": "O:NVDA300118C00150000", "entry_price": 3.50, "review_note": "开仓时的依据"},
            {"occ_symbol": "O:NVDA300118C00155000", "entry_price": 1.00, "side": "SELL"},
        ],
    }

    def submit(_):
        reply = client.post(url, headers=owner, json=body)
        assert reply.status_code == 200
        return [leg["position_id"] for leg in reply.json()["positions"]]

    invalid = {**body, "legs": [body["legs"][0], {**body["legs"][1], "entry_price": 0}]}
    assert client.post(url, headers=owner, json=invalid).status_code == 422
    assert not client.get(url, headers=owner).json()["positions"]
    with ThreadPoolExecutor(max_workers=4) as workers:
        orders = list(workers.map(submit, range(4)))
    assert all(pair == orders[0] for pair in orders) and len(set(orders[0])) == 2
    assert len(client.get(url, headers=owner).json()["positions"]) == 2
    assert client.post(url, headers=owner, json={**body, "legs": body["legs"][:1]}).status_code == 409

    first = f"{url}/{orders[0][0]}"
    closed = client.post(first + "/close", headers=owner, json={"exit_price": 0, "review_note": "平仓记录"})
    assert closed.status_code == 200
    assert closed.json()["entry_note"] == "开仓时的依据" and closed.json()["review_note"] == "平仓记录"
    revised = client.patch(first, headers=owner, json={"review_note": "两日后复核"})
    assert revised.json()["entry_note"] == "开仓时的依据" and revised.json()["review_note"] == "两日后复核"
    assert submit(5) == orders[0]
    assert client.delete(first, headers=owner).status_code == 200
    assert client.post(url, headers=owner, json=body).status_code == 409
    assert len(client.get(url, headers=owner).json()["positions"]) == 1
    new = client.post(url, headers=other, json=body)
    assert new.status_code == 200 and all(p["position_id"] not in orders[0] for p in new.json()["positions"])
