"""As recorded, even for backfilled executions. Never cite a private fill as public evidence."""

import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.audit.logger import write_audit_log
from app.routes import personal_trades, research_notes
from app.storage.duckdb_client import DuckDBClient, get_db

SYMBOL = "600410.SH"
NOTES = "/user/research-notes"
LOG = NOTES + "/decisions?symbol=" + SYMBOL


@pytest.fixture
def desk():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES (?,?,?)", [SYMBOL, "600410", "星桥样本"])
    for uid in ("member", "other"):
        db.execute(
            "INSERT INTO users (user_id,username,display_name,password_hash) VALUES (?,?,?,?)",
            [uid, uid, uid, "unused"],
        )
    app = FastAPI()
    app.include_router(research_notes.router)
    app.include_router(personal_trades.router)
    user = SimpleNamespace(user_id="member", role="trader")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app) as client:
        yield client, user, db
    db.close()


def test_one_symbol_through_execution_does_not_become_a_citation(desk):
    client, user, db = desk
    write_audit_log(
        db,
        category="user_action",
        action="watchlist_add",
        actor_user_id="member",
        resource_type="watchlist",
        resource_id=SYMBOL,
    )
    note = client.post(
        NOTES, json=dict(symbol=SYMBOL, title="供需判断", thesis="等待量能确认", counter="库存回升")
    ).json()["notes"][0]
    assert client.post(NOTES, json=dict(symbol="600411.SH", title="同名", thesis="另一家公司")).is_success
    terms = dict(
        symbol=SYMBOL,
        note_id=note["id"],
        goal="观察需求",
        invalidation="订单取消",
        primary=0,
        scenarios=[dict(label="首选", conditions=["公告确认", "成交核对"], response="继续观察")],
    )

    def plan(action, revision, **kwargs):
        event = dict(action=action, revision=revision, confirmed=True, plan_id="a" * 32, **kwargs)
        assert client.post("/user/plans", json=dict(event=event)).is_success

    def record(revision, account="actual", **event):
        assert client.post(
            "/user/trades", json=dict(account=account, revision=revision, event=event)
        ).is_success

    plan("save", 0, terms=terms)
    plan("check", 1, scenario=0, results=["yes", "unknown"], memo="等待完整成交")
    snapshot = client.get("/user/plans").json()[0]
    fill = dict(
        kind="fill", symbol=SYMBOL, name="星桥样本", at="2025-01-02T10:10", side="buy", price=10, quantity=100
    )
    record(0, **fill, plan=snapshot["id"], plan_version=snapshot["version"], reason="手工补记")
    record(0, "paper", **fill, reason="模拟保密")
    plan("save", 2, terms={**terms, "goal": "后来调整"})
    record(1, kind="review", seq=1, note="需要复查", discipline="adapted", lesson="先核对日期")
    one = "/user/trades/1/trail?account=actual&book_id=main&revision=2"
    response = client.get(one)
    assert "no-store" in response.headers["cache-control"] and "模拟保密" not in response.text
    points = response.json()["items"]
    assert points[0]["at"] == "2025-01-02T02:10:00Z"
    assert [r["revision"] for r in points if r["kind"] == "plan" and r["linked"]] == [1, 2]
    assert "库存回升" in response.text and "需要复查" in response.text
    assert client.get(one.replace("revision=2", "revision=1")).status_code == 409
    assert "库存回升" not in client.get(one.replace("actual", "paper").replace("=2", "=1")).text
    response = client.get(LOG)
    assert response.is_success and "no-store" in response.headers["cache-control"]
    assert "模拟保密" not in response.text and "另一家公司" not in response.text
    data = response.json()
    assert data["counts"] == dict(discovery=1, thesis=1, plan=3, review=1, execution=1)
    lookup = {i["label"]: i for i in data["items"]}
    assert "库存回升" in str(lookup["记录综合判断"]["details"])
    assert "待核对　成交核对" in lookup["核验情景"]["details"]
    assert "需要复查" in lookup["逐笔复盘"]["summary"]
    purchase = lookup["登记成交"]
    assert purchase["occurred"] == fill["at"] and not purchase["voided"]
    assert "记账时的计划　观察需求" in purchase["details"] and "后来调整" not in str(purchase)
    from datetime import UTC, date, datetime, timedelta

    from app.domains.account.research_events import timeline

    public = timeline(db, "member", SYMBOL, datetime.now(UTC).date() - timedelta(days=5), None)
    assert "手工补记" not in str(public) and "需要复查" not in str(public)
    assert not client.get(LOG + "&day=" + str(date(2025, 1, 2))).json()["items"]
    record(2, kind="void", seq=1)
    assert client.get(one.replace("=2", "=3")).status_code == 404
    plan("archive", 3)
    earlier = client.get(
        LOG + "&offset=1&limit=2",
        params={"symbol": SYMBOL, "through": data["through"], "offset": 1, "limit": 2},
    )
    assert earlier.json()["items"] == data["items"][1:3]
    now = client.get(LOG).json()
    assert all(row["archived"] for row in now["items"] if row["kind"] == "plan")
    void, old = client.get(LOG + "&kind=execution").json()["items"]
    assert void["label"] == "撤销成交" and old["voided"]
    assert client.get(LOG + "&kind=review").json()["items"][0]["voided"]
    user.user_id = "other"
    assert client.get(LOG).json()["total"] == 0
    user.user_id = "user-demo-trader"
    assert client.get(LOG).status_code == 403


