from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.routes.workspace import router
from app.storage.duckdb_client import DuckDBClient, get_db

URL = "/user/workspace/layouts"
LAYOUT = {
    "density": "compact",
    "fontLevel": "small",
    "professional": True,
    "usKlinePeriod": "week",
    "usCycleFilter": "WEEKLY",
    "usRightTab": "flow",
    "usShowGexOverlay": False,
}
FIRST = {
    "market": "US",
    "profile_id": "5" * 32,
    "device": "desktop",
    "label": "期权周线",
    "layout": LAYOUT,
    "revision": 0,
    "action": "save",
}


@pytest.fixture
def member():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    user = SimpleNamespace(user_id="one", role="user")
    api = FastAPI()
    api.include_router(router)
    api.dependency_overrides[get_db] = lambda: db
    api.dependency_overrides[get_current_user] = lambda: user
    with TestClient(api) as c:
        yield c, user, db
    db.close()


def test_same_device_account_isolation_restore_and_conflict(member):
    c, user, _ = member
    assert c.post(URL, json=FIRST).status_code == 200
    assert c.post(URL, json=FIRST).status_code == 409
    assert c.get(URL + "?market=CN_A").json() == []
    newest = c.get(URL + "?market=US")
    assert "no-store" in newest.headers["cache-control"] and newest.json()[0]["layout"] == LAYOUT
    user.user_id = "two"
    assert not c.get(URL + "?market=US").json()
    assert c.post(URL, json={**FIRST, "action": "archive", "revision": 1}).status_code == 409
    user.user_id = "one"
    second = {**FIRST, "layout": {**LAYOUT, "professional": False}, "revision": 1, "device": "tablet"}
    assert c.post(URL, json=second).json()["revision"] == 2
    assert c.post(URL, json={**second, "action": "archive", "revision": 2}).json()["revision"] == 3
    assert c.post(URL, json={**FIRST, "revision": 3}).status_code == 409
    assert c.post(URL, json={**FIRST, "action": "restore", "revision": 3}).json()["revision"] == 4
    history = c.get(URL + "?market=US&profile_id=" + FIRST["profile_id"]).json()
    assert len(history) == 4 and history[0]["layout"] == history[-1]["layout"]
    assert history[1]["action"] == "archive"
    assert c.post(URL, json={**FIRST, "market": "CN_A"}).status_code == 422
    assert c.post(URL, json={**FIRST, "layout": {**LAYOUT, "activeSymbol": "AAPL"}}).status_code == 422
    user.user_id = "user-demo-trader"
    assert c.post(URL, json=FIRST).status_code == 403
    assert c.get(URL + "?market=US").status_code == 403


def test_export_all_categories_only_for_me_never_includes_account_material(member):
    c, user, db = member
    db.execute("INSERT INTO user_watchlists(user_id,symbol) VALUES ('one','600410.SH'),('two','600519.SH')")
    db.execute(
        """INSERT INTO user_trade_journal(user_id,account,seq,payload)
           VALUES ('one','paper',1,'{"symbol":"600410.SH","reference_hash":"internal"}')"""
    )
    db.execute(
        """INSERT INTO user_research_notes(note_id,user_id,title,symbol,horizon,thesis,
           counter_evidence,evidence,created_at,direct_handles)
           VALUES ('personal','one','仅我可见','600410.SH','general','核对','证据','[]',CURRENT_TIMESTAMP,['private-identifier']),
                  ('foreign','two','其他人的记录','600519.SH','general','他人','信息','[]',CURRENT_TIMESTAMP,['private-identifier'])"""
    )
    inventory = c.get("/user/workspace/inventory").json()
    body = {"areas": [item["key"] for item in inventory], "confirmed": True}
    url = "/user/workspace/export"
    assert c.post(url, json={**body, "confirmed": False}).status_code == 400
    assert c.post(url, json={**body, "user_id": "two"}).status_code == 422
    assert c.post(url, json={"areas": ["users"], "confirmed": True}).status_code == 422
    export = c.post(url, json=body)
    assert export.status_code == 200 and "no-store" in export.headers["cache-control"]
    assert export.json()["count"] == 3
    assert "600410.SH" in export.text and "仅我可见" in export.text
    for forbidden in ("600519.SH", "private-identifier", "reference_hash", "internal", "其他人的记录"):
        assert forbidden not in export.text
    user.user_id = "user-demo-trader"
    assert c.post(url, json=body).status_code == 403
    assert c.get("/user/workspace/inventory").status_code == 403
