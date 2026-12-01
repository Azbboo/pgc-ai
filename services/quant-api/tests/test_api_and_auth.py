"""End-to-end FastAPI contract tests covering all 5 seats, multi-user JWT isolation, and WebSocket."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def client(tmp_path):
    db = DuckDBClient(tmp_path / "api_test.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as c:
        yield c
    reset_db_singleton(None)


def test_health_and_rolling20d_and_snapshot(client: TestClient) -> None:
    h = client.get("/api/v1/health")
    assert h.status_code == 200
    hd = h.json()
    assert hd["status"] == "ok"
    assert hd["window_mode"] == "rolling_20_trading_days"
    assert hd["trading_days_count"] == 20

    r20 = client.get("/api/v1/overview/rolling20d")
    assert r20.status_code == 200
    days = r20.json()
    assert len(days) == 20
    assert days[-1]["iso"] == "2026-11-27"
    assert days[-1]["zt"] == 417

    # Historical snapshot MUST calculate posterior return to latest trading date
    snap_hist = client.get("/api/v1/overview/snapshot", params={"trade_date": days[5]["iso"]})
    assert snap_hist.status_code == 200
    sd = snap_hist.json()
    assert sd["is_historical"] is True
    assert len(sd["focus_pool"]) >= 5
    assert sd["focus_pool"][0]["posteriorPct"] is not None


def test_themes_stocks_echelon_and_auction_judge(client: TestClient) -> None:
    t = client.get("/api/v1/themes/anomalies", params={"trade_date": "2026-11-27", "kind": "ALL"})
    assert t.status_code == 200
    td = t.json()
    assert len(td["intraday_series"]["camps"]) == 4
    assert len(td["themes_anatomy"]) == 6
    assert len(td["rotation_20d"]) == 6
    assert len(td["rotation_20d"][0]["days"]) == 20

    p = client.get("/api/v1/stocks/pool", params={"trade_date": "2026-11-27", "lens": "PULLBACK"})
    assert p.status_code == 200
    pd_json = p.json()
    assert pd_json["funnel_counts"]["curated_cores"] == 7
    assert all("PULLBACK" in s["lenses"] for s in pd_json["stocks"])
    assert len(pd_json["rejected_audit"]) >= 3

    ch = client.get("/api/v1/stocks/600410.SH/chart")
    assert ch.status_code == 200
    chd = ch.json()
    assert len(chd["daily_bars"]) == 20
    assert len(chd["intraday_bars"]) >= 20
    assert len(chd["vbp_bins"]) == 14

    ech = client.get("/api/v1/echelon/board-ladder", params={"trade_date": "2026-11-27"})
    assert ech.status_code == 200
    echd = ech.json()
    assert len(echd["ladder_tiers"]) >= 3
    assert len(echd["evo_dates"]) == 5
    assert len(echd["sankey"]["links"]) >= 10
    assert len(echd["treemap"]["children"]) == 6

    aj = client.post(
        "/api/v1/deduction/auction-judge",
        json={"high_leader_open": "nuke", "core_undertake": "mid", "est_turnover": "mid"},
    )
    assert aj.status_code == 200
    assert aj.json()["matched_scenario"] == "bear"
    assert aj.json()["max_position_pct"] == 15


def test_multi_user_auth_isolation_slot_guard_and_convert_log(client: TestClient) -> None:
    # Real-time username check endpoint
    chk_short = client.get("/api/v1/auth/check-username", params={"username": "ab"})
    assert chk_short.status_code == 200
    assert chk_short.json()["available"] is False and chk_short.json()["valid"] is False

    chk_demo = client.get("/api/v1/auth/check-username", params={"username": "trader"})
    assert chk_demo.status_code == 200
    assert chk_demo.json()["available"] is False and chk_demo.json()["valid"] is True

    chk_free = client.get("/api/v1/auth/check-username", params={"username": "alpha_trader"})
    assert chk_free.status_code == 200
    assert chk_free.json()["available"] is True and chk_free.json()["valid"] is True

    # Unauthenticated access to risk-book MUST return 401
    assert client.get("/api/v1/user/risk-book").status_code == 401

    # Register two distinct users
    u1 = client.post("/api/v1/auth/register", json={"username": "alpha_trader", "password": "password123", "display_name": "Alpha"})
    assert u1.status_code == 200
    tok1 = u1.json()["access_token"]
    h1 = {"Authorization": f"Bearer {tok1}"}

    u2 = client.post("/api/v1/auth/register", json={"username": "beta_trader", "password": "password456", "display_name": "Beta"})
    assert u2.status_code == 200
    tok2 = u2.json()["access_token"]
    h2 = {"Authorization": f"Bearer {tok2}"}

    # Physical block on WATCH_META (九阳股份 002242.SZ) MUST reject with 422
    blocked = client.put(
        "/api/v1/user/risk-book",
        headers=h1,
        json={
            "sop_regime": "test",
            "sop_theme": "test",
            "sop_picks": [],
            "slots": [
                {"slot_idx": 0, "symbol": "002242.SZ", "name": "九阳股份", "trig": 10.0, "stop": 9.5, "target": 12.0, "planned_pct": 10.0}
            ],
            "trade_logs": [],
        },
    )
    assert blocked.status_code == 422

    # User 1 locks a valid PICK core (600410.SH)
    ok_save = client.put(
        "/api/v1/user/risk-book",
        headers=h1,
        json={
            "sop_regime": "强分歧低吸",
            "sop_theme": "华为智算",
            "sop_picks": ["600410.SH"],
            "slots": [
                {"slot_idx": 0, "symbol": "600410.SH", "name": "华胜天成", "theme": "华为智算", "trig": 11.45, "stop": 10.68, "target": 13.80, "planned_pct": 20.0}
            ],
            "trade_logs": [],
        },
    )
    assert ok_save.status_code == 200
    u1_book = ok_save.json()
    assert u1_book["slots"][0]["symbol"] == "600410.SH"
    assert u1_book["slots"][0]["live_price"] is not None
    assert u1_book["slots"][0]["track_signal"] in ("WAITING", "IN_STRIKE", "TARGET_HIT", "STOP_BREACHED")

    # User 2 MUST NOT see User 1's slots (strict multi-user isolation)
    u2_book = client.get("/api/v1/user/risk-book", headers=h2).json()
    assert u2_book["slots"][0]["symbol"] == ""

    # User 1 converts slot #0 into behavioral discipline trade log
    conv = client.post(
        "/api/v1/user/slots/0/convert-log",
        headers=h1,
        json={"mode": "A_CORE_PULLBACK", "entry_price": 11.45, "exit_price": 12.80, "note": "击球带低吸止盈", "clear_slot": True},
    )
    assert conv.status_code == 200
    cd = conv.json()
    assert cd["slots"][0]["symbol"] == ""
    assert len(cd["trade_logs"]) == 1
    assert cd["analytics"]["type_a"]["win_rate"] == 100.0


def test_websocket_intraday_flash_stream(client: TestClient) -> None:
    with client.websocket_connect("/ws/v1/intraday-flash?simulate=true") as ws:
        msg1 = ws.receive_json()
        assert msg1["type"] == "session_status"
        ws.send_json({"type": "ping"})
        msg2 = ws.receive_json()
        assert msg2["type"] == "pong"
