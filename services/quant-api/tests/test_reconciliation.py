"""Statements and trades share a revision. They never share execution semantics."""

from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.review.preparation_sources import Sources
from app.routes import capital, personal_trades
from app.storage.duckdb_client import DuckDBClient, get_db

ROUTE = "/user/trades"
POST = ROUTE + "/reconcile"
CAP = "/user/capital"
BASE = dict(account="actual", book_id="main")
SYMBOL = "600410.SH"
OPEN = dict(category="opening", symbol=SYMBOL, at="2025-02-11T09:00", amount="1000.50", quantity=100)
CHANGE = dict(category="shares", symbol=SYMBOL, at="2025-02-12T09:00", previous=100, quantity=200)
CASH = dict(category="cash", symbol=SYMBOL, at="2025-02-13T08:00", amount="99.97")
SELL = dict(
    kind="fill", at="2025-02-12T10:04", side="sell", name="样本", symbol=SYMBOL, price=8, quantity=150, fee=2
)


@pytest.fixture
def desk():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES ('600410.SH','600410','样本')")
    app = FastAPI()
    app.include_router(capital.router)
    app.include_router(personal_trades.router)
    who = SimpleNamespace(user_id="first")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: who
    with TestClient(app) as client:
        yield client, who, db
    db.close()


def preview(c, event, rev=0, **scope):
    return c.post(POST, json={**BASE, **scope, "event": event, "revision": rev, "action": "preview"})


def accept(c, event, rev=0, **scope):
    check = preview(c, event, rev, **scope)
    assert check.status_code == 200, check.text
    result = c.post(
        POST,
        json={
            **BASE,
            **scope,
            "event": event,
            "revision": rev,
            "action": "commit",
            "confirmed": True,
            "receipt": check.json()["receipt"],
        },
    )
    assert result.status_code == 200, result.text
    assert result.json()["after"] == check.json()["after"]
    return result.json()["journal"]


def test_open_and_split_never_invent_a_fill_or_a_fee(desk):
    c, _, db = desk
    assert preview(c, OPEN).json()["after"]["cost"] == 1000.50
    assert db.fetch_scalar("SELECT count(*) FROM user_trade_journal") == 0
    db.execute("SET TimeZone='Asia/Shanghai'")
    before = datetime.now(UTC).replace(tzinfo=None)
    state = accept(c, OPEN)
    stamp = db.fetch_scalar("SELECT recorded_at FROM user_trade_journal")
    assert before <= stamp <= datetime.now(UTC).replace(tzinfo=None)
    assert not state["fills"] and state["positions"][0]["quantity"] == 100
    data = Sources(db, "first", datetime.now(UTC), date(2025, 2, 11))
    data.ledger(state)
    assert data.facts[SYMBOL][0].kind == "holding"
    assert data.facts[SYMBOL][0].text.startswith("期初带入后合计持有 100 股")
    adjusted = accept(c, CHANGE, 1)
    assert adjusted["positions"][0]["average"] == 5.0025
    assert adjusted["cost"] == 1000.50 and adjusted["realized"] == adjusted["fees_missing"] == 0
    assert c.post(ROUTE, json={**BASE, "revision": 2, "event": SELL}).status_code == 200
    paid = accept(c, CASH, 3)
    assert paid["cash_income"] == 99.97
    assert paid["positions"][0]["quantity"] == 50 and paid["cost"] == 250.13
    assert paid["realized"] == 447.63 and len(paid["fills"]) == 1
    sale = paid["fills"][0]
    assert sale["position_after"] == 50 and sale["brought_forward"] and sale["holding_seq"] == 1
    assert c.get(ROUTE + "/3/comparison?account=actual&revision=4").status_code == 400
    trail = c.get(ROUTE + "/3/trail?account=actual&book_id=main&revision=4").json()
    assert trail["holding_seq"] == 1 and not trail["closed_at"]
    assert [p["kind"] for p in trail["items"]] == ["inventory", "inventory", "fill"]
    assert "50 股" in trail["items"][2]["details"][0]
    assert preview(c, dict(category="cancel", seq=2), 4).status_code == 400
    assert preview(c, CASH, 4).status_code == 400
    assert preview(c, dict(category="cancel", seq=3), 4).status_code == 400
    assert c.post(ROUTE, json={**BASE, "revision": 4, "event": {"kind": "void", "seq": 1}}).status_code == 400
    net = accept(c, dict(CASH, amount="-3.52"), 4)
    assert net["cash_income"] == 96.45 and net["realized"] == 447.63
    summary = c.get(CAP + "/summary").json()
    local = next(b for b in summary["books"] if b["market"] == "CN_A")
    assert local["cost"] == 250.13 and local["cash_income"] == 96.45
    reverted = accept(c, dict(category="cancel", seq=4), 5)
    assert reverted["cash_income"] == -3.52 and len(reverted["adjustments"]) == 3
    assert db.fetch_scalar("SELECT count(*) FROM user_trade_journal") == 6


