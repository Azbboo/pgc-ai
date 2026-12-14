"""End-to-end FastAPI contract tests covering all 5 seats, multi-user JWT isolation, and WebSocket."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def client(public_workspace, tmp_path):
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

    # Legacy v1/v2 snapshot endpoint has been retired
    assert client.get("/api/v1/overview/snapshot", params={"trade_date": days[5]["iso"]}).status_code == 404


def test_themes_stocks_echelon_and_auction_judge(demo_market_data, client: TestClient) -> None:
    t = client.get("/api/v1/themes/anomalies", params={"trade_date": "2026-11-27", "kind": "ALL"})
    assert t.status_code == 200
    td = t.json()
    assert len(td["intraday_series"]["camps"]) == 4
    assert len(td["themes_anatomy"]) == 6
    assert len(td["rotation_20d"]) == 6
    assert len(td["rotation_20d"][0]["days"]) == 20

    # Legacy v1/v2 /stocks/* routes have been retired in favor of /market/* & /screener/*
    assert client.get("/api/v1/stocks/pool", params={"trade_date": "2026-11-27", "lens": "PULLBACK"}).status_code == 404
    assert client.get("/api/v1/stocks/600410.SH/chart").status_code == 404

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
    with client.websocket_connect("/ws/v1/intraday-flash") as ws:
        msg1 = ws.receive_json()
        assert msg1["type"] == "session_status"
        assert msg1["synthetic_ticks"] is False
        ws.send_json({"type": "ping"})
        msg2 = ws.receive_json()
        assert msg2["type"] == "pong"

def test_partial_book_edits_protect_other_windows_and_other_members(client):
    from secrets import token_urlsafe

    path = "/api/v1/user/risk-book"
    assert client.patch(path,json={"kind":"picks","add":["600410.SH"]}).status_code == 401
    def member(name):
        res=client.post("/api/v1/auth/register",json={"username":name,"password":token_urlsafe(20)})
        assert res.status_code==200
        return {"Authorization": "Bearer "+res.json()["access_token"]}
    owner,other=member("book_alpha"),member("book_beta")
    def change(kind,code=200,**attrs):
        res=client.patch(path,headers=owner,json={"kind":kind,**attrs})
        assert res.status_code==code
        if code==200:
            assert "no-store" in res.headers.get("cache-control","")
        return res.json()

    initial=client.get(path,headers=owner).json()
    assert initial["sop_regime"]==initial["sop_theme"]=="" and initial["sop_picks"]==[]
    assert not initial["trade_logs"] and not any(s["symbol"] for s in initial["slots"])
    change("picks",422,add=["688256.SZ"])
    change("picks",422,add=["600410.SH"],slots=[])
    change("picks",422,add=["600410.SH"],remove=["600410"])
    first=change("notes",regime="第一版",theme="低空",previous_regime="",previous_theme="",add=["600519"])
    assert first["revision"] == initial["revision"] + 1 and first["updated_at"] >= initial["updated_at"]
    assert client.put(path,headers=owner,json=initial).status_code==409
    change("notes",409,regime="旧窗口",theme="",previous_regime="",previous_theme="")
    new = dict(index=2,expected_symbol="",expected_locked_at=None,
        value={"slot_idx":2,"symbol":"600410.SH","name":"华胜天成","trig":12,"stop":10,"target":14,"planned_pct":12})
    state=change("slot",**new)
    at=state["slots"][2]["locked_at"]
    assert state["revision"] == first["revision"] + 1
    assert at and state["sop_picks"]==["600519.SH","600410.SH"]
    change("slot",409,**new)
    change("slot",409,index=2,expected_symbol="",expected_locked_at=None,value=None)
    entry=dict(id="book-record",trade_date="2026-12-04",symbol="600410.SH",name="样本",
               mode="A_CORE_PULLBACK",entry_price=10,exit_price=11,pnl_pct=999)
    change("add_log",entry=entry)
    change("add_log",entry=entry)
    change("add_log",409,entry={**entry,"exit_price":8})
    merged=change("picks",remove=["600519.SH"],add=["688256","688256.SH"])
    assert merged["sop_picks"]==["600410.SH","688256.SH"]
    assert merged["sop_regime"]=="第一版" and merged["sop_theme"]=="低空"
    assert merged["slots"][2]["locked_at"]==at and len(merged["trade_logs"])==1
    assert merged["trade_logs"][0]["pnl_pct"]==10
    assert client.post("/api/v1/user/slots/2/convert-log",headers=owner,json={
        "expected_symbol":"600410.SH","expected_locked_at":"old","entry_price":10,"exit_price":11
    }).status_code==409
    empty=change("slot",index=2,expected_symbol="600410.SH",expected_locked_at=at,value=None)
    assert not empty["slots"][2]["symbol"] and len(empty["trade_logs"])==1
    assert not change("remove_log",id="book-record")["trade_logs"]
    assert client.get(path,headers=other).json()["sop_picks"]==[]


def test_session_changes_reach_a_connected_workstation(client, monkeypatch):
    from datetime import datetime

    from app.domains.market import sessions

    now = datetime(2026, 12, 4, 9, 10, tzinfo=sessions.CN)
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    with client.websocket_connect("/ws/v1/intraday-flash") as ws:
        assert ws.receive_json()["session"] == "PRE_MARKET"
        for hour, minute, phase, label in [
            (9, 15, "AUCTION", "集合竞价"),
            (9, 25, "AUCTION", "等待开盘"),
            (9, 30, "MORNING", "早盘"),
            (11, 30, "BREAK", "午休"),
            (13, 0, "AFTERNOON", "午盘"),
            (14, 30, "AFTERNOON", "尾盘"),
            (14, 57, "AFTERNOON", "收盘竞价"),
            (15, 0, "POST_MARKET", "盘后 · 等待"),
            (15, 5, "POST_MARKET", "盘后 · 收盘"),
        ]:
            now = now.replace(hour=hour, minute=minute)
            ws.send_json({"type": "ping"})
            update = ws.receive_json()
            assert update["type"] == "heartbeat" and update["session"] == phase
            assert update["label"].startswith(label)
            assert ws.receive_json()["type"] == "pong"
