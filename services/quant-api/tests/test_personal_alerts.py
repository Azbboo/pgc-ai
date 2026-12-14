from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.monitor.history import record_alert
from app.routes.monitor import router
from app.routes.personal_trades import router as journal
from app.services.monitor_service import evaluate_rules_for_ticks
from app.storage.duckdb_client import DuckDBClient, get_db

BASE = "/monitor/inbox"
SYMBOL = "600410.SH"
DATA = {
    "priority": 1,
    "rule_type": "STOP_LOSS",
    "symbol": SYMBOL,
    "message": "测试",
    "threshold": 8,
    "source": "rule",
}


@pytest.fixture
def member():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    db.execute("INSERT INTO stock_directory (symbol,code,name) VALUES ('600410.SH','600410','样本')")
    app = FastAPI()
    app.include_router(router)
    app.include_router(journal)
    user = SimpleNamespace(user_id="first", role="user")
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c, user, db
    db.close()


def test_market_owner_snooze_and_away_summary(member):
    c, user, db = member

    def change(revision, action, **kw):
        return c.post(
            "/monitor/preferences", json={"market": "CN_A", "revision": revision, "action": action, **kw}
        )

    active = change(0, "away")
    assert active.status_code == 200
    assert change(0, "away").status_code == 409
    at = datetime.now(UTC)
    event = record_alert(db, user.user_id, "CN_A", DATA, at=at)
    assert event and not event["interrupt"]
    assert change(1, "return").status_code == 200
    assert not record_alert(db, user.user_id, "CN_A", DATA, at=at)
    response = c.get(BASE + "?view=away")
    assert "no-store" in response.headers["cache-control"]
    view = response.json()
    assert view["away_total"] == view["unread"] == 1
    assert not c.get(BASE + "?market=US").json()["items"]
    event_id = event["event_id"]

    def act(action, **params):
        return c.post(
            BASE + "/actions", json={"market": "CN_A", "action": action, "event_ids": [event_id], **params}
        )

    user.user_id = "second"
    assert act("read").json()["affected"] == 0
    assert c.get(BASE).json()["unread"] == 0
    user.user_id = "first"
    assert act("later", minutes=15).status_code == 200
    assert c.get(BASE).json()["unread"] == 0
    assert len(c.get(BASE + "?view=later").json()["items"]) == 1
    assert act("resume").status_code == 200
    assert act("useful").status_code == 200
    assert c.get(BASE).json()["items"][0]["feedback"] == "useful"
    assert act("read").status_code == 200
    assert act("read").json()["affected"] == act("useful").json()["affected"] == 0
    assert db.fetchall_dicts("SELECT action,hits,user_id FROM user_alert_actions ORDER BY recorded_at") == [
        {"action": name, "hits": 1, "user_id": "first"} for name in ("later", "resume", "useful", "read")
    ]
    assert change(2, "clear").status_code == 200
    assert len(c.get(BASE).json()["items"]) == 1
    assert not c.get(BASE + "?view=away").json()["items"]
    assert not c.get(BASE + "?view=unread").json()["items"]
    user.user_id = "user-demo-trader"
    assert c.get(BASE).status_code == 403
    assert change(0, "away").status_code == 403


def test_only_owned_risk_and_plan_interrupt_even_if_all_channels_enabled(member):
    c, user, db = member
    cfg = {
        "market": "CN_A",
        "revision": 0,
        "action": "configure",
        "settings": {"intensity": "priority", "sound": True, "desktop": True},
    }
    assert c.post("/monitor/preferences", json=cfg).status_code == 200
    at = datetime.now(UTC)
    for level in range(1, 5):
        item = record_alert(db, user.user_id, "CN_A", {**DATA, "priority": level}, at=at)
        assert item["interrupt"] == item["desktop"] == item["sound"] == (level <= 2)
    assert (
        c.post(
            "/monitor/preferences", json={"market": "CN_A", "revision": 1, "action": "quiet", "minutes": 15}
        ).status_code
        == 200
    )
    assert not record_alert(db, user.user_id, "CN_A", {**DATA, "threshold": 7}, at=datetime.now(UTC))[
        "interrupt"
    ]
    for i in range(45):
        record_alert(db, user.user_id, "CN_A", {**DATA, "threshold": 20 + i}, at=at - timedelta(hours=1))
    first = c.get(BASE).json()
    assert first["unread"] == 50 and first["cursor"]
    rest = c.get(BASE + "?cursor=" + first["cursor"]).json()
    assert not rest["cursor"] and len({r["id"] for r in first["items"] + rest["items"]}) == 50