def test_time_of_knowledge_not_occurrence_or_merged_first_hit(desk):
    client, _, db = desk
    client.post(NOTES, json=dict(symbol=SYMBOL, title="还需看成交", thesis="待确认"))
    db.execute(
        "UPDATE user_research_notes SET created_at='2025-10-01',check_history=?",
        [
            json.dumps(
                [
                    dict(as_of="2025-10-01", evidence="时间待核", status="archived", checked_at=None),
                    dict(
                        as_of="2025-10-02",
                        evidence="收盘后核验",
                        status="updated",
                        checked_at="2025-10-02T08:20:00+00:00",
                    ),
                    dict(
                        as_of="2025-10-06",
                        evidence="早于实际收盘",
                        status="updated",
                        checked_at="2025-10-06T06:00:00+00:00",
                    ),
                ]
            )
        ],
    )
    db.execute(
        """INSERT INTO user_alert_history(user_id,market,event_id,fingerprint,symbol,priority,payload,first_at,last_at,hits)
                  VALUES ('member','CN_A','first','test',?,1,?,'2025-10-02 03:00:00','2025-10-02 07:00:01',2)""",
        [SYMBOL, json.dumps({"message": "合并后的提醒"})],
    )
    assert client.get(LOG + "&day=2025-10-02").json()["items"] == []
    row = client.get(LOG + "&day=2025-10-07").json()
    assert row["undated_checks"] == 1 and row["total"] == 2
    assert [e["summary"] for e in row["items"]] == ["收盘后核验", "合并后的提醒"]
    for suffix in ("&through=2025-10-06", "&day=9999-12-31", "&limit=0", "&offset=-1", "&kind=paper"):
        assert client.get(LOG + suffix).status_code == 422


