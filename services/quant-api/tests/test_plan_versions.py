from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.routes.personal_trades import router
from app.storage.duckdb_client import DuckDBClient, get_db

PLAN = "a" * 32
SYMBOL = "600410.SH"
TERMS = {
    "symbol": SYMBOL,
    "goal": "观察需求",
    "invalidation": "订单取消",
    "primary": 0,
    "scenarios": [
        {
            "label": "首选",
            "low": 9,
            "high": 11,
            "stop": 8,
            "target": 12,
            "conditions": ["公告确认", "量能核对"],
            "response": "再核实",
        },
        {"label": "备选", "conditions": ["新公告"], "response": "继续看"},
    ],
}


@pytest.fixture()
def desk():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES (?,?,?)", [SYMBOL, "600410", "样本"])
    db.execute("""INSERT INTO screener_daily_snapshot (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg) VALUES
                  ('2025-02-12','600410.SH','样本',10,12,9,10,10,0),('2025-02-13','600411.SH','其他',12,12,12,12,12,0),
                  ('2099-02-12','600410.SH','未来',7,7,7,7,7,0)""")
    app = FastAPI()
    from app.routes.monitor import router as alerts_router

    app.include_router(router)
    app.include_router(alerts_router)
    who = SimpleNamespace(user_id="member-a", role="trader")
    app.dependency_overrides[get_current_user] = lambda: who
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c, who, db
    db.close()


def change(c, action="save", revision=0, **params):
    if action == "save":
        params.setdefault("terms", TERMS)
    return c.post(
        "/user/plans",
        json={
            "event": {"plan_id": PLAN, "action": action, "revision": revision, "confirmed": True, **params}
        },
    )


def test_confirmation_history_rollback_and_owner_scope(desk):
    client, user, db = desk
    assert change(client, confirmed=False).status_code == 400
    assert client.get("/user/plans").json() == []
    assert change(client).status_code == 200
    assert change(client).status_code == 409
    plan = client.get("/user/trades?account=actual").json()["plans"][0]
    assert plan["quote"] is None and plan["status"] == "待核价"
    assert plan["book"]["generation"] == 1
    assert client.get("/user/trades?account=paper").json()["fills"] == []
    db.execute("""INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
                  VALUES ('2025-02-13','600410.SH','样本',10,11,9,10.5,10,5)""")
    assert change(client, "check", 1, scenario=0, results=["yes"]).status_code == 400
    assert change(client, "check", 1, scenario=0, results=["yes", "unknown"]).status_code == 200
    checked = client.get("/user/plans").json()[0]
    assert checked["status"] == "收盘在区间内" and checked["version"] == plan["version"]
    assert checked["book"]["checks"]["0"]["quote"] == {"day": "2025-02-13", "price": 10.5}
    assert change(client, "check", 2, scenario=1, results=["no"]).status_code == 200
    assert change(client, revision=3, terms={**TERMS, "primary": 1}, confirmed=False).status_code == 400
    assert client.get("/user/plans").json()[0]["source"].endswith("首选")
    assert change(client, revision=3, terms={**TERMS, "primary": 1}).status_code == 200
    edited = client.get("/user/plans").json()[0]
    assert edited["version"] != plan["version"] and edited["book"]["checks"] == {}
    assert change(client, "archive", 4).status_code == 200
    assert not client.get("/user/trades?account=actual").json()["plans"]
    assert client.get("/user/plans?archived=true").json()[0]["status"] == "已归档"
    assert change(client, "restore", 5, from_revision=1).status_code == 200
    versions = f"/user/plans/{PLAN}/versions"
    history = client.get(versions).json()
    assert [r["revision"] for r in history] == [6, 5, 4, 3, 2, 1]
    assert history[0]["terms"] == history[-1]["terms"]
    assert history[0]["version"] != history[-1]["version"]
    assert client.get(versions + "?before=3").json() == history[-2:]
    user.user_id = "member-b"
    assert client.get(versions).json() == client.get("/user/plans").json() == []
    assert change(client, "restore", 6, from_revision=1).status_code == 409
    user.user_id = "user-demo-trader"
    assert change(client).status_code == client.get(versions).status_code == 403
    assert db.fetch_scalar("SELECT count(*) FROM user_trade_journal") == 0