def test_plan_rule_never_follows_a_replacement_without_owner_confirmation(member):
    c, user, db = member
    plan_id = "a" * 32
    terms = {
        "symbol": SYMBOL,
        "goal": "研究",
        "invalidation": "反证",
        "primary": 0,
        "scenarios": [{"label": "原案", "response": "复核", "conditions": ["条件"], "target": 12}],
    }
    event = {"action": "save", "confirmed": True, "plan_id": plan_id, "revision": 0, "terms": terms}
    assert c.post("/user/plans", json={"event": event}).status_code == 200
    version = c.get("/user/plans").json()[0]["version"]
    link = {"plan_id": plan_id, "plan_version": version, "field": "target", "confirmed": True}
    body = {"symbol": SYMBOL, "rule_type": "PRICE_ABOVE", "name": "样本", "threshold": 12, "plan_link": link}
    assert c.post("/monitor/rules", json={**body, "threshold": 15}).status_code == 400
    user.user_id = "second"
    assert c.post("/monitor/rules", json=body).status_code == 409
    user.user_id = "first"
    saved = c.post("/monitor/rules", json=body)
    assert saved.status_code == 200
    rule_id = saved.json()["rule_id"]
    assert c.post("/monitor/rules", json=body).status_code == 409
    ticks = {SYMBOL: {"price": 12.5}}
    alerts = evaluate_rules_for_ticks(db, user.user_id, ticks)
    assert len(alerts) == 1 and alerts[0]["priority"] == 2 and alerts[0]["plan_version"] == version
    assert (
        c.put(
            "/monitor/rules/" + rule_id + "/price", json={"confirmed": True, "previous": 12, "threshold": 13}
        ).status_code
        == 409
    )
    assert (
        c.post(
            "/user/plans", json={"event": {**event, "revision": 1, "terms": {**terms, "goal": "新逻辑"}}}
        ).status_code
        == 200
    )
    assert not evaluate_rules_for_ticks(db, user.user_id, ticks)
    assert c.patch("/monitor/rules/" + rule_id, json={"enabled": False}).status_code == 200
    assert c.patch("/monitor/rules/" + rule_id, json={"enabled": True}).status_code == 409
    assert c.post("/monitor/rules", json=body).status_code == 409


def test_opt_in_discipline_and_revision_history_are_private_and_never_include_paper(member):
    c, user, db = member
    cfg = {
        "market": "CN_A",
        "action": "configure",
        "revision": 0,
        "settings": {
            "single_limit": 60,
            "check_thesis": True,
            "check_unplanned": True,
        },
    }
    assert c.post("/monitor/preferences", json=cfg).status_code == 200
    fill = {
        "kind": "fill",
        "symbol": SYMBOL,
        "name": "样本",
        "at": "2025-02-12T10:20",
        "quantity": 100,
        "price": 10,
        "side": "buy",
    }

    def post(event, rev, account="actual"):
        r = c.post("/user/trades", json={"account": account, "revision": rev, "event": event})
        assert r.status_code == 200
        return r.json()

    assert "discipline_check" not in post(fill, 0, "paper")
    assert c.get(BASE).json()["unread"] == 0
    first = post(fill, 0)
    assert first["discipline_check"]["new"][0]["rule_type"] == "single_limit"
    review = {"kind": "review", "seq": 1, "discipline": "unplanned", "thesis": "invalid", "note": "初次复核"}
    result = post(review, 1)
    assert {r["rule_type"] for r in result["discipline_check"]["new"]} == {"invalid_thesis", "unplanned"}
    path = "/monitor/discipline?revision=2"
    previous = db.fetch_scalar("SELECT sum(hits) FROM user_alert_history")
    preview = c.get(path)
    assert "no-store" in preview.headers["cache-control"]
    assert [m["rule_type"] for m in preview.json()["notices"]] == ["single_limit", "invalid_thesis"]
    assert db.fetch_scalar("SELECT sum(hits) FROM user_alert_history") == previous
    user.user_id = "other"
    assert c.get(path).status_code == 409
    assert c.get("/monitor/discipline?revision=0").json()["notices"] == []
    user.user_id = "first"
    post({**review, "thesis": "changed", "note": "核实新证据"}, 2)
    assert c.get(path).status_code == 409
    stored = c.get("/user/trades?account=actual").json()["fills"][0]
    assert [r["note"] for r in stored["review_history"]] == ["初次复核", "核实新证据"]
    assert c.post("/monitor/discipline", json={"revision": 2}).status_code == 409
    cfg.update(settings={}, revision=1)
    assert c.post("/monitor/preferences", json=cfg).status_code == 200
    assert not c.post("/monitor/discipline", json={"revision": 3}).json()["findings"]
    assert c.get(BASE).json()["unread"] == 3


