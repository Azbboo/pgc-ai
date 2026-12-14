"""A-share position journal on isolated in-memory data only."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.routes.personal_trades import router
from app.storage.duckdb_client import DuckDBClient, get_db

FILL = {
    "kind": "fill",
    "symbol": "600410.SH",
    "name": "测试标的",
    "at": "2025-02-12T10:30",
    "side": "buy",
    "price": 10,
    "quantity": 100,
    "fee": 5,
    "reason": "按计划",
}


@pytest.fixture
def desk():
    db = DuckDBClient(":memory:", Path(__file__).resolve().parents[3] / "sql/schema.sql")
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    user = SimpleNamespace(user_id="first")
    app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app) as client:
        yield client, user, db
    db.close()


def append(client, event=FILL, revision=0, account="actual"):
    return client.post("/user/trades", json={"revision": revision, "event": event, "account": account})


def test_anonymous_and_shared_guest_blocked(desk):
    client, user, _ = desk
    user.user_id = "user-demo-trader"
    assert append(client).status_code == 403
    assert client.get("/user/trades?account=actual").status_code == 403
    del client.app.dependency_overrides[get_current_user]
    assert append(client).status_code == 401
    assert client.get("/user/trades?account=actual").status_code == 401


def test_isolated_by_user_and_account_and_revision(desk):
    client, user, _ = desk
    res = append(client)
    assert res.status_code == 200
    assert "no-store" in res.headers["cache-control"]
    assert res.json()["cost"] == 1005
    assert res.json()["unrealized"] is None
    assert res.json()["positions"][0]["close"] is None
    assert append(client).status_code == 409
    assert client.get("/user/trades?account=paper").json()["positions"] == []
    assert append(client, {**FILL, "side": "sell"}, account="paper").status_code == 400
    assert append(client, {**FILL, "quantity": 50}, account="paper").json()["cost"] == 505
    user.user_id = "second"
    assert client.get("/user/trades?account=actual").json()["positions"] == []
    assert append(client, {"kind": "void", "seq": 1}).status_code == 400
    assert append(client, {**FILL, "user_id": "first"}).status_code == 422
    user.user_id = "first"
    assert client.get("/user/trades?account=actual").json() == res.json()


def test_moving_average_backdating_void_and_review(desk):
    client, _, db = desk
    db.execute("""INSERT INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg)
        VALUES ('2025-02-12', '600410.SH', '测试标的', 10, 14, 10, 13, 10, 30)""")
    assert append(client).json()["unrealized"] == 295
    assert append(client, {**FILL, "price": 12}, 1).json()["cost"] == 2210
    sale = {**FILL, "side": "sell", "price": 13, "quantity": 150, "fee": None}
    assert append(client, {**sale, "at": "2025-02-11T11:00"}, 2).status_code == 400
    ledger = append(client, sale, 2).json()
    assert ledger["fees_missing"] == 1
    assert ledger["cost"] == 552.5
    assert ledger["unrealized"] == 97.5
    assert ledger["realized"] == 292.5
    assert ledger["positions"][0]["average"] == 11.05
    assert ledger["fills"][-1]["realized"] == 292.5
    assert append(client, {"kind": "void", "seq": 1}, 3).status_code == 400
    note = {"kind": "review", "seq": 3, "note": "复盘", "discipline": "planned"}
    assert append(client, note, 3).json()["fills"][-1]["note"] == "复盘"
    assert append(client, {"kind": "void", "seq": 3}, 4).json()["cost"] == 2210
    later = append(client, {**FILL, "at": "2025-02-13T11:00"}, 5).json()
    assert later["unrealized"] is None
    assert later["positions"][0]["valuation"] is None
    assert later["realized"] == 0


@pytest.mark.parametrize(
    "invalid",
    [
        {"price": 0},
        {"price": -1},
        {"price": "NaN"},
        {"quantity": 0},
        {"quantity": 0.25},
        {"fee": -1},
        {"symbol": "WRONG"},
        {"at": "2999-01-01T12:10"},
        {"at": "2025-02-31T14:20"},
    ],
)
def test_reject_invalid_manual_data(desk, invalid):
    client, _, _ = desk
    assert append(client, {**FILL, **invalid}).status_code == 422


def test_plan_link_requires_matching_user_and_symbol_and_never_prices_execution(desk):
    client, user, db = desk
    db.execute("""INSERT INTO user_research_pool (pool_id,user_id,symbol,name,ai_summary_json)
        VALUES ('pool1','first','600410.SH','测试标的','{"price":110}')""")
    db.execute("""INSERT INTO user_risk_book (user_id,slots_json,trade_logs_json)
        VALUES ('first','[{"symbol":"600410.SH","trig":220}]','[]')""")
    assert client.get("/user/trades?account=actual").json()["fills"] == []
    for revision, link in enumerate(("pool:pool1", "slot:0")):
        fill = {**FILL, "plan": link}
        user.user_id = "second"
        assert append(client, fill).status_code == 400
        user.user_id = "first"
        assert append(client, {**fill, "symbol": "000001.SZ"}, revision).status_code == 400
        assert append(client, fill, revision).json()["fills"][-1]["price"] == 10


def test_daily_reflection_and_manual_mistake_do_not_create_positions(desk):
    client, _, _ = desk
    day = {
        "kind": "daily",
        "day": "2025-02-12",
        "complete": True,
        "unplanned": False,
        "reflection": "记录依据",
    }
    before = append(client, day).json()
    assert before["positions"] == []
    assert before["daily"]["2025-02-12"]["reflection"] == "记录依据"
    after = append(client, FILL, 1).json()
    assert after["fills"][0]["mistake"] == ""
    review = {
        "kind": "review",
        "seq": 2,
        "note": "检查",
        "discipline": "planned",
        "mistake": "size",
        "lesson": "下次核对",
    }
    marked = append(client, review, 2).json()
    assert marked["fills"][0]["lesson"] == "下次核对"
    assert marked["fills"][0]["mistake"] == "size"
    assert marked["positions"] == after["positions"]
    assert client.get("/user/trades?account=paper").json()["daily"] == {}
    assert append(client, {**day, "day": "2999-01-01"}, 3).status_code == 422


def test_no_quote_never_marks_a_slot_and_entry_needs_a_user_price(desk):
    from fastapi import HTTPException

    from app.domains.review.risk_book_service import _enrich_slots_with_live_tracking
    from app.domains.screener.lifecycle_service import transition_research_pool_item

    _, _, db = desk
    slots = _enrich_slots_with_live_tracking(db, [{"symbol": "600410.SH", "trig": 18}])
    assert slots[0]["track_signal"] == "WAITING"
    assert slots[0]["live_price"] is None
    assert slots[0]["quote_day"] is None
    db.execute("""INSERT INTO screener_daily_snapshot (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
        VALUES ('2026-01-12','600410.SH','甲',18,19,17,18.25,18,'NaN'::DOUBLE),
               ('2040-01-12','600410.SH','甲',19,19,19,19,18,9)""")
    slot = _enrich_slots_with_live_tracking(db, [{"symbol": "600410.SH", "trig": 18}])[0]
    assert slot["quote_day"] == "2026-01-12" and slot["live_price"] == 18.25
    assert slot["live_chg_pct"] is None
    db.execute("""INSERT INTO user_research_pool (pool_id,user_id,symbol,name,ai_summary_json)
        VALUES ('pool1','first','600410.SH','测试标的','{"price":110}')""")
    with pytest.raises(HTTPException) as err:
        transition_research_pool_item(db, "first", "pool1", "CONFIRM_ENTRY")
    assert err.value.status_code == 422
    assert db.fetch_scalar("SELECT entry_price FROM user_research_pool WHERE pool_id='pool1'") is None


def test_versioned_plan_rejects_stale_confirmation_and_preserves_fill_evidence(desk):
    client, user, db = desk
    db.execute("""INSERT INTO user_research_pool
        (pool_id,user_id,symbol,name,ai_summary_json,strike_low,strike_high,trailing_stop,tp1_price)
        VALUES ('pool1','first','600410.SH','测试标的','{"why_watch":"原判断"}',9,10,8,12)""")
    db.execute("""INSERT INTO user_battle_plan_meta (user_id,symbol,plan_status)
        VALUES ('first','600410.SH','READY')""")
    row = client.get("/user/trades?account=actual").json()["plans"][0]
    assert row["id"] == "pool:pool1"
    assert row["goal"] == "原判断"
    assert row["stop"] == 8 and row["target"] == 12
    event = {**FILL, "plan": row["id"], "plan_version": row["version"]}
    user.user_id = "second"
    assert client.get("/user/trades?account=actual").json()["plans"] == []
    assert append(client, event).status_code == 409
    user.user_id = "first"
    snapshot = append(client, event).json()["fills"][0]["plan_snapshot"]
    assert snapshot["version"] == row["version"]
    assert snapshot["high"] == 10 and snapshot["recorded_at"]
    db.execute("UPDATE user_research_pool SET strike_high=13, pattern_label='新标签' WHERE pool_id='pool1'")
    assert append(client, event, 1).status_code == 409
    ledger = client.get("/user/trades?account=actual").json()
    assert ledger["revision"] == 1 and ledger["plans"][0]["version"] != row["version"]
    assert ledger["fills"][0]["plan_snapshot"] == snapshot
    db.execute("UPDATE user_battle_plan_meta SET plan_status='AI_ARCHIVED' WHERE user_id='first'")
    assert client.get("/user/trades?account=actual").json()["plans"] == []
    assert append(client, {**FILL, "plan": row["id"]}, 1).status_code == 400
    assert client.get("/user/trades?account=paper").json()["fills"] == []


def test_risk_slot_round_trip_and_replacement_are_distinct_even_for_identical_terms(desk):
    from app.domains.review.risk_book_service import save_risk_book
    from app.schemas import RiskBookPayload

    client, user, db = desk
    db.execute(
        """INSERT INTO user_risk_book (user_id,slots_json,trade_logs_json) VALUES ('first','[]','[]')"""
    )
    slot = {"slot_idx": 0, "symbol": FILL["symbol"], "trig": 10, "stop": 9, "target": 13, "note": "原计划"}

    def replace(inputs):
        body = RiskBookPayload.model_validate({"slots": inputs})
        save_risk_book(db, user.user_id, body)
        return client.get("/user/trades?account=actual").json()["plans"]

    first = replace([slot])[0]
    event = {**FILL, "plan": first["id"], "plan_version": first["version"]}
    assert append(client, event).status_code == 200
    same = replace([{**slot, "locked_at": "client-supplied", "live_price": 77, "track_signal": "IN_STRIKE"}])
    assert same[0]["version"] == first["version"]
    assert replace([{**slot, "target": 14}])[0]["version"] != first["version"]
    assert replace([]) == []
    latest = replace([slot])[0]
    assert latest["version"] != first["version"]
    assert append(client, event, 1).status_code == 409
    ledger = append(client, {**event, "plan_version": latest["version"]}, 1).json()
    assert ledger["fills"][0]["plan_snapshot"]["version"] == first["version"]
    assert ledger["fills"][1]["plan_snapshot"]["version"] == latest["version"]


def test_thesis_and_success_are_private_explicit_reviews_and_do_not_change_the_inventory(desk):
    client, _, db = desk
    db.execute("""INSERT INTO stock_directory (symbol, code, name, industry)
        VALUES ('600410.SH', '600410', '测试标的', '软件')""")
    before = append(client).json()
    assert before["positions"][0]["industry"] == "软件"
    event = {
        "kind": "review",
        "seq": 1,
        "note": "订单数据变化",
        "thesis": "invalid",
        "discipline": "adapted",
        "success": True,
    }
    result = append(client, event, 1).json()
    assert result["fills"][0]["thesis"] == "invalid" and result["fills"][0]["success"]
    assert result["positions"] == before["positions"]
    assert append(client, {**event, "thesis": "other"}, 2).status_code == 422
    assert append(client, {**event, "success": "yes"}, 2).status_code == 422
    assert append(client, {**event, "success": False}, 2).json()["fills"][0]["success"] is False
    assert client.get("/user/trades?account=paper").json()["fills"] == []


def test_recap_uses_exact_day_close_member_versions_and_local_day_boundaries(desk, monkeypatch):
    import json
    from datetime import datetime

    from app.domains.market import sessions

    c, user, db = desk
    today = "2026-12-04"
    clock = datetime.fromisoformat(today + "T13:31:00+08:00")
    monkeypatch.setattr(sessions, "now_cn", lambda: clock)
    db.execute(
        """INSERT INTO market_pulse_daily VALUES
      (?,'1204',3700,0,1,1,20000,48,0,72,4,20,10,51,'样本','["zt"]')""",
        [today],
    )

    def read(day=today, account="actual"):
        return c.get("/user/trades/recap", params={"day": day, "account": account})

    for i, at in enumerate(
        ["2026-12-03 15:59:59", "2026-12-03 16:00:00", "2026-12-04 07:00:00", "2026-12-04 16:00:00"], 1
    ):
        body = {"terms": {"goal": "预案依据" + str(i)}}
        db.execute(
            "INSERT INTO user_plan_versions VALUES ('first','plan',?,'600410.SH','save',?,?)",
            [i, json.dumps(body), at],
        )
        draft = {"title": "研究" + str(i), "symbol": "600410.SH", "thesis": "当时判断"}
        db.execute(
            "INSERT INTO user_thesis_versions (user_id,note_id,revision,state,reason,payload,recorded_at) VALUES ('first','note',?,'new','',?,?)",
            [i, json.dumps({"draft": draft}), at],
        )
        for market in ["US", "CN_A"]:
            db.execute(
                """INSERT INTO user_alert_history
             (user_id,market,event_id,fingerprint,symbol,priority,payload,first_at,last_at,read_at)
             VALUES ('first',?,?,'f','600410.SH',1,?,?,?,?)""",
                [market, str(i), json.dumps({"message": "提醒" + str(i)}), at, at, at if i == 2 else None],
            )
    db.execute(
        """INSERT INTO user_alert_actions
        (user_id,market,action_id,event_id,symbol,action,observed_at,hits,payload,recorded_at)
        VALUES ('first','CN_A','a','2','600410.SH','useful','2026-12-03 01:00',1,?,'2026-12-04 06:45')""",
        [json.dumps({"message": "点选时的内容"})],
    )
    assert read("2026-12-05").status_code == 400
    before = read()
    assert "no-store" in before.headers["cache-control"]
    assert before.json()["close"]["state"] == "pending"
    assert before.json()["responses_total"] == 0
    assert [r["text"] for r in before.json()["plans"]] == ["预案依据2"]
    clock = datetime.fromisoformat("2026-12-07T09:31:00+08:00")
    live = read().json()
    assert live["close"] == {"state": "closed", "up": None, "down": 0, "turnover": 20000, "pct": 0}
    assert live["plans_total"] == live["alerts_total"] == live["notes_total"] == 2
    assert live["responses_total"] == 1 and live["responses"][0]["text"] == "点选时的内容"
    assert live["responses"][0]["label"] == "标记有用"
    assert [r["version"] for r in live["notes"]] == [3, 2]
    assert [r["text"] for r in live["alerts"]] == ["提醒3", "提醒2"] and live["alerts_read"] == 1
    assert read("2026-12-03").json()["close"]["state"] == "missing"
    assert read("2026-12-05").json()["close"]["state"] == "rest"
    view = read(account="paper").json()
    assert view["close"] == live["close"]
    assert not (view["plans"] or view["alerts"] or view["notes"] or view["responses"])
    user.user_id = "second"
    assert not read().json()["notes_total"] and not read().json()["alerts_total"]
    user.user_id = "user-demo-trader"
    assert read().status_code == 403


def test_daily_entries_retain_readonly_history_without_fabricating_fills(desk):
    c, _, _ = desk
    day = "2026-12-04"
    event = {"kind": "daily", "day": day, "complete": True, "unplanned": False, "reflection": "先观察"}
    assert append(c, event).is_success
    assert append(c, {**event, "tomorrow": "回看计划"}, revision=0).status_code == 409
    result = append(c, {**event, "tomorrow": "次日核对"}, revision=1).json()
    assert not result["fills"] and not result["positions"]
    entry = result["daily"][day]
    assert [i["review_seq"] for i in entry["versions"]] == [1, 2]
    assert entry["versions"][0]["tomorrow"] == "" and entry["tomorrow"] == "次日核对"
    assert "versions" not in entry["versions"][1]
    assert c.get("/user/trades?account=actual").json()["daily"][day] == entry
    assert c.get("/user/trades?account=paper").json()["daily"] == {}