def test_validation_and_bound_version_when_recording(desk):
    client, _, _ = desk
    for fields in [
        {"low": 12},
        {"stop": 9},
        {"target": 11},
        {"conditions": ["相同", "相同"]},
        {"high": None},
    ]:
        terms = deepcopy(TERMS)
        terms["scenarios"][0].update(fields)
        assert change(client, terms=terms).status_code == 422
    assert change(client, terms={**TERMS, "note_id": "not-mine"}).status_code == 400
    assert change(client, terms={**TERMS, "symbol": "600411.SH"}).status_code == 400
    assert change(client).status_code == 200
    plan = client.get("/user/plans").json()[0]
    event = {
        "kind": "fill",
        "symbol": SYMBOL,
        "name": "样本",
        "side": "buy",
        "price": 10,
        "quantity": 10,
        "at": "2025-02-13T10:30",
        "plan": plan["id"],
    }

    def submit(revision=0):
        return client.post("/user/trades", json={"account": "actual", "revision": revision, "event": event})

    assert submit().status_code == 400
    event["plan_version"] = plan["version"]
    assert submit().status_code == 200
    assert change(client, revision=1, terms={**TERMS, "goal": "变更判断"}).status_code == 200
    assert submit(1).status_code == 409
    fill = client.get("/user/trades?account=actual").json()["fills"][0]
    assert fill["plan_snapshot"]["goal"] == "观察需求"
    assert fill["plan_snapshot"]["book"]["terms"]["invalidation"] == "订单取消"


def test_chart_changes_one_price_only_after_confirmation(desk):
    c, who, db = desk
    db.execute(
        """INSERT INTO monitor_rules
           (rule_id, user_id, market, symbol, name, rule_type, threshold, enabled, last_triggered_at)
           VALUES ('line-a', ?, 'CN_A', ?, '样本', 'PRICE_ABOVE', 10, FALSE, '2025-02-12 13:00:00'),
                  ('line-b', ?, 'CN_A', ?, '样本', 'VOL_SPIKE', 10, TRUE, NULL),
                  ('line-c', ?, 'US', 'ABC', '样本', 'PRICE_ABOVE', 10, TRUE, NULL)""",
        [who.user_id, SYMBOL, who.user_id, SYMBOL, who.user_id],
    )
    path = "/monitor/rules/line-a/price"
    body = {"previous": 10, "threshold": 10.32, "confirmed": True}
    assert c.put(path, json={**body, "confirmed": False}).status_code == 400
    assert c.put(path, json={**body, "threshold": 10.321}).status_code == 422
    for identity, code in (("member-b", 409), ("user-demo-trader", 403)):
        who.user_id = identity
        assert c.put(path, json=body).status_code == code
    who.user_id = "member-a"
    for key in ("line-b", "line-c"):
        assert c.put(path.replace("line-a", key), json=body).status_code == 409
    moved = c.put(path, json=body)
    assert moved.status_code == 200
    line = next(row for row in moved.json() if row["rule_id"] == "line-a")
    assert line["threshold"] == 10.32 and not line["enabled"]
    assert line["last_triggered_at"].startswith("2025-02-12")
    assert c.put(path, json=body).status_code == 409
    assert db.fetch_scalar("SELECT COUNT(*) FROM audit_logs WHERE action = 'monitor_rule_reprice'") == 1


def entry_sources(client, db):
    db.execute("""INSERT INTO user_research_pool (pool_id,user_id,symbol,name,ai_summary_json)
        VALUES ('first','member-a','600410.SH','测试标的','{}')""")
    db.execute("""INSERT INTO user_risk_book (user_id,slots_json,trade_logs_json)
        VALUES ('member-a','[{"symbol":"600410.SH","trig":12,"locked_at":"2026-01-02T01:01:00Z"}]','[]')""")
    data = client.get("/user/plans?entries=true").json()
    return [{key: row[key] for key in ("id", "version")} for row in data if not row.get("book")]


