from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.review import trade_imports
from app.routes.personal_trades import router
from app.storage.duckdb_client import DuckDBClient, get_db

ROUTE = "/user/trades/import"
BUY = {
    "code": "000002",
    "at": "2025/2/12 9:35:06",
    "side": "证券买入",
    "quantity": "1,000",
    "price": "10.25",
    "reference": "成交一",
}
SELL = {
    **BUY,
    "code": "SZ000002",
    "at": "20250212 12:00:30",
    "side": "卖出",
    "quantity": "500",
    "price": "11",
    "fee": "5",
    "reference": "成交二",
}
BASE = {"account": "actual", "revision": 0, "action": "preview"}


@pytest.fixture
def desk():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES ('000002.SZ','000002','样本')")
    app = FastAPI()
    app.include_router(router)
    who = SimpleNamespace(user_id="a")
    app.dependency_overrides[get_current_user] = lambda: who
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c, who, db
    db.close()


def preview(client, **params):
    result = client.post(ROUTE, json={**BASE, **params})
    assert result.status_code == 200
    return result.json()


def commit(req, receipt):
    return {**BASE, **req, "action": "commit", "confirmed": True, "receipt": receipt}


def test_import_reconcile_append_and_reverse_batch(desk):
    c, who, db = desk
    db.execute("SET TimeZone='Asia/Shanghai'")
    before = datetime.now(UTC).replace(tzinfo=None)
    req = {"rows": [SELL, BUY]}
    plan = preview(c, **req)
    assert plan["receipt"] and plan["count"] == 2
    assert plan["after"] == {"count": 2, "positions": 1, "cost": 5125, "realized": 370, "missing": 1}
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_trade_journal") == 0
    body = commit(req, plan["receipt"])
    assert c.post(ROUTE, json={**body, "confirmed": False}).status_code == 422
    assert c.post(ROUTE, json={**body, "account": "paper"}).status_code == 409
    assert c.post(ROUTE, json={**body, "rows": [SELL, {**BUY, "fee": "1"}]}).status_code == 409
    who.user_id = "b"
    assert c.post(ROUTE, json=body).status_code == 409
    who.user_id = "a"
    result = c.post(ROUTE, json=body).json()
    fills = result["journal"]["fills"]
    assert [f["source_row"] for f in fills] == [2, 1]
    assert fills[0]["at"] == "2025-02-12T09:35:06"
    assert all(f["batch"] == result["batch"] and "reference_hash" not in f for f in fills)
    assert c.post(ROUTE, json=body).status_code == 409
    assert not preview(c, revision=2, **req)["receipt"]
    undo = {"revision": 2, "undo_batch": result["batch"]}
    back = preview(c, **undo)
    assert back["after"]["count"] == 0 and back["after"]["cost"] == 0
    who.user_id = "b"
    assert c.post(ROUTE, json={**BASE, "undo_batch": result["batch"]}).status_code == 409
    who.user_id = "a"
    result = c.post(ROUTE, json=commit(undo, back["receipt"])).json()
    assert result["journal"]["revision"] == 4 and not result["journal"]["positions"]
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_trade_journal") == 4
    stamps = db.fetchone_dict(
        "SELECT min(recorded_at) AS first_at, max(recorded_at) AS last_at FROM user_trade_journal"
    )
    assert before <= stamps["first_at"] <= stamps["last_at"] <= datetime.now(UTC).replace(tzinfo=None)
    assert db.fetch_scalar("SELECT COUNT(*) FROM audit_logs WHERE action LIKE 'trade_import%'") == 2
    assert preview(c, revision=4, **req)["receipt"]


def test_missing_invalid_and_duplicate_entries_are_not_filled(desk):
    c, who, db = desk
    bad = [
        {"code": "2"},
        {"code": "000002.SH"},
        {"fee": "-1"},
        {"name": "其他"},
        {"at": "20250212"},
        {"at": "2999-02-12 13:45"},
        {"quantity": "1.5"},
        {"side": "转入"},
        {"quantity": ""},
        {"price": ""},
        {"at": "2025-02-31 09:31"},
        {"price": "1e2"},
        {"price": "12,50"},
    ]
    rows = [BUY, BUY, {**BUY, "reference": "", "fee": "0"}, *[{**BUY, **v} for v in bad]]
    check = preview(c, rows=rows)
    assert not check["receipt"] and check["after"] is None
    assert all(row["issues"] for row in check["lines"][1:])
    assert preview(c, rows=rows, skip=list(range(2, len(rows) + 1)))["count"] == 1
    assert preview(c, rows=[BUY, {**BUY, "reference": "另一笔"}])["count"] == 2
    assert not preview(c, rows=[SELL])["receipt"]
    assert c.post(ROUTE, json={**BASE, "rows": [BUY] * 201}).status_code == 422
    assert c.post(ROUTE, json={**BASE, "rows": [BUY], "user_id": "b"}).status_code == 422
    who.user_id = "user-demo-trader"
    assert c.post(ROUTE, json={**BASE, "rows": [BUY]}).status_code == 403
    assert not db.fetch_scalar("SELECT COUNT(*) FROM user_trade_journal")