def test_cycle_does_not_mix_adjacent_rounds_or_backdate_merged_alerts(desk, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from app.domains.monitor import history

    client, user, db = desk
    fill = dict(kind="fill", symbol=SYMBOL, name="样本", side="buy", quantity=100, price=52.3456)
    for rev, event in enumerate(
        (
            dict(fill, at="2025-01-02T09:40", reason="首次买入"),
            dict(fill, at="2025-01-02T09:51"),
            dict(fill, at="2025-01-03T10:10", side="sell", quantity=200),
            dict(fill, at="2025-01-03T10:11", reason="第二轮入场"),
            dict(kind="review", seq=1, note="平仓后复盘", discipline="unplanned"),
        )
    ):
        assert client.post(
            "/user/trades", json={"account": "actual", "revision": rev, "event": event}
        ).is_success
    seen = datetime(2025, 1, 3, 2, 9, tzinfo=UTC)
    alert = dict(source="rule", symbol=SYMBOL, rule_type="PRICE_ABOVE", priority=4, message="首次提醒")
    saved = history.record_alert(db, "member", "CN_A", alert, at=seen)
    key = saved["event_id"]

    def act(action):
        return history.handle_alerts(
            db, "member", history.AlertAction(market="CN_A", action=action, event_ids=[key])
        )

    monkeypatch.setattr(history, "utcnow", lambda: seen.replace(tzinfo=None) + timedelta(seconds=10))
    assert act("read")["affected"] == 1
    monkeypatch.setattr(history, "utcnow", lambda: seen.replace(tzinfo=None) + timedelta(minutes=5))
    assert act("useful")["affected"] == 1
    history.record_alert(
        db, "member", "CN_A", dict(alert, message="第二轮提醒"), at=seen + timedelta(minutes=6)
    )
    history.record_alert(
        db, "member", "CN_A", dict(alert, priority=2, plan_id="c" * 32, message="无关预案"), at=seen
    )
    history.record_alert(db, "other", "CN_A", dict(alert, message="别人的提醒"), at=seen)
    db.execute("""INSERT INTO intel_raw_items(item_id,title,trade_date,symbols_json,content_hash,category)
       VALUES ('n','当时可见','2025-01-03','["600410"]','n','NOTICE'),
              ('m','稍后才可见','2025-01-03','["600410"]','m','NOTICE')""")
    db.execute("""INSERT INTO intel_release_times VALUES
       ('n','n','2025-01-03 01:00','2025-01-03 02:09:31'),
       ('m','m','2025-01-03 01:00','2025-01-03 02:10:01')""")
    url = "/user/trades/1/trail?account=actual&book_id=main&revision=5"
    old = client.get(url)
    assert old.is_success and old.json() == client.get(url.replace("/1/", "/3/")).json()
    assert "当时可见" in old.text and "稍后才可见" not in old.text
    assert "平仓后复盘" in old.text and "52.3456" in old.text
    for excluded in ("第二轮", "无关预案", "别人的提醒"):
        assert excluded not in old.text
    data = old.json()
    assert data["closed_at"] == "2025-01-03T02:10:00Z"
    assert [r["label"] for r in data["items"] if r["kind"] == "feedback"] == ["已读提醒", "标记有用"]
    assert [r["kind"] for r in data["items"]] == [
        "fill",
        "fill",
        "alert",
        "feedback",
        "news",
        "fill",
        "feedback",
        "review",
    ]
    new = client.get(url.replace("/1/", "/4/"))
    assert "第二轮提醒" in new.text and "第二轮入场" in new.text and "首次" not in new.text
    assert "标记有用" not in new.text and "平仓后复盘" not in new.text
    user.user_id = "other"
    assert client.get(url.replace("revision=5", "revision=0")).status_code == 404
    user.user_id = "user-demo-trader"
    assert client.get(url).status_code == 403


def test_action_and_history_are_one_transaction(desk, monkeypatch):
    from datetime import UTC, datetime

    from app.domains.monitor import history

    _, _, db = desk
    alert = dict(source="rule", symbol=SYMBOL, rule_type="PRICE_ABOVE", priority=4, message="一次提醒")
    key = history.record_alert(db, "member", "CN_A", alert, at=datetime.now(UTC))["event_id"]

    def fail(*_):
        raise RuntimeError("simulate failed write")

    monkeypatch.setattr(db, "executemany", fail)
    with pytest.raises(RuntimeError):
        history.handle_alerts(
            db, "member", history.AlertAction(market="CN_A", action="noise", event_ids=[key])
        )
    assert db.fetch_scalar("SELECT feedback FROM user_alert_history") is None