def test_overlap_quarantines_future_private_items_and_missing_sector_members(member):
    c, _, db = member
    db.execute("""INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
        VALUES ('2025-02-14','600410.SH','样本',10,12,8,10,10,0)""")
    db.execute("""INSERT INTO sector_member_map (trade_date,level,sector_code,sector_name,symbol) VALUES
        ('2025-02-14','CONCEPT','a','电池','600410.SH'),
        ('2025-02-14','CONCEPT','b','电池','600410.SH'),
        ('2025-02-14','CONCEPT','a','电池','600411.SH'),
        ('2099-02-14','CONCEPT','c','未来','600412.SH')""")
    for i, symbol in enumerate([SYMBOL, "600411.SH", "600412.SH"]):
        fill = {
            "kind": "fill",
            "symbol": symbol,
            "side": "buy",
            "name": "样本",
            "at": "2025-02-12T10:00",
            "price": 10,
            "quantity": 10,
        }
        assert (
            c.post("/user/trades", json={"revision": i, "account": "actual", "event": fill}).status_code
            == 200
        )
    now = datetime.now(UTC).replace(tzinfo=None)
    for i, (tier, cat, at) in enumerate(
        [
            ("PUBLIC_FEED", "FLASH", now),
            ("INTERNAL", "CLIP", now),
            ("WEB_SEARCH", "FLASH", now + timedelta(days=3)),
            ("PUBLIC_FEED", "FLASH", now - timedelta(hours=1)),
            ("PUBLIC_FEED", "FLASH", now - timedelta(hours=2)),
            ("PUBLIC_FEED", "FLASH", now - timedelta(hours=4)),
        ]
    ):
        db.execute(
            """INSERT INTO intel_raw_items
                   (item_id,trade_date,source_tier,category,source_name,title,content_hash,symbols_json,published_at,materiality_passed)
                   VALUES (?,?,?,?,?,'标题',?,?,?,TRUE)""",
            [str(i), at.date(), tier, cat, "样本", str(i), '["600410.SH"]', at],
        )
        if i < 3:
            db.execute("INSERT INTO intel_release_times VALUES (?,?,?,?)", [str(i), str(i), at, at])
    db.execute("UPDATE intel_raw_items SET symbols_json=? WHERE item_id='0'", ['["600410"]'])
    db.execute("INSERT INTO intel_release_times VALUES ('4','4',?,?)", [now, now + timedelta(hours=2)])
    db.execute("INSERT INTO intel_release_times VALUES ('5','old',?,?)", [now, now])
    result = c.get("/user/trades/overlap?account=actual&revision=3").json()
    assert result["unmatched"] == ["600412.SH"]
    assert result["coverage"] == 66.67
    assert result["overlaps"] == [{"symbols": ["600410.SH", "600411.SH"], "name": "电池", "cost_pct": 66.67}]
    assert len(result["events"]) == 1 and result["events"][0]["cost_pct"] == 33.33