def test_cannot_reverse_if_an_unrelated_sale_depends_on_import(desk):
    c, _, db = desk
    plan = preview(c, rows=[BUY])
    batch = c.post(ROUTE, json=commit({"rows": [BUY]}, plan["receipt"])).json()["batch"]
    stock = {
        "symbol": "000002.SZ",
        "name": "样本",
        "kind": "fill",
        "at": "2025-02-12T14:10",
        "side": "sell",
        "quantity": 100,
        "price": 12,
    }
    assert (
        c.post("/user/trades", json={"account": "actual", "revision": 1, "event": stock}).status_code == 200
    )
    problem = preview(c, revision=2, undo_batch=batch)
    assert "超过当时持股" in problem["problem"] and not problem["receipt"]
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_trade_journal") == 2


def test_atomic_batch_loses_race_with_single_trade_without_any_partial_commit(desk):
    _, who, db = desk
    db.execute("INSERT INTO user_trade_journal(user_id, account,seq,payload) VALUES ('a','actual',1,'{}')")
    req = trade_imports.ImportRequest(**BASE, rows=[BUY, BUY])
    with pytest.raises(HTTPException) as conflict:
        trade_imports._append(db, who.user_id, req, [{"kind": "fill"}, {"kind": "fill"}])
    assert conflict.value.status_code == 409
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_trade_journal") == 1


def test_historical_comparison_is_read_only_and_time_bounded(desk):
    c, who, db = desk
    for day, close, volume, factor in [
        ("2025-02-11", 9, 10, 1),
        ("2025-02-12", 10, 30, 1),
        ("2025-02-13", 11, 0, 1),
        ("2025-02-14", 12, 15, 2),
        ("2025-02-17", 11, 10, 1),
        ("2099-02-12", 13, 100, 1),
    ]:
        db.execute(
            """INSERT INTO screener_daily_snapshot
               (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,adj_factor)
               VALUES (?,'000002.SZ','样本',10,14,8,?,9,0,?,?)""",
            [day, close, volume, factor],
        )
    db.execute("""INSERT INTO index_benchmark_daily (trade_date,symbol,close)
        VALUES ('2025-02-12','000300.SH',3000),('2025-02-17','000300.SH',3300)""")
    req = {"rows": [{**BUY, "fee": "1"}, {**SELL, "at": "2025-02-17 14:00", "quantity": "1000"}]}
    t = preview(c, **req)
    assert c.post(ROUTE, json=commit(req, t["receipt"])).status_code == 200
    path = "/user/trades/1/comparison?account=actual&revision=2"
    before = db.fetch_scalar("SELECT COUNT(*) FROM audit_logs")
    result = c.get(path).json()
    assert result["previous"] == {"day": "2025-02-11", "close": 9}
    assert result["cycle"]["low"]["value"] == -251
    assert result["cycle"]["observations"] == 1
    same, suspended, adjusted, sold = result["alternatives"]
    assert not same["issue"] and suspended["issue"] and adjusted["issue"]
    assert "持股不足" in sold["issue"] and sold["benchmark"] == 10
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_trade_journal") == 2
    assert db.fetch_scalar("SELECT COUNT(*) FROM audit_logs") == before
    who.user_id = "b"
    assert c.get(path).status_code == 409
    assert c.get(path.replace("revision=2", "revision=0")).status_code == 404


def test_calendar_gaps_holiday_prices_and_incomplete_closes(desk, monkeypatch):
    from app.domains.market import sessions

    c, _, db = desk
    for day, price, factor in [
        ("2025-04-01", 10, 1),
        ("2025-04-02", 10, 1),
        ("2025-04-04", 6, 3),  # market holiday
        ("2025-04-07", 11, 1),
        ("2025-04-08", 13, 1),
    ]:
        db.execute(
            """INSERT INTO screener_daily_snapshot
          (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,adj_factor)
          VALUES (?,'000002.SZ','样本',10,14,5,?,9,0,30,?)""",
            [day, price, factor],
        )
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2025, 4, 8, 15, 2, tzinfo=sessions.CN))
    req = {"rows": [{**BUY, "at": "2025-04-02 09:40", "fee": "1"}]}
    receipt = preview(c, **req)["receipt"]
    assert c.post(ROUTE, json=commit(req, receipt)).status_code == 200
    holding = c.get("/user/trades?account=actual&book_id=main").json()
    assert holding["positions"][0]["factor_day"] is None
    assert holding["as_of"] == "2025-04-07"
    result = c.get("/user/trades/1/comparison?account=actual&revision=1").json()
    rows = result["alternatives"]
    assert [r["day"] for r in rows] == ["2025-04-02", "2025-04-03", "2025-04-07"]
    assert rows[1]["issue"] == "缺少收盘价" and rows[1]["close"] is None
    assert result["cycle"]["observations"] == 2 and result["cycle"]["missing"] == 1
    assert result["through"] == "2025-04-07"
