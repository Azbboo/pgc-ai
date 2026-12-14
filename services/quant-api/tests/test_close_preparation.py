from datetime import datetime

import pytest

from app.domains.market import sessions
from tests.test_plan_versions import PLAN, SYMBOL, TERMS, change
from tests.test_plan_versions import desk as desk

URL = "/user/plans/preparation"


@pytest.fixture(autouse=True)
def market_time(monkeypatch):
    def at(local: str):
        monkeypatch.setattr(
            sessions, "now_cn", lambda: datetime.fromisoformat(local).replace(tzinfo=sessions.CN)
        )

    at("2025-02-13T15:06")
    return at


def read(client):
    response = client.get(URL)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    data = response.json()
    item = data["items"][0]
    return data, item, {"receipt": item["receipt"], "target": data["target"]}


def test_preparation_immutable_target_version_restore_and_reject_stale(desk, market_time):
    c, who, db = desk
    assert not c.get(URL).json()["items"]
    assert change(c).status_code == 200
    data, item, old = read(c)
    assert data["expected"] == data["close_day"] == "2025-02-13"
    assert item["missing"] and item["category"] == "plan" and old["target"] == "2025-02-14"
    assert change(c, revision=1, preparation=old, confirmed=False).status_code == 400
    assert len(c.get(f"/user/plans/{PLAN}/versions").json()) == 1
    assert change(c, revision=1, preparation={**old, "facts": []}).status_code == 422
    db.execute("""INSERT INTO screener_daily_snapshot (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
        VALUES ('2025-02-13','600410.SH','样本',10,10,7,8,0,0)""")
    assert change(c, revision=1, preparation=old).status_code == 409
    _, now, ref = read(c)
    assert now["category"] == "risk" and not now["missing"]
    assert "较昨收" not in str(now) and ref != old
    assert change(c, revision=1, preparation=ref, terms={**TERMS, "goal": "再核验防守价"}).status_code == 200
    assert read(c)[1]["links"][0]["prepared"]
    assert change(c, "check", 2, scenario=0, results=["unknown", "yes"]).status_code == 200
    assert change(c, "archive", 3).status_code == 200
    assert change(c, "restore", 4, from_revision=2).status_code == 200
    versions = c.get(f"/user/plans/{PLAN}/versions").json()
    for r in versions[:-1]:
        assert r["preparation"]["facts"] == now["facts"]
    latest = read(c)[2]
    market_time("2025-02-14T09:15")
    assert read(c)[2]["target"] == "2025-02-17"
    assert change(c, revision=5, preparation=latest).status_code == 409
    assert db.fetch_scalar("SELECT count(*) FROM user_trade_journal") == 0
    assert not db.fetch_scalar("SELECT count(*) FROM monitor_rules")
    who.user_id = "other"
    assert not c.get(URL).json()["items"]
    assert change(c, preparation=ref).status_code == 409
    who.user_id = "user-demo-trader"
    assert c.get(URL).status_code == 403


def test_merged_evidence_scoped_since_last_close_and_risk_first(desk):
    c, _, db = desk
    db.execute("""INSERT INTO user_watchlists(user_id,symbol,created_at) VALUES
             ('member-a','600410.SH','2025-02-11'),('member-a','600411.SH','2025-02-11'),
             ('other','600444.SH','2025-02-11')""")
    db.execute("""INSERT INTO user_alert_history(user_id,market,event_id,fingerprint,symbol,priority,payload,first_at,last_at)
             VALUES ('member-a','CN_A','r1','x','600411.SH',1,'{"message":"当日提醒"}','2025-02-12 16:01','2025-02-12 16:01'),
             ('member-a','CN_A','r2','y','600410.SH',1,'{"message":"旧提醒"}','2025-02-12 15:59','2025-02-12 15:59'),
             ('member-a','CN_A','r3','z','600410.SH',1,'{"message":"未来"}','2025-02-13 07:07','2025-02-13 07:07'),
             ('other','CN_A','r4','w','600410.SH',1,'{"message":"别人"}','2025-02-13 07:03','2025-02-13 07:03')""")
    db.execute("""INSERT INTO user_discovery_decisions(user_id,market,event_id,revision,choice,comment_text,snapshot,recorded_at)
            VALUES ('member-a','CN_A','e1',1,'follow','检查产能','{"symbols":["600410.SH"],"title":"观察"}','2025-02-13 04:00'),
               ('member-a','CN_A','e2',1,'wait','','{"symbols":["600412.SH"]}','2025-02-13 04:00'),
               ('member-a','CN_A','e2',2,'clear','','{"symbols":["600412.SH"]}','2025-02-13 04:01')""")
    db.execute("""INSERT INTO user_research_notes(note_id,user_id,symbol,title,thesis,counter_evidence,evidence,created_at)
              VALUES ('n1','member-a','600410.SH','跟踪产量','产量增加','产量未增加','公告','2025-02-13 01:01')""")
    event = {
        "kind": "fill",
        "symbol": SYMBOL,
        "name": "样本",
        "at": "2025-02-13T10:02:00",
        "side": "buy",
        "price": 10,
        "quantity": 100,
        "fee": 2,
    }
    for acc in ("actual", "paper"):
        assert c.post("/user/trades", json={"account": acc, "revision": 0, "event": event}).status_code == 200
    data, risk, _ = read(c)
    assert risk["symbol"] == "600411.SH" and "当日提醒" in str(risk)
    assert len(data["items"]) == 2
    assert all(word not in str(data) for word in ["旧提醒", "未来", "别人", "600412.SH", "600444.SH"])
    p = data["items"][1]
    assert p["category"] == "position"
    assert {"watch", "discovery", "note", "holding", "fill", "close"} == {f["kind"] for f in p["facts"]}
    assert "检查产能" in str(p) and "跟踪产量" in str(p) and "持有 100 股" in str(p)
    assert change(c, preparation={"target": data["target"], "receipt": p["receipt"]}).status_code == 200