def test_same_price_or_paused_rule_never_consumes_a_second_slot(member):
    c, _, db = member
    path = "/monitor/rules"
    item = {"symbol": SYMBOL, "rule_type": "PRICE_BELOW", "name": "样本", "threshold": 12.22}
    for change in ({"threshold": 12.221}, {"symbol": "AAPL"}, {"symbol": "600410.SZ"}):
        assert c.post(path, json={**item, **change}).status_code == 422
    one = c.post(path, json=item)
    assert one.status_code == 200
    rid = one.json()["rule_id"]
    assert c.post(path, json={**item, "symbol": "600410"}).status_code == 409
    assert c.patch(path + "/" + rid, json={"enabled": False}).status_code == 200
    assert c.post(path, json=item).status_code == 409
    next_rule = c.post(path, json={**item, "threshold": 11.22}).json()
    assert (
        c.put(
            path + "/" + next_rule["rule_id"] + "/price",
            json={
                "confirmed": True,
                "previous": 11.22,
                "threshold": 12.22,
            },
        ).status_code
        == 409
    )
    assert db.fetch_scalar("SELECT COUNT(*) FROM monitor_rules WHERE enabled") == 1
    assert db.fetch_scalar("SELECT threshold FROM monitor_rules WHERE enabled") == 11.22


def test_reviewed_scope_and_history_survive_settings_changes_and_other_devices(member, monkeypatch):
    from app.domains.monitor import absences, history, preferences

    c, who, db = member
    url = "/monitor/absences"
    now = datetime(2026, 12, 4, 1, 42)
    monkeypatch.setattr(absences, "CHANGES", 2)
    monkeypatch.setattr(preferences, "utcnow", lambda: now)
    monkeypatch.setattr(history, "utcnow", lambda: now)

    def change(revision, action, **kw):
        return c.post(
            "/monitor/preferences",
            json={
                "market": "CN_A",
                "revision": revision,
                "action": action,
                **kw,
            },
        )

    def scope():
        return c.get(BASE + "?view=away").json()["coverage"]["scope"]

    old = scope()
    rule = c.post(
        "/monitor/rules",
        json={
            "symbol": SYMBOL,
            "rule_type": "PRICE_ABOVE",
            "threshold": 19.31,
        },
    ).json()
    assert change(0, "away", scope=old).status_code == 409
    assert not c.get(BASE).json()["policy"]["away_from"]
    assert change(0, "away", scope=scope()).is_success
    assert c.get(url).json()["items"] == []
    assert c.get(url + "/1").status_code == 404
    for i in range(3):
        now += timedelta(seconds=3)
        record_alert(db, who.user_id, "CN_A", {**DATA, "subject": f"test-{i}"}, at=now.replace(tzinfo=UTC))
    now += timedelta(minutes=6)
    assert change(1, "return").is_success
    assert change(2, "quiet", minutes=60).is_success
    assert change(3, "clear").is_success
    assert c.delete("/monitor/rules/" + rule["rule_id"]).is_success
    # First page holds only the clear and the copied summary in 'quiet'.
    page = c.get(url)
    assert "no-store" in page.headers["cache-control"]
    assert page.json() == {"items": [], "before": 3}
    page = c.get(url, params={"before": page.json()["before"]}).json()
    assert [r["revision"] for r in page["items"]] == [2]
    assert page["before"] is None
    assert c.get(url + "/3").status_code == 404
    assert c.get(url + "/2?market=US").status_code == 404
    assert c.get(url + "?market=US").json()["items"] == []
    monkeypatch.setattr(history, "MAX_PAGE", 2)
    detail = c.get(url + "/2")
    assert "no-store" in detail.headers["cache-control"]
    sample = detail.json()
    assert "policy" not in sample and sample["away_total"] == 3
    assert sample["coverage"]["rules"][0]["threshold"] == 19.31
    assert sample["coverage"]["rules"][0]["first_gap"] == sample["start"]
    assert len(sample["items"]) == 2
    second = c.get(url + "/2?cursor=" + sample["cursor"]).json()
    assert len(second["items"]) == 1 and not second["cursor"]
    assert len({e["id"] for e in sample["items"] + second["items"]}) == 3
    current = c.get(BASE).json()
    assert not current["policy"]["away_from"] and current["unread"] == 3
    who.user_id = "other"
    assert c.get(url + "/2").status_code == 404
    assert c.get(url).json()["items"] == []
    who.user_id = "user-demo-trader"
    assert c.get(url + "/2").status_code == c.get(url).status_code == 403