def test_one_decision_across_three_entrances_without_copying_fills(desk):
    client, user, db = desk
    sources = entry_sources(client, db)
    pool, slot = sources
    assert change(client, share_origin=True).status_code == 400
    assert (
        change(client, origin=pool["id"], origin_version=pool["version"], share_origin=True).status_code
        == 200
    )
    before, independent = client.get("/user/trades?account=actual").json()["plans"]
    assert independent["id"] == slot["id"]
    assert before["shared_entries"][0]["id"] == pool["id"]
    assert change(client, "check", 1, scenario=0, results=["yes", "no"]).status_code == 200
    assert change(client, "connect", 2, entries=sources).status_code == 200
    assert change(client, "connect", 2, entries=[]).status_code == 409
    (merged,) = client.get("/user/trades?account=actual").json()["plans"]
    assert merged["book"]["terms_at"] == before["book"]["terms_at"]
    assert merged["version"] == before["version"]
    assert merged["book"]["checks"]["0"]["results"] == ["yes", "no"]
    assert [p["id"] for p in merged["shared_entries"]] == [pool["id"], slot["id"]]
    assert change(client, revision=3, terms={**TERMS, "goal": "新判断"}).status_code == 200
    plan, *views = client.get("/user/plans?entries=true").json()
    assert plan["goal"] == "新判断" and plan["version"] != merged["version"]
    assert [v["bound_to"] for v in views] == [plan["id"], plan["id"]]
    assert views[1]["low"] == 12 and plan["low"] != 12
    assert client.get("/user/trades?account=actual").json()["fills"] == []
    assert client.get("/user/trades?account=paper").json()["fills"] == []
    user.user_id = "member-b"
    assert client.get("/user/plans?entries=true").json() == []
    assert (
        change(client, origin=pool["id"], origin_version=pool["version"], share_origin=True).status_code
        == 409
    )
    user.user_id = "member-a"
    assert change(client, "archive", 4).status_code == 200
    assert len(client.get("/user/trades?account=actual").json()["plans"]) == 2
    assert change(client, "restore", 5, from_revision=4).status_code == 200
    restored = client.get("/user/trades?account=actual").json()["plans"]
    assert len(restored) == 3 and not restored[0]["shared_entries"]


def test_entry_is_not_inherited_by_reused_slot_and_requires_confirmation(desk):
    client, _, db = desk
    _, slot = entry_sources(client, db)
    assert change(client).status_code == 200
    assert change(client, "connect", 1, confirmed=False, entries=[slot]).status_code == 400
    assert change(client, "connect", 1, entries=[slot, slot]).status_code == 422
    assert change(client, "connect", 1, entries=[slot]).status_code == 200
    db.execute("""UPDATE user_risk_book SET slots_json='[{"symbol":"600410.SH","trig":12,
        "locked_at":"2026-05-28T01:01:00Z"}]' WHERE user_id='member-a'""")
    plan, _, fresh = client.get("/user/plans?entries=true").json()
    assert not plan["shared_entries"] and not fresh.get("bound_to")
    assert fresh["version"] != slot["version"]
    assert change(client, "connect", 2, entries=[slot]).status_code == 409
    assert change(client, "connect", 2, entries=[]).status_code == 200
    assert client.get("/user/plans").json()[0]["book"]["entries"] == []


def test_competing_entrance_claims_fail_atomically(desk):
    client, _, db = desk
    pool, slot = entry_sources(client, db)
    assert change(client).status_code == 200
    second = {"plan_id": "b" * 32}
    assert change(client, **second).status_code == 200
    assert change(client, "connect", 1, entries=[slot]).status_code == 200
    assert change(client, "connect", 1, entries=[pool, slot], **second).status_code == 409
    views = {p["id"]: p for p in client.get("/user/plans?entries=true").json()}
    assert "bound_to" not in views[pool["id"]]
    assert views[slot["id"]]["bound_to"] == "book:" + PLAN
    assert change(client, "connect", 2, entries=[]).status_code == 200
    assert change(client, "connect", 1, entries=[pool, slot], **second).status_code == 200
