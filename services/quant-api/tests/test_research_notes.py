"""Privacy, explicit release, revocation and subscription boundaries for personal notes."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.routes.research_notes import router
from app.storage.duckdb_client import DuckDBClient, get_db

BASE = "/user/research-notes"
NOTE = {
    "symbol": "600410.SH",
    "title": "私人原始标题",
    "thesis": "研究假设原文",
    "evidence": "私人证据",
    "counter": "私人反证",
    "deadline": "2026-01-01",
}
SHARE = {"title": "仅圈内可见", "summary": "检查产业链周报中的公开指标"}


@pytest.fixture
def circle():
    db = DuckDBClient(":memory:", Path(__file__).resolve().parents[3] / "sql/schema.sql")
    for uid in ("member", "other"):
        db.execute(
            "INSERT INTO users (user_id,username,display_name,password_hash) VALUES (?,?,?,?)",
            [uid, uid, uid, "unused"],
        )
    user = SimpleNamespace(user_id="member")
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app) as client:
        yield client, user, db
    db.close()


def test_explicit_shared_copy_only_and_revoke(circle):
    client, user, db = circle
    saved = client.post(BASE, json=NOTE)
    assert saved.status_code == 200
    assert "no-store" in saved.headers["cache-control"]
    created = saved.json()["notes"][0]
    assert created["counter"] == NOTE["counter"]
    assert created["tracking"] is None
    assert saved.json()["shared"] == []
    url = f"{BASE}/{created['id']}/share"
    user.user_id = "other"
    assert client.get(BASE).json() == {"notes": [], "shared": []}
    assert client.post(url, json={"draft": SHARE}).status_code == 404
    user.user_id = "member"
    owner = client.post(url, json={"draft": SHARE}).json()
    assert owner["shared"][0]["mine"] is True
    assert owner["notes"][0]["shared"] == SHARE
    user.user_id = "other"
    result = client.get(BASE)
    assert result.json()["notes"] == []
    item = result.json()["shared"][0]
    assert item["mine"] is False
    assert item["id"] != created["id"]
    assert item["summary"] == SHARE["summary"]
    assert set(item) == {"title", "summary", "id", "mine", "shared_at"}
    for field in NOTE.values():
        assert field not in result.text
    assert client.post(url, json={"draft": None}).status_code == 404
    db.execute("UPDATE users SET status='disabled' WHERE user_id='member'")
    assert client.get(BASE).json()["shared"] == []
    db.execute("UPDATE users SET status='active' WHERE user_id='member'")
    user.user_id = "member"
    revoked = client.post(url, json={"draft": None}).json()
    assert revoked["notes"][0]["shared"] is None
    assert revoked["notes"][0]["thesis"] == NOTE["thesis"]
    user.user_id = "other"
    assert client.get(BASE).json()["shared"] == []


def test_private_auth_and_owner_only_tracking(circle):
    client, user, _ = circle
    assert client.post(BASE, json={**NOTE, "user_id": "other"}).status_code == 422
    note = client.post(BASE, json=NOTE).json()["notes"][0]
    url = f"{BASE}/{note['id']}/track"
    assert client.post(url, json={"active": True}).json()["notes"][0]["tracking"] == {
        "active": True,
        "status": "waiting",
        "as_of": None,
        "evidence": "",
    }
    user.user_id = "other"
    assert client.post(url, json={"active": False}).status_code == 404
    user.user_id = "member"
    assert client.post(url, json={"active": False}).json()["notes"][0]["tracking"]["status"] == "stopped"
    user.user_id = "user-demo-trader"
    assert client.get(BASE).status_code == 403
    assert client.post(BASE, json=NOTE).status_code == 403
    del client.app.dependency_overrides[get_current_user]
    assert client.get(BASE).status_code == 401
    assert client.post(BASE, json=NOTE).status_code == 401


def test_no_unreviewed_private_fields_or_sensitive_summary(circle):
    client, _, _ = circle
    note = client.post(BASE, json=NOTE).json()["notes"][0]
    url = f"{BASE}/{note['id']}/share"
    for private in (
        "持仓调整",
        "联系 user@example.org",
        "账号 0000",
        "电话 １３８ ００００ ００００",
        "买入 500 股",
        "查看 https://example.org",
    ):
        assert client.post(url, json={"draft": {**SHARE, "summary": private}}).status_code == 422
    assert client.post(url, json={"draft": {**SHARE, "thesis": NOTE["thesis"]}}).status_code == 422
    assert client.get(BASE).json()["shared"] == []


def test_horizons_private_history_and_legacy_observations(circle):
    client, user, db = circle
    assert client.post(BASE, json={**NOTE, "horizon": "invalid"}).status_code == 422
    assert client.post(BASE, json={**NOTE, "check_history": "[]"}).status_code == 422
    trend = client.post(BASE, json={**NOTE, "horizon": "trend"}).json()["notes"][0]
    short = client.post(BASE, json={**NOTE, "horizon": "short", "thesis": "短线检验"}).json()["notes"][0]
    assert trend["id"] != short["id"]
    assert trend["horizon"] == "trend" and short["horizon"] == "short"
    base = f"{BASE}/{trend['id']}"
    db.execute(
        """UPDATE user_research_notes
        SET tracking = FALSE,track_date='2026-01-07',track_evidence='私人核验样本',track_status='stopped'
        WHERE note_id = ?""",
        [trend["id"]],
    )
    book = client.post(base + "/share", json={"draft": SHARE}).json()
    saved = next(n for n in book["notes"] if n["id"] == trend["id"])
    assert saved["history_count"] == 1 and saved["last_attempt"] is None
    result = client.get(base + "/checks")
    assert "no-store" in result.headers["cache-control"]
    assert result.json()["total"] == 1
    observation = result.json()["checks"][0]
    assert observation["checked_at"] is None and observation["close"] is None
    assert observation["status"] == "archived" and observation["evidence"] == "私人核验样本"
    assert client.get(base + "/checks?limit=0").status_code == 422
    assert client.get(base + "/checks?offset=-1").status_code == 422
    assert client.get(base + "/checks?offset=1").json()["checks"] == []
    assert client.get(f"{BASE}/{short['id']}/checks").json() == {"total": 0, "checks": []}
    user.user_id = "other"
    assert client.get(base + "/checks").status_code == 404
    circle_response = client.get(BASE)
    assert len(circle_response.json()["shared"]) == 1
    assert "私人核验样本" not in circle_response.text and "horizon" not in circle_response.text
    user.user_id = "user-demo-trader"
    assert client.get(base + "/checks").status_code == 403


def test_unreadable_history_never_exposes_its_raw_content(circle):
    client, _, db = circle
    created = client.post(BASE, json=NOTE).json()["notes"][0]
    assert created["horizon"] == "general"
    db.execute("UPDATE user_research_notes SET check_history='非法历史内容'")
    result = client.get(f"{BASE}/{created['id']}/checks")
    assert result.status_code == 503 and "非法历史内容" not in result.text


def test_direct_summary_by_member_id_and_revocable_history(circle):
    client, user, db = circle
    for uid, role in (("admin", "admin"), ("reader", "trader")):
        db.execute(
            "INSERT INTO users(user_id,username,display_name,password_hash,role) VALUES (?,?,?,'unused',?)",
            [uid, uid, "重名", role],
        )
    note = client.post(BASE, json=NOTE).json()["notes"][0]
    url = f"{BASE}/{note['id']}/share"
    history = BASE + "/shares/history"
    result = client.post(url, json={"draft": SHARE, "scope": "members", "members": ["OtHeR", "reader"]})
    assert result.status_code == 200
    share_id = result.json()["shared"][0]["id"]
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_research_notes WHERE share_id IS NOT NULL") == 0
    assert result.json()["notes"][0]["share_members"] == ["other", "reader"]
    record = client.get(history)
    assert "no-store" in record.headers["cache-control"]
    assert record.json()["items"][0]["members"] == ["other", "reader"]
    assert NOTE["thesis"] not in record.text
    for uid in ("other", "reader"):
        user.user_id = uid
        visible = client.get(BASE).json()
        assert visible["shared"][0]["id"] == share_id
        assert set(visible["shared"][0]) == {"title", "summary", "id", "mine", "shared_at"}
        assert visible["notes"] == []
        assert client.get(history).json()["items"] == []
        assert client.post(url, json={"draft": None}).status_code == 404
    user.user_id = "admin"
    assert client.get(BASE).json()["shared"] == []
    assert client.get(history).json()["items"] == []
    db.execute("UPDATE users SET username='renamed' WHERE user_id='other'")
    db.execute("UPDATE users SET username='other' WHERE user_id='admin'")
    assert client.get(BASE).json()["shared"] == []
    user.user_id = "other"
    assert client.get(BASE).json()["shared"][0]["id"] == share_id
    db.execute("UPDATE users SET status='disabled' WHERE user_id='other'")
    assert client.get(BASE).json()["shared"] == []
    user.user_id = "member"
    assert client.post(url, json={"draft": SHARE}).status_code == 409
    assert client.post(url, json={"draft": None, "expected_share_id": share_id}).status_code == 200
    user.user_id = "reader"
    assert client.get(BASE).json()["shared"] == []
    user.user_id = "member"
    assert client.post(url, json={"draft": SHARE, "scope": "circle"}).status_code == 200
    assert client.post(url, json={"draft": None, "expected_share_id": share_id}).status_code == 409
    items = client.get(history).json()["items"]
    assert len(items) == 2 and items[0]["scope"] == "circle"
    assert items[1]["revoked_at"] and items[0]["id"] != share_id
    user.user_id = "admin"
    assert client.get(BASE).json()["shared"][0]["id"] == items[0]["id"]


def test_recipient_errors_are_atomic_and_never_expand_scope(circle):
    client, user, db = circle
    created = client.post(BASE, json=NOTE).json()["notes"][0]
    url = f"{BASE}/{created['id']}/share"
    for members in [
        [],
        ["other", "OTHER"],
        ["someone@example.org"],
        ["用户昵称"],
        ["other", "missing"],
        ["member"],
    ]:
        assert client.post(
            url, json={"draft": SHARE, "scope": "members", "members": members}
        ).status_code in (400, 422)
    assert client.post(url, json={"draft": SHARE, "members": ["other"]}).status_code == 422
    db.execute("UPDATE users SET status='disabled' WHERE user_id='other'")
    assert (
        client.post(url, json={"draft": SHARE, "scope": "members", "members": ["other"]}).status_code == 400
    )
    assert client.get(BASE).json()["shared"] == []
    assert client.get(BASE + "/shares/history").json()["items"] == []
    user.user_id = "user-demo-trader"
    assert client.get(BASE + "/shares/history").status_code == 403


def test_versioning_keeps_original_thesis_cycle_and_share(circle):
    client, user, db = circle
    draft = {**NOTE, "horizon": "trend", "opposing": "低于原假设"}
    note = client.post(BASE, json=draft).json()["notes"][0]
    assert note["revision"] == 1 and note["state"] == "new"
    url = f"{BASE}/{note['id']}"
    client.post(url + "/share", json={"draft": SHARE})
    client.post(url + "/track", json={"active": True})
    next_body = {
        "revision": 1,
        "state": "weaker",
        "reason": "披露了新证据",
        "draft": {**draft, "thesis": "新判断"},
    }
    for field, value in [("symbol", "000001.SZ"), ("horizon", "short")]:
        assert (
            client.post(url + "/versions", json={**next_body, "draft": {**draft, field: value}}).status_code
            == 422
        )
    revised = client.post(url + "/versions", json=next_body).json()["notes"][0]
    assert revised["revision"] == 2 and revised["state"] == "weaker"
    assert revised["tracking"]["active"] and revised["shared"] == SHARE
    assert client.post(url + "/versions", json=next_body).status_code == 409
    first, old = client.get(url + "/versions").json()
    assert first["reason"] == "披露了新证据" and old["draft"]["thesis"] == NOTE["thesis"]
    assert client.get(url + "/versions?before=2").json() == [old]
    reply = client.post(
        url + "/versions", json={**next_body, "revision": 2, "draft": old["draft"], "state": old["state"]}
    )
    assert reply.json()["notes"][0]["revision"] == 3
    user.user_id = "other"
    assert client.get(url + "/versions").status_code == 404
    assert client.post(url + "/versions", json=next_body).status_code == 404
    assert "新判断" not in client.get(BASE).text
    prefs = BASE + "/preferences"
    assert client.put(prefs, json={"revision": 0, "horizon": "trend"}).status_code == 200
    assert client.put(prefs, json={"revision": 0}).status_code == 409
    assert client.get(prefs).json()["horizon"] == "trend"
    user.user_id = "member"
    assert client.get(prefs).json()["horizon"] == "general"
    user.user_id = "user-demo-trader"
    assert client.get(prefs).status_code == 403


def test_existing_note_without_history_imports_true_creation_time(circle):
    client, _, db = circle
    first = client.post(BASE, json=NOTE).json()["notes"][0]
    url = f"{BASE}/{first['id']}/versions"
    db.execute("DELETE FROM user_thesis_versions")
    assert client.get(url).json()[0]["recorded_at"] == first["created_at"]
    assert (
        client.post(
            url,
            json={
                "draft": {**NOTE, "title": "修订"},
                "revision": 1,
                "state": "supported",
                "reason": "新进展",
            },
        ).status_code
        == 200
    )
    assert [v["draft"]["title"] for v in client.get(url).json()] == ["修订", NOTE["title"]]


def test_public_cutoff_content_binding_source_revisions_and_ownership(circle):
    from app.auth.security import get_optional_user

    client, user, db = circle
    client.app.dependency_overrides[get_optional_user] = lambda: user
    for item, seen in [
        ("early", "06:00"),
        ("late", "08:00"),
        ("mismatch", "05:00"),
        ("private", "05:00"),
        ("before", "03:59"),
    ]:
        db.execute(
            """INSERT INTO intel_raw_items(item_id,title,trade_date,source_tier,symbols_json,content_hash,category,url)
                   VALUES (?,?,'2025-01-02',?,'["600410"]','a','REPORT','javascript:test')""",
            [item, item, "PRIVATE" if item == "private" else "PUBLIC_FEED"],
        )
        db.execute(
            "INSERT INTO intel_release_times VALUES (?,?,'2025-01-02 04:00',?)",
            [item, "x" if item == "mismatch" else "a", "2025-01-02 " + seen],
        )
    path = BASE + "/events?since=2025-01-02&symbol=600410.SH&day="
    original = client.get(path + "2025-01-02").json()["events"]
    assert [e["title"] for e in original] == ["early"]
    assert original[0]["kind"] == "财报" and original[0]["url"] is None
    assert [e["title"] for e in client.get(path + "2025-01-03").json()["events"]] == ["late", "early"]
    body = {**NOTE, "references": [original[0]["id"]]}
    assert client.post(BASE, json={**body, "symbol": "600411.SH"}).status_code == 409
    note = client.post(BASE, json=body).json()["notes"][0]
    assert note["sources"] == original
    db.execute("UPDATE intel_raw_items SET content_hash='b'")
    assert client.get(path + "2025-01-02").json()["events"] == []
    assert client.get(BASE).json()["notes"][0]["sources"] == original
    recent = BASE + "/events?since=" + note["created_at"][:10] + "&symbol=600410.SH"
    private = client.get(recent).json()["events"][0]
    assert private["title"] == NOTE["title"]
    user.user_id = "other"
    assert client.get(recent).json()["events"] == []
    assert client.post(BASE, json={**NOTE, "references": [private["id"]]}).status_code == 409


def test_feed_is_scoped_paginated_and_checked_after_revocation(circle):
    c, who, db = circle
    db.execute("""INSERT INTO users(user_id,username,display_name,password_hash)
                  VALUES ('outside','outside','outside','unused')""")
    feed = BASE + "/shares/feed"
    own = BASE + "?include_shared=false"
    notes = []
    for i, scope in enumerate(("circle", "members", "members")):
        saved = c.post(own, json=NOTE).json()
        assert not saved["shared"]
        identifier = saved["notes"][0]["id"]
        notes.append(identifier)
        publish = {
            "draft": {**SHARE, "title": f"独立摘要 {i}"},
            "scope": scope,
            "members": ["other"] if scope == "members" else [],
        }
        result = c.post(f"{BASE}/{identifier}/share?include_shared=false", json=publish).json()
        assert not result["shared"] and result["notes"][0]["shared"]
    assert not c.get(feed + "?audience=direct").json()["items"]
    who.user_id = "other"
    assert c.get(own).json() == {"notes": [], "shared": []}
    res = c.get(feed + "?audience=direct&limit=1")
    assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
    first = res.json()
    assert first["more"] and len(first["items"]) == 1 and first["items"][0]["direct"]
    assert set(first["items"][0]) == {"title", "id", "summary", "shared_at", "mine", "direct"}
    assert not any(s in res.text for s in ["other", "member", *notes, *NOTE.values()])
    second = c.get(feed + "?audience=direct&limit=1&offset=1").json()
    assert not second["more"] and first["items"] != second["items"]
    assert len(c.get(feed).json()["items"]) == 3
    assert c.get(feed + "?audience=all&offset=-1").status_code == 422
    assert c.get(feed + "?audience=members").status_code == 422
    who.user_id = "outside"
    assert not c.get(feed + "?audience=direct").json()["items"]
    assert len(c.get(feed).json()["items"]) == 1
    who.user_id = "member"
    for identifier in notes:
        assert c.post(f"{BASE}/{identifier}/share", json={"draft": None}).status_code == 200
    who.user_id = "other"
    assert not c.get(feed).json()["items"] and not c.get(feed + "?audience=direct").json()["items"]
    who.user_id = "user-demo-trader"
    assert c.get(feed).status_code == 403


def test_daily_updates_are_private_and_acknowledge_only_the_seen_generation(circle):
    c, user, db = circle
    notices = BASE + "/updates"
    read = notices + "/read"

    def visible():
        r = c.get(notices)
        assert r.is_success and "no-store" in r.headers["cache-control"]
        return r.json()["items"]

    def confirm(items):
        entries = [
            {k: row[k] for k in ["id", "as_of", "count", "generation", "status"]} for row in items
        ]
        return c.post(read, json={"observations": entries})

    first = c.post(BASE, json=NOTE).json()["notes"][0]["id"]
    second = c.post(BASE, json=NOTE).json()["notes"][0]["id"]
    assert visible() == []
    db.execute(
        """UPDATE user_research_notes SET tracking=true, track_date='2026-12-03',
           track_evidence='收盘核验', track_status=CASE WHEN note_id=? THEN 'due' ELSE 'updated' END""",
        [second],
    )
    response = c.get(notices + "?count_only=true")
    assert response.json() == {"items": [], "total": 2}
    rows = visible()
    assert [n["id"] for n in rows] == [second, first]
    assert all(n["count"] == 1 and n["generation"] == 0 and n["evidence"] == "收盘核验" for n in rows)
    assert all(k not in n for n in rows for k in ("thesis", "counter", "share_id", "deadline"))
    user.user_id = "other"
    assert visible() == [] and confirm(rows).json() == {"affected": 0}
    user.user_id = "member"
    db.execute("UPDATE user_research_notes SET track_generation=1 WHERE note_id=?", [first])
    assert confirm(rows).json() == {"affected": 1}
    assert confirm(rows).json() == {"affected": 0}
    next_set = visible()
    assert len(next_set) == 1 and next_set[0]["id"] == first
    db.execute("UPDATE user_research_notes SET track_date='2026-12-04',check_count=2")
    assert confirm(next_set).json() == {"affected": 0}
    db.execute("UPDATE user_research_notes SET check_issue='invalid_close' WHERE note_id=?", [second])
    assert len(visible()) == 1 and confirm(visible()).json() == {"affected": 1}
    assert visible() == []
    db.execute("UPDATE user_research_notes SET check_issue=NULL")
    assert visible()[0]["id"] == second
    assert confirm(visible()).is_success
    assert not visible()
    assert c.get(BASE).json()["notes"][0]["thesis"] == NOTE["thesis"]
    assert confirm([]).status_code == 422
    user.user_id = "user-demo-trader"
    assert c.get(notices).status_code == confirm(rows).status_code == 403


def test_notebook_search_name_is_current_private_and_not_written_into_evidence(circle):
    client, user, db = circle
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES ('600410.SH','600410','原简称')")
    note = client.post(BASE, json=NOTE).json()["notes"][0]
    assert note["current_name"] == "原简称"
    db.execute("UPDATE stock_directory SET name='现简称' WHERE symbol='600410.SH'")
    updated = client.get(BASE).json()["notes"][0]
    assert updated["current_name"] == "现简称" and updated["evidence"] == NOTE["evidence"]
    assert updated["revision"] == 1
    assert client.post(f"{BASE}/{note['id']}/share", json={"draft": SHARE}).is_success
    user.user_id = "other"
    shared = client.get(BASE).json()
    assert len(shared["shared"]) == 1
    assert not shared["notes"] and "现简称" not in str(shared) and "原简称" not in str(shared)