def test_closed_sessions_advance_together_and_do_not_assume_unpublished_day(desk, market_time):
    c, _, db = desk
    assert change(c).status_code == 200
    market_time("2025-02-13T15:04:59")
    data, item, _ = read(c)
    assert data["close_day"] == data["expected"] == "2025-02-12"
    assert not item["missing"]
    assert c.get("/user/plans").json()[0]["quote"]["day"] == data["close_day"]
    db.execute("""INSERT INTO screener_daily_snapshot (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
          VALUES ('2025-05-01','600410.SH','假期',7,7,7,7,7,0)""")
    market_time("2025-05-04T11:00")
    data, _, _ = read(c)
    assert data["expected"] == data["since"] == "2025-04-30" and data["close_day"] == "2025-02-13"
    assert data["target"] == "2025-05-06"
    market_time("2026-12-31T15:10")
    assert read(c)[0]["target"] == "2027-01-04"
    market_time("2027-12-31T15:10")
    assert read(c)[0]["target"] is None


def test_examples_do_not_become_private_watch_intent(desk):
    c, _, db = desk
    db.execute(
        "INSERT INTO user_watchlists(user_id,symbol,origin_type) VALUES ('member-a','600410.SH','STARTER')"
    )
    assert c.get(URL).json()["items"] == []


def test_avoid_carrying_invalid_assessment_between_books():
    from app.domains.monitor.discipline import findings

    first = {
        "seq": 1,
        "book_id": "b",
        "symbol": SYMBOL,
        "name": "样本",
        "quantity": 20,
        "side": "buy",
        "thesis": "invalid",
    }
    second = {**first, "book_id": "main", "seq": 2, "thesis": ""}
    ledger = {"account": "actual", "cost": 0, "positions": [], "fills": [first, second]}
    settings = {"check_thesis": True}
    assert findings(ledger, settings)[0]["rule_type"] == "invalid_thesis"
    ledger["fills"].append({**first, "seq": 3, "thesis": "", "side": "sell"})
    assert not findings(ledger, settings)


def test_confirmed_shares_override_raw_balance_in_discipline_checks():
    from app.domains.monitor.discipline import findings

    buy = {"symbol": SYMBOL, "seq": 1, "quantity": 100, "side": "buy", "position_after": 100, "name": "样本"}
    # Corporate action doubled the original 100 shares, then a partial sale left 100.
    partial = dict(buy, seq=3, side="sell", thesis="invalid", review_seq=4)
    ledger = {"account": "actual", "cost": 0, "positions": [], "fills": [buy, partial]}
    settings = {"check_thesis": True}
    assert len(findings(ledger, settings)) == 1
    ledger["fills"].extend([dict(buy, seq=5, side="sell", position_after=0), dict(buy, seq=6)])
    assert not findings(ledger, settings)
    # A sale of an opening position can also be the only fill in the round.
    ledger["fills"] = [dict(partial, position_after=0), dict(buy, seq=7)]
    assert not findings(ledger, settings)