def test_adjustments_use_the_same_revision_and_are_scoped_to_one_book(desk):
    c, who, _ = desk
    req = dict(event=dict(kind="book", market="CN_A", account_name="样本", portfolio="对照"), revision=0)
    extra = c.post(CAP, json=req).json()["books"][-1]["book_id"]
    approved = preview(c, OPEN).json()["receipt"]
    commit = {
        **BASE,
        "event": OPEN,
        "revision": 0,
        "confirmed": True,
        "receipt": approved,
        "action": "commit",
    }
    assert c.post(POST, json={**commit, "event": dict(OPEN, quantity=200)}).status_code == 409
    assert c.post(POST, json={**commit, "book_id": extra}).status_code == 409
    assert c.post(POST, json={**commit, "account": "paper"}).status_code == 409
    assert c.post(POST, json={**commit, "confirmed": False}).status_code == 422
    who.user_id = "second"
    assert c.post(POST, json=commit).status_code == 409
    assert preview(c, OPEN, book_id=extra).status_code == 404
    who.user_id = "first"
    assert c.post(POST, json=commit).status_code == 200
    assert c.post(POST, json=commit).status_code == 409
    assert preview(c, dict(category="cancel", seq=1), 1, book_id=extra).status_code == 400
    assert preview(c, CHANGE, 1, book_id=extra).status_code == 400
    assert not c.get(ROUTE + "?account=paper").json()["positions"]
    state = accept(c, dict(OPEN, quantity=50), 1, book_id=extra)
    assert state["positions"][0]["quantity"] == 50
    position = c.get(ROUTE + "?account=actual").json()["positions"][0]
    assert position["quantity"] == 150
    assert set(position["book_ids"]) == {"main", extra}
    assert c.get(ROUTE + "?account=actual&book_id=main").json()["positions"][0]["quantity"] == 100
    who.user_id = "second"
    assert not c.get(ROUTE + "?account=actual").json()["adjustments"]
    who.user_id = "user-demo-trader"
    assert preview(c, OPEN).status_code == 403


def test_retrospective_edits_cannot_break_a_confirmed_balance(desk):
    c, _, _ = desk
    accept(c, OPEN)
    accept(c, CHANGE, 1)
    for at in ["2025-02-12T08:59", "2025-02-12T09:00", "2025-02-10T17:00"]:
        assert (
            c.post(
                ROUTE, json={**BASE, "revision": 2, "event": dict(SELL, at=at, side="buy", quantity=50)}
            ).status_code
            == 400
        )
    row = dict(code="600410", side="买入", at="2025-2-12 8:59", quantity="25", price="11")
    request = {**BASE, "action": "preview", "revision": 2}
    check = c.post(ROUTE + "/import", json={**request, "rows": [row]}).json()
    assert not check["receipt"] and "调整前股数" in check["problem"]
    sell = dict(row, side="卖出", at="2025-2-12 11:00", quantity="200", fee="1")
    check = c.post(ROUTE + "/import", json={**request, "rows": [sell]}).json()
    assert check["receipt"] and check["after"]["positions"] == 0 and check["after"]["count"] == 1
    assert check["after"]["realized"] == 1198.5
    reverted = accept(c, dict(category="cancel", seq=2), 2)
    assert reverted["positions"][0]["quantity"] == 100
    assert not accept(c, dict(category="cancel", seq=1), 3)["positions"]


def test_unknown_missing_duplicate_and_future_inventory_is_blocked(desk):
    c, _, _ = desk
    for event in [
        dict(OPEN, at="2099-01-01T00:00"),
        dict(OPEN, quantity=True),
        dict(OPEN, amount="-1"),
        dict(CHANGE, quantity=100),
        dict(CHANGE, previous=0),
        dict(CASH, amount="0"),
        dict(CASH, amount="0.001"),
        dict(OPEN, amount="NaN"),
    ]:
        assert preview(c, event).status_code == 422
    for event in [CHANGE, CASH, dict(OPEN, symbol="600411.SH")]:
        assert preview(c, event).status_code == 400
    accept(c, OPEN)
    assert preview(c, dict(OPEN, at="2025-02-11T09:01"), 1).status_code == 400
    assert preview(c, dict(CHANGE, previous=99), 1).status_code == 400
    accept(c, dict(CHANGE, quantity=25), 1)
    res = c.post(ROUTE, json={**BASE, "revision": 2, "event": dict(SELL, quantity=25)}).json()
    assert not res["positions"] and res["realized"] == -802.5
    assert accept(c, CASH, 3)["cash_income"] == 99.97


def test_adjustment_factor_is_evidence_only_within_holding_window(desk):
    c, _, db = desk
    db.execute("""INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,adj_factor)
        VALUES ('2025-02-10','600410.SH','样本',12,12,12,12,12,0,1),
               ('2025-02-11','600410.SH','样本',11,11,11,11,12,-8,1.2),
               ('2040-03-05','600410.SH','样本',11,11,11,11,11,0,9)""")
    state = accept(c, OPEN)
    assert state["positions"][0]["factor_day"] is None
    db.execute("""INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,adj_factor)
        VALUES ('2025-02-12','600410.SH','样本',10,10,10,10,11,-9,1.3)""")
    state = c.get(ROUTE + "?account=actual&book_id=main").json()
    assert state["positions"][0]["factor_day"] == "2025-02-12"
    assert state["positions"][0]["quantity"] == 100 and state["cash_income"] == 0
    assert state["revision"] == 1 and state["fills"] == []
