"""No implicit memory, private immutable materials, deliberate verification before adoption."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.account.theses import Preferences, set_preferences
from app.domains.research import memory
from app.routes.research_library import router
from app.storage.duckdb_client import DuckDBClient, get_db

BASE = "/user/research"
KEY = "a" * 32
SYMBOL = "600001.SH"
MATERIAL = {"key": KEY, "title": "量价跟踪", "body": "成交额大于2亿", "confirmed": True, "kind": "text"}
REF = {"key": KEY, "revision": 1}


@pytest.fixture
def space():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    for day in (2, 3, 4):
        db.execute(
            "INSERT INTO screener_daily_snapshot VALUES (?,?,?,?,?,?,?,?,?,100,8,1)",
            [f"2026-11-0{day}", SYMBOL, "甲", 10, 10, 10, 10, 10, 0],
        )
    user = SimpleNamespace(user_id="first")
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app) as client:
        yield client, user, db
    db.close()


def test_find_snapshot_archive_and_restore(space):
    c, u, db = space
    path = BASE + "/materials"
    saved = c.post(path, json=MATERIAL)
    assert "no-store" in saved.headers["cache-control"]
    assert saved.json()["body"] == MATERIAL["body"]
    assert c.post(path, json=MATERIAL).status_code == 409
    assert c.post(BASE + "/search", json={"term": "成交额"}).json()[0]["key"] == KEY
    assert c.post(BASE + "/search", json={"term": "%"}).json() == []
    u.user_id = "second"
    assert c.get(path + "/" + KEY).status_code == 404
    assert c.post(BASE + "/search", json={}).json() == []
    assert c.post(path, json={**REF, "archive": True}).status_code == 404
    db.execute(
        "INSERT INTO intel_clips(clip_id,user_id,title,raw_text,trade_date) VALUES('a','first','题','原文','2025-01-02')"
    )
    assert c.post(path, json={**MATERIAL, "kind": "clip", "source_id": "a"}).status_code == 404
    u.user_id = "first"
    assert c.post(path, json={**REF, "archive": True}).json()["archived"]
    assert c.post(BASE + "/search", json={}).json() == []
    assert not c.post(path, json={**REF, "revision": 2, "archive": False}).json()["archived"]
    chart = {**MATERIAL, "kind": "chart", "source_id": "2026-11-03", "symbol": SYMBOL, "revision": 3}
    assert len(c.post(path, json=chart).json()["chart"]["dates"]) == 2
    assert c.get(path + "/" + KEY + "?revision=1").json() == saved.json()
    assert len(c.get(path + "/" + KEY + "/versions").json()) == 4
    u.user_id = "user-demo-trader"
    assert c.post(BASE + "/search", json={}).status_code == 403


def test_principles_require_explicit_confirm_both_switches_and_stop_immediately(space):
    c, u, db = space
    path = BASE + "/memory"
    principle = {"key": KEY, "category": "principle", "content": "先核对再判断", "symbol": SYMBOL}

    def changes(action, rev):
        return {**REF, "revision": rev, "action": action, "confirmed": True}

    def available():
        return memory.relevant(db, "first", [SYMBOL], principles=True)

    assert not c.post(path, json=principle).json()[0]["enabled"]
    assert not available()
    u.user_id = "second"
    assert c.post(path, json=changes("confirm", 1)).status_code == 404
    u.user_id = "first"
    assert c.post(path, json=changes("confirm", 1)).json()[0]["confirmed_at"]
    assert not available()
    set_preferences(db, "first", Preferences(discipline=True))
    assert available()[0]["content"] == principle["content"]
    assert not memory.relevant(db, "first", ["000001.SZ"], principles=True)
    assert not memory.relevant(db, "first", [SYMBOL])
    assert not c.post(path, json={**principle, "revision": 2, "content": "更正"}).json()[0]["confirmed_at"]
    assert not available()
    c.post(path, json=changes("confirm", 3))
    assert available()
    c.post(path, json=changes("disable", 4))
    assert not available()
    assert c.post(path, json=changes("delete", 5)).json() == []
    assert not db.fetch_scalar("SELECT count(*) FROM user_research_memories")
    assert c.post(path, json={**principle, "content": "新原文"}).status_code == 409
    assert c.get(path).json() == []
    assert c.post(path, json=changes("confirm", 1)).status_code == 404
    u.user_id = "second"
    assert c.post(path, json=principle).is_success
    u.user_id = "first"
    fresh = {**principle, "key": "c" * 32, "category": "learning", "evidence_kind": "hypothesis"}
    assert c.post(path, json=fresh).is_success
    assert c.post(path, json={**changes("confirm", 1), "key": fresh["key"]}).status_code == 422


def test_method_sample_bound_to_confirmed_exact_owner_and_revision(space):
    c, u, _ = space
    assert c.post(BASE + "/materials", json=MATERIAL).is_success
    path = BASE + "/methods"
    proposal = {
        "source": REF,
        "study": {
            "groups": [{"clauses": [{"field": "amount", "op": "gt", "value": 2}]}],
            "start": "2026-11-02",
            "end": "2026-11-04",
        },
        "confirmed": True,
    }
    assert c.post(path + "/check", json={**proposal, "confirmed": False}).status_code == 422
    result = c.post(path + "/check", json=proposal).json()
    assert result["summary"]["samples"] == 2
    assert c.get(path).json() == []
    record = {
        **proposal,
        "key": "b" * 32,
        "title": "观察",
        "revision": 0,
        "accept": True,
        "digest": result["digest"],
    }
    assert c.post(path, json={**record, "digest": "0" * 64}).status_code == 409
    u.user_id = "second"
    assert c.post(path, json=record).status_code == 404
    u.user_id = "first"
    assert c.post(path, json=record).json()["active"]
    assert c.get(path + "/" + "b" * 32 + "?revision=1").json()["result"] == result
    assert not c.post(
        path, json={"key": "b" * 32, "revision": 1, "confirmed": True, "action": "disable"}
    ).json()["active"]
