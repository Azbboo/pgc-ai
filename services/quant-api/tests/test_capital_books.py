"""Book scope, previews and reconciliation are tested with disposable private data only."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.us_options.marks import QuoteBook
from app.routes import capital, personal_trades
from app.storage.duckdb_client import DuckDBClient, get_db

CAP = "/user/capital"
US = "/user/us-trades"
CN = "/user/trades"
BUY = dict(
    kind="fill",
    symbol="600410.SH",
    name="样本",
    at="2024-01-10T09:35",
    side="buy",
    quantity=100,
    price=10,
    fee=0,
)
STOCK = dict(occ="", multiplier=1, side="long", quantity="100.5", price="100", fee="2")
OPTION = dict(
    occ="O:NVDA240119C00110000", multiplier=100, side="short", quantity="2", price="3", fee="1", iv_pct="36"
)
ENTRY = dict(
    kind="open",
    strategy="组合",
    symbol="NVDA",
    at="2024-01-10T10:20",
    event="测试",
    spot="100",
    legs=[STOCK, OPTION],
)
COVER = dict(leg=2, quantity="1", price="1", fee="1", iv_pct="31", outcome="trade")
EXIT = dict(kind="close", group=1, at="2024-01-11T11:00", spot="102", legs=[COVER])


@pytest.fixture
def desk():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES ('600410.SH','600410','样本')")
    app = FastAPI()
    app.include_router(capital.router)
    app.include_router(personal_trades.router)
    who = SimpleNamespace(user_id="u1")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: who
    with TestClient(app) as c:
        yield c, who, db
    db.close()


def book(c, market="CN_A", revision=0):
    req = dict(
        event=dict(kind="book", market=market, account_name="私人", portfolio="长线"), revision=revision
    )
    r = c.post(CAP, json=req)
    assert r.status_code == 200, r.text
    assert c.post(CAP, json=req).status_code == 409
    return r.json()["books"][-1]["book_id"]


def china(c, event=BUY, revision=0, key="main"):
    return c.post(CN, json=dict(account="actual", book_id=key, event=event, revision=revision))


def preview(event=ENTRY, revision=0, key="main"):
    return dict(book_id=key, event=event, revision=revision, action="preview")


def confirm(c, event=ENTRY, revision=0, key="main"):
    body = preview(event, revision, key)
    r = c.post(US, json=body)
    assert r.status_code == 200, r.text
    plan = r.json()
    assert not plan["committed"] and "no-store" in r.headers["cache-control"]
    return {**body, "receipt": plan["receipt"], "confirmed": True, "action": "commit"}


def apply(c, event=ENTRY, revision=0, key="main"):
    result = c.post(US, json=confirm(c, event, revision, key))
    assert result.status_code == 200, result.text
    return result.json()


def test_cn_scope_for_fills_void_daily_and_combined_basis(desk):
    c, who, _ = desk
    key = book(c)
    assert china(c).status_code == 200
    assert china(c, {**BUY, "side": "sell"}, 1, key).status_code == 400
    assert china(c, {**BUY, "price": 20}, 1, key).json()["cost"] == 2000
    assert china(c, dict(kind="void", seq=1), 2, key).status_code == 400
    assert (
        c.post(CN, json=dict(account="actual", revision=2, event=dict(kind="void", seq=2))).status_code == 400
    )
    r = china(c, {**BUY, "side": "sell", "price": 12, "at": "2024-01-12T10:00"}, 2)
    assert r.json()["realized"] == 200 and not r.json()["positions"]
    trail = CN + "/2/trail?account=actual&revision=3&book_id="
    assert c.get(trail + key).json()["holding_seq"] == 2
    assert c.get(trail + "main").status_code == 404
    assert c.get(CAP + "/summary").json()["currencies"][0]["closing_count"] == 1
    total = c.get(CN + "?account=actual").json()
    assert total["cost"] == 2000 and total["realized"] == 200 and total["positions"][0]["quantity"] == 100
    assert c.get(CN + "?account=paper&book_id=" + key).status_code == 404
    daily = dict(kind="daily", day="2024-01-12", complete=True, unplanned=False)
    assert china(c, daily, 3, key).json()["daily"]
    assert not c.get(CN + "?account=actual&book_id=main").json()["daily"]
    assert c.get(US + "?book_id=" + key).status_code == 404
    who.user_id = "u2"
    assert c.get(CN + "?account=actual&book_id=" + key).status_code == 404
    assert len(c.get(CAP).json()["books"]) == 2
    who.user_id = "user-demo-trader"
    for path in [US, CAP, CAP + "/summary"]:
        assert c.get(path).status_code == 403
    assert c.post(US, json=preview()).status_code == 403


def test_import_scope_undo_and_receipt(desk):
    c, _, _ = desk
    key = book(c)
    batch = dict(
        action="preview",
        revision=0,
        account="actual",
        book_id=key,
        rows=[dict(code="600410", at="2025/2/12 9:35:06", side="证券买入", quantity="100", price="10")],
    )
    receipt = c.post(CN + "/import", json=batch).json()["receipt"]
    write = {**batch, "confirmed": True, "receipt": receipt, "action": "commit"}
    assert c.post(CN + "/import", json={**write, "book_id": "main"}).status_code == 409
    saved = c.post(CN + "/import", json=write).json()
    assert saved["journal"]["book_id"] == key
    undo = {**batch, "book_id": "main", "rows": [], "undo_batch": saved["batch"], "revision": 1}
    assert c.post(CN + "/import", json=undo).status_code == 409
    assert not c.get(CN + "?account=actual&book_id=main").json()["fills"]


def test_isolation_and_revision(desk):
    c, who, db = desk
    db.execute("SET TimeZone='America/New_York'")
    before = datetime.now(UTC).replace(tzinfo=None)
    key = book(c, "US")
    body = confirm(c, key=key)
    assert not db.fetch_scalar("SELECT COUNT(*) FROM user_us_journal")
    assert c.post(US, json={**body, "book_id": "main"}).status_code == 409
    assert (
        c.post(US, json={**body, "event": {**ENTRY, "symbol": "NVDA", "strategy": "改"}}).status_code == 409
    )
    assert c.post(US, json=body).status_code == 200
    assert c.post(US, json=body).status_code == 409
    assert not db.fetch_scalar("SELECT COUNT(*) FROM us_option_positions")
    for table in ("user_capital_events", "user_us_journal"):
        assert (
            before
            <= db.fetch_scalar(f"SELECT recorded_at FROM {table}")
            <= datetime.now(UTC).replace(tzinfo=None)
        )
    assert not c.get(US).json()["groups"]
    who.user_id = "u2"
    assert c.get(US + "?book_id=" + key).status_code == 404
    assert c.post(US, json=body).status_code == 404
    assert not c.get(CAP + "/summary").json()["books"][1]["active"]


def test_multileg_repricing_partial_settlement_and_void(desk):
    c, _, _ = desk
    r = apply(c)
    assert r["open_count"] == 2 and r["settlement_count"] == 1 and r["unrealized"] is None
    assert r["groups"][0]["legs"][0]["mark"]["reason"]
    data = apply(c, EXIT, 1)
    leg = data["groups"][0]["legs"][1]
    assert data["realized"] == 198.50 and leg["remaining"] == 1
    assert c.get(CAP + "/summary").json()["currencies"][1]["closing_count"] == 1
    p = leg["exits"][0]["pnl"]
    assert p["time"] > 0 and p["direction"] < 0 and p["volatility"] > 0 and not p["gap"]
    assert sum(p[k] for k in ["time", "direction", "volatility", "residual", "fees"]) == pytest.approx(
        p["net"]
    )
    expired = {**COVER, "outcome": "expire", "price": "0", "iv_pct": None}
    stock = dict(leg=1, outcome="trade", price="105", quantity="100.5", fee="1")
    r = apply(c, {**EXIT, "at": "2024-01-19T16:30", "legs": [stock, expired]}, 2)
    assert r["realized"] == 996.50 and r["open_count"] == 0 and r["unrealized"] == 0
    note = dict(kind="review", group=1, result="mixed", note="如期", event_impact="事后复盘")
    assert apply(c, note, 3)["groups"][0]["reviews"][-1]["event_impact"] == "事后复盘"
    assert c.post(US, json=preview(dict(kind="void", target=1), 4)).status_code == 409
    assert apply(c, dict(kind="void", target=3), 4)["realized"] == 198.50
    assert c.post(US, json=preview(dict(kind="void", target=3), 5)).status_code == 409


def test_gaps_and_priced_legs(desk, monkeypatch):
    c, _, db = desk
    db.execute(
        "INSERT INTO us_universe_symbols(symbol,name_cn,sector,asset_class,enabled,sort_order) VALUES ('NVDA','样本','测试','EQUITY',true,1)"
    )
    monkeypatch.setattr(
        QuoteBook, "mark", lambda *args: dict(price=105, delayed=True, stamp="2024-01-11T11:00:00-05:00")
    )
    data = apply(c, {**ENTRY, "spot": None})
    assert data["marked_count"] == 1 and data["unrealized"] is None
    assert data["groups"][0]["legs"][0]["unrealized"] == 500.50
    p = apply(c, EXIT, 1)["groups"][0]["legs"][1]["exits"][0]["pnl"]
    assert p["residual"] == 200 and p["fees"] == -1.5 and p["direction"] is None and p["gap"]


def test_invalid_clocks_symbols_amounts_and_exits(desk):
    c, _, _ = desk
    for override in [
        {"at": "2023-03-12T02:30"},
        {"at": "2023-11-05T01:30"},
        {"symbol": "AAPL"},
        {"at": "2024-02-12T11:00"},
        {"at": "2099-01-01T10:00"},
        {"legs": [{**OPTION, "quantity": 0.5}]},
        {"legs": [{**OPTION, "occ": "O:"}]},
        {"legs": [{**STOCK, "fee": -1}]},
        {"legs": [{**OPTION, "price": "NaN"}]},
    ]:
        assert c.post(US, json=preview({**ENTRY, **override})).status_code == 422
    apply(c)
    for change in [
        {"legs": [COVER, COVER]},
        {"legs": [{**COVER, "quantity": 3}]},
        {"at": "2024-01-05T10:00"},
        {"legs": [{**COVER, "outcome": "exercise"}]},
        {"legs": [{**COVER, "outcome": "expire", "price": "0"}]},
        {"legs": [{**COVER, "quantity": 0.5}]},
        {"at": "2024-01-20T10:00"},
    ]:
        assert c.post(US, json=preview({**EXIT, **change}, 1)).status_code == 422


def test_currency_and_date_disclosure(desk):
    c, _, _ = desk
    assert china(c).status_code == 200
    apply(c)
    view = c.get(CAP + "/summary").json()
    assert view["converted"] is None
    assert [b["cost"] for b in view["currencies"]] == [1000, 10650]
    assert not any(b["closing_count"] for b in view["currencies"])
    fx = dict(kind="fx", cny_per_usd="7.10", source="手工", as_of="2024-01-19")
    for i, event in enumerate(
        [
            fx,
            *[
                dict(kind="equity", market=m, book_id="main", equity=20000, as_of="2024-01-10")
                for m in ["US", "CN_A"]
            ],
        ]
    ):
        assert c.post(CAP, json=dict(event=event, revision=i)).status_code == 200
    data = c.get(CAP + "/summary").json()
    assert data["converted"] == dict(cost=76615, realized=0, equity=None)
    c.post(CAP, json=dict(event={**fx, "as_of": "2024-01-10"}, revision=3))
    assert c.get(CAP + "/summary").json()["converted"]["equity"] == 162000
    assert c.post(CAP, json=dict(event={**fx, "cny_per_usd": None}, revision=4)).status_code == 200
    assert c.get(CAP + "/summary").json()["converted"] is None


def test_review_cites_only_an_earlier_marked_version_in_this_book(desk):
    c, _, _ = desk
    other = book(c)
    assert china(c).is_success
    assert china(c, dict(BUY, at="2024-01-12T09:34"), 1).is_success
    assert china(c, dict(BUY, at="2024-01-12T09:41"), 2, other).is_success
    original = dict(
        kind="review", seq=1, note="原始想法", discipline="adapted", mistake="timing", lesson="核对时间"
    )
    ref = {"seq": 1, "review_seq": 4}
    cite = dict(kind="review", seq=2, note="重新对照", discipline="", case_ref=ref)
    assert china(c, cite, 3).status_code == 409
    assert china(c, original, 3).is_success
    assert china(c, dict(cite, seq=1), 4).status_code == 409
    assert china(c, dict(cite, seq=3), 4, other).status_code == 409
    assert china(c, dict(cite, case_ref=dict(ref, review_seq=12)), 4).status_code == 409
    assert china(c, dict(cite, case_snapshot={"lesson": "未经核对"}), 4).status_code == 422
    assert c.post(CN, json=dict(account="paper", revision=0, event=cite)).status_code in (400, 409)
    saved = china(c, cite, 4).json()["fills"][-1]
    assert saved["case_snapshot"]["lesson"] == "核对时间"
    assert not {"price", "fee", "quantity", "case_ref"}.intersection(saved["case_snapshot"])
    assert china(c, dict(original, lesson="后来调整"), 5).is_success
    keep = china(c, dict(cite, note="补记经验"), 6).json()["fills"][-1]
    assert keep["case_snapshot"] == saved["case_snapshot"]
    replace = china(c, dict(cite, case_ref=dict(ref, review_seq=6)), 7).json()["fills"][-1]
    assert replace["case_snapshot"]["lesson"] == "后来调整"
    assert china(c, dict(kind="void", seq=1), 8).is_success
    cleared = china(c, dict(cite, case_ref=None), 9).json()["fills"][-1]
    assert cleared["case_ref"] is None and cleared["case_snapshot"] is None
    assert cleared["review_history"][0]["case_snapshot"]["lesson"] == "核对时间"
    assert china(c, cite, 10).status_code == 409


@pytest.mark.parametrize(
    "price,fee,expected",
    [("100", "0.01", -0.01), ("99.995", "0.01", -0.03), ("100.004", "0", 0.01)],
)
def test_partial_fills_reconcile_to_the_last_cent(desk, monkeypatch, price, fee, expected):
    c, _, db = desk
    db.execute(
        "INSERT INTO us_universe_symbols(symbol,name_cn,sector,asset_class,enabled,sort_order)"
        " VALUES ('NVDA','样本','测试','EQUITY',true,1)"
    )
    monkeypatch.setattr(QuoteBook, "mark", lambda *args: dict(price=price, stamp="2024-01-11T11:00:00-05:00"))
    opening = {**ENTRY, "legs": [{**STOCK, "quantity": "3", "fee": fee}]}
    apply(c, opening)
    close = {**EXIT, "legs": [dict(leg=1, outcome="trade", price=price, quantity="1", fee="0")]}
    for revision in (1, 2, 3):
        book = apply(c, close, revision)
        assert book["realized"] + book["unrealized"] == pytest.approx(expected)
    leg = book["groups"][0]["legs"][0]
    assert "_accrual" not in leg
    assert sum(item["pnl"]["fees"] for item in leg["exits"]) == pytest.approx(-float(fee))
    for item in leg["exits"]:
        pnl = item["pnl"]
        assert pnl["direction"] + pnl["fees"] + pnl["residual"] == pytest.approx(pnl["net"])
        assert "-0.0" not in [str(value) for value in pnl.values()]
    restored = apply(c, dict(kind="void", target=3), 4)
    assert restored["realized"] + restored["unrealized"] == pytest.approx(expected)
    assert apply(c, close, 5)["realized"] == expected
