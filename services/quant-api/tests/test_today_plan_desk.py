import json
from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_optional_user
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.auction import hot_cache
from app.domains.market import marks, sessions
from app.domains.monitor import quota_order
from app.domains.review.today_desk_quotes import trigger
from app.infra.oltp_store import DualLayerStorageClient
from app.routes.personal_trades import router
from app.storage.duckdb_client import DuckDBClient, get_db

PATH = "/plans/today-desk"
ADD = PATH + "/quick-add"
A, B, C, D = "600410.SH", "000001.SZ", "920001.BJ", "600011.SH"
DAY = "2026-12-04"
PLAN = "a" * 32


@pytest.fixture
def desk(monkeypatch):
    # Two independent memory stores catch attempts to query market and user data together.
    market = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    private = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    for sym in (A, B, C, D):
        market.execute(
            "INSERT INTO stock_directory(symbol,code,name,industry) VALUES (?,?,?,'软件')",
            [sym, sym[:6], "样本" + sym[:6]],
        )
    private.execute("""INSERT INTO users(user_id,username,display_name,password_hash,role) VALUES
                     ('member','trader','甲','','admin'),('other','buyer','乙','','admin')""")
    who = SimpleNamespace(user_id="member", must_change_password=False)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_optional_user] = lambda: who if who.user_id else None

    class Transaction:
        def __getattr__(self, key):
            return getattr(private, key)

        def fetchall_dicts(self, sql, params=None):
            return private.fetchall_dicts(sql.removesuffix(" FOR UPDATE"), params)

        def fetchone_dict(self, sql, params=None):
            return private.fetchone_dict(sql.removesuffix(" FOR UPDATE"), params)

        @contextmanager
        def oltp_transaction(self):
            with private.oltp_transaction():
                yield self

    storage = DualLayerStorageClient(market, Transaction())
    app.dependency_overrides[get_db] = lambda: storage
    clock = SimpleNamespace(at=datetime(2026, 12, 4, 10, tzinfo=sessions.CN))
    monkeypatch.setattr(sessions, "now_cn", lambda: clock.at)
    monkeypatch.setattr(hot_cache, "load_hot_auction_matrix", lambda *_: None)
    monkeypatch.setattr(marks, "verified_marks", lambda *_: {})
    with TestClient(app) as client:
        yield client, private, market, who, clock
    private.close()
    market.close()


def add(c, *symbols, **kwargs):
    return c.post(ADD, json={"symbols": list(symbols), **kwargs})


def edit(c, path, **changes):
    sym = path.split("/")[-2]
    row = next(r for r in c.get(PATH).json()["items"] if r["symbol"] == sym)
    return c.patch(path, json={"expected_version": row["watch_version"], **changes})


def save_formal(c):
    terms = {
        "symbol": A,
        "goal": "订单增长",
        "invalidation": "订单取消",
        "primary": 0,
        "scenarios": [
            {
                "label": "回踩",
                "low": 9,
                "high": 11,
                "stop": 8,
                "target": 12,
                "conditions": ["量能核对"],
                "response": "继续观察",
            }
        ],
    }
    event = {"plan_id": PLAN, "revision": 0, "action": "save", "confirmed": True, "terms": terms}
    assert c.post("/user/plans", json={"event": event}).status_code == 200


def seed_book(db):
    db.execute(
        """INSERT INTO user_risk_book(user_id,sop_picks_json,slots_json,trade_logs_json)
                  VALUES ('member',?,?,'[]')""",
        [json.dumps([A.lower(), B]), json.dumps([{"symbol": A, "trig": 20}, {"symbol": C, "trig": 8}])],
    )


def test_auth_scope_and_validation(desk):
    c, db, _, who, _ = desk
    for uid, expected in [("", 401), ("user-demo-trader", 403)]:
        who.user_id = uid
        for method, path, body in [
            ("get", PATH, None),
            ("post", ADD, {"symbols": [A]}),
            ("patch", PATH + "/" + A + "/levels", {"low": 9}),
            ("delete", PATH + "/" + A, None),
            ("post", PATH + "/" + A + "/ai-decision", {"decision": "confirm"}),
        ]:
            r = c.request(method, path, json=body)
            assert r.status_code == expected
            assert r.headers["cache-control"] == "private, no-store"
    who.user_id = "member"
    assert c.get(PATH + "?day=2026-12-05").status_code == 422
    for syms in ([], ["fake"], [A, "600999"], [A] * 21, ["600410.BJ"]):
        assert add(c, *syms).status_code == 422
    assert not db.fetch_scalar("SELECT count(*) FROM user_research_pool")
    result = add(c, "600410", A.lower(), "000001", "920001", note="看量能", origin_tag="auction_matrix")
    assert result.json()["symbols"] == [A, B, C]
    assert result.headers["cache-control"] == "private, no-store"
    who.user_id = "other"
    assert c.get(PATH).json()["items"] == []
    assert c.delete(PATH + "/" + A).status_code == 200
    who.user_id = "member"
    items = c.get(PATH).json()["items"]
    assert len(items) == 3 and all(i["note"] == "看量能" and i["origin_label"] == "09:25竞价" for i in items)


def test_sources_and_archive(desk, monkeypatch):
    c, db, _, _, _ = desk
    assert add(c, A, origin_tag="screener", low=7).status_code == 200
    seed_book(db)
    save_formal(c)
    monkeypatch.setattr(quota_order, "active_symbols", lambda *_: {A})
    data = c.get(PATH).json()
    a = data["items"][0]
    assert a["low"] == 9 and a["book"]["terms"]["goal"] == "订单增长"
    assert a["alerts_mounted"] and a["in_sop_picks"]
    assert set(a["sources"]) == {"正式条件单", "选股雷达", "复盘观察", "核心计划"}
    assert data["summary"] == dict(
        total=3, formal_count=1, watch_count=2, ai_pending_count=0, auction_ready_count=0, alert_count=1
    )
    r = edit(c, PATH + "/" + A + "/levels", low=8).json()
    assert r["formal_plan_id"] == "book:" + PLAN
    assert db.fetch_scalar("SELECT strike_low FROM user_research_pool") == 7
    assert c.delete(PATH + "/" + A).json()["has_formal_plan"]
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_plan_versions") == 1
    for table in ("user_research_pool", "user_battle_plan_meta"):
        assert db.fetch_scalar("SELECT COUNT(*) FROM " + table) == 0
    risk = db.fetchone_dict("SELECT * FROM user_risk_book")
    assert json.loads(risk["sop_picks_json"]) == [B] and risk["revision"] == 1
    assert json.loads(risk["slots_json"])[0]["symbol"] == ""
    assert c.delete(PATH + "/" + A + f"?archive_formal=true&formal_revisions={PLAN}:1").status_code == 200
    assert db.fetchall_tuples("SELECT revision, action FROM user_plan_versions ORDER BY revision") == [
        (1, "save"),
        (2, "archive"),
    ]
    assert {i["symbol"] for i in c.get(PATH).json()["items"]} == {B, C}


def test_edit_partial_levels(desk):
    c, db, *_ = desk
    seed_book(db)
    path = PATH + "/" + B + "/levels"
    for body in (
        {"low": 0},
        {"planned_pct": 101},
        {"high": 9, "low": 10},
        {"stop": 11, "low": 10},
        {"target": 8, "high": 10},
    ):
        assert edit(c, path, **body).status_code == 422
    assert (
        c.patch(
            path,
            content='{"expected_version":"bad","low":1e999}',
            headers={"content-type": "application/json"},
        ).status_code
        == 422
    )
    assert edit(c, path, low=9, high=10, stop=8, target=12, planned_pct=10, note="缩量").status_code == 200
    assert edit(c, path, low=7).status_code == 422
    assert edit(c, path, low=8.8, target=None).status_code == 200
    b = next(i for i in c.get(PATH).json()["items"] if i["symbol"] == B)
    assert (b["low"], b["high"], b["stop"], b["target"], b["planned_pct"], b["note"]) == (
        8.8,
        10,
        8,
        None,
        10,
        "缩量",
    )
    assert b["origin_label"] == "复盘观察" and b["added_at"]


def test_pending(desk):
    c, db, *_ = desk
    assert add(c, A, B, C, D, origin_tag="AI精选", note="原始观察", low=11).status_code == 200
    db.execute("UPDATE user_battle_plan_meta SET plan_status='AI_PENDING'")
    assert c.get(PATH).json()["summary"]["ai_pending_count"] == 4
    for s, decision in ((A, "confirm"), (B, "dismiss")):
        pick_id = next(r for r in c.get(PATH).json()["items"] if r["symbol"] == s)["ai_pick_id"]
        assert pick_id
        for _ in range(2):
            assert (
                c.post(
                    PATH + "/" + s + "/ai-decision", json={"decision": decision, "pick_id": pick_id}
                ).status_code
                == 200
            )
    assert B not in [i["symbol"] for i in c.get(PATH).json()["items"]]
    assert add(c, B, C).status_code == 200
    db.execute("UPDATE user_research_pool SET lifecycle_stage='EXITED' WHERE symbol=?", [D])
    data = c.get(PATH).json()
    assert data["summary"]["watch_count"] == 3
    assert all(i["note"] == "原始观察" and i["low"] == 11 for i in data["items"])


def test_hydration(desk, monkeypatch):
    c, db, market, _, clock = desk
    assert add(c, A, B, C, low=10, high=11, stop=9, target=12).status_code == 200
    hot = {
        "trade_date": DAY,
        "candidates": [
            dict(
                symbol=A,
                m_price=10,
                auc_pct_chg=2,
                auc_amt_yi=1.2,
                auc_vol_ratio=4,
                seal_state="strong",
                cur_price=10.5,
                quote_time="09:59:58",
                cur_pct_chg=7.1,
                quote_status="SNAPSHOT",
                after_auc_pct=5,
            )
        ],
        "bellwethers": [],
        "recorded_at_utc": "2026-12-04T01:25:15+00:00",
    }
    monkeypatch.setattr(hot_cache, "load_hot_auction_matrix", lambda *_: hot)
    check = Mock()
    monkeypatch.setattr(market, "check_published_snapshot", check)
    market.execute(
        """INSERT INTO daily_auction(trade_date,symbol,m_price,auc_pct_chg,auc_amt,auc_vol,auc_vol_ratio)
                      VALUES (?, ?, 9,-2,1e8,1000,3),(?,?,0,0,0,0,0)""",
        [DAY, B, DAY, C],
    )
    market.execute(
        "INSERT INTO daily_auction_fd_frames(trade_date,symbol,seal_state) VALUES (?,?,'weak')", [DAY, B]
    )
    market.execute(
        """INSERT INTO daily_auction_tick_features(trade_date,symbol,tick_count,tail_pattern)
                     VALUES (?,?,4,'SEVERE_DUMP')""",
        [DAY, B],
    )
    monkeypatch.setattr(marks, "verified_marks", lambda *_: {B: {"price": 8.1, "chg": -11}})
    data = c.get(PATH).json()
    check.assert_called_with(force=True)
    rows = {r["symbol"]: r for r in data["items"]}
    assert data["summary"]["auction_ready_count"] == 2
    assert rows[A]["trigger_position"] == "inside" and rows[A]["after_auc_pct"] == 5
    assert rows[B]["trigger_position"] == "defense" and rows[B]["dist_to_trigger_pct"] == -10
    assert rows[B]["tail_hard_block"] and rows[B]["seal_state"] == "weak" and rows[B]["auc_amt_yi"] == 1
    assert rows[C]["cur_price"] is rows[C]["m_price"] is None and rows[C]["trigger_position"] == "waiting"
    clock.at = clock.at.replace(hour=9, minute=24)
    assert all(i["m_price"] is i["cur_price"] is None for i in c.get(PATH).json()["items"])
    clock.at = clock.at.replace(hour=15, minute=5)
    market.execute(
        """INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
                     VALUES (?,?,'样本',10,12,9,12,10,20),(?,?,'样本',10,12,9,'NaN',10,0)""",
        [DAY, A, DAY, C],
    )
    proof = {}
    monkeypatch.setattr(marks, "get_redis_runtime", lambda: SimpleNamespace(get_json=lambda _: proof))
    rows = {r["symbol"]: r for r in c.get(PATH).json()["items"]}
    assert rows[A]["cur_price"] is None and rows[A]["trigger_label"] == "待出价"
    assert rows[A]["dist_to_trigger_pct"] is None
    proof.update(
        trade_date=DAY, is_closed_final=True, verified_symbols=[A, C], receipt_id="close", ts=clock.at.timestamp()
    )
    rows = {r["symbol"]: r for r in c.get(PATH).json()["items"]}
    assert rows[A]["cur_price"] is None and rows[A]["trigger_label"] == "待出价"
    assert rows[A]["dist_to_trigger_pct"] is None
    market.execute(
        """INSERT INTO market_feed_receipts VALUES ('close', ?, ?, ?, TRUE, 2, 2, 0, 0, 0, '[]')""",
        [DAY, clock.at, clock.at],
    )
    rows = {r["symbol"]: r for r in c.get(PATH).json()["items"]}
    assert rows[A]["trigger_position"] == "target" and rows[A]["after_auc_pct"] == 20
    assert rows[C]["cur_price"] is None


@pytest.mark.parametrize(
    "price,expected,distance",
    [
        (8, "defense", 0),
        (15, "target", 25),
        (11, "above", 10),
        (9, "below", -10),
        (10, "inside", 0),
        (0, "waiting", None),
    ],
)
def test_trigger(price, expected, distance):
    result = trigger(dict(low=10, high=10, stop=8, target=12, m_price=price), auction_only=True)
    assert result["trigger_position"] == expected and result["dist_to_trigger_pct"] == distance
    assert trigger(dict(cur_price=price, low=0, high=float("inf")))["trigger_position"] == (
        "unpriced" if price else "waiting"
    )


def test_slot_only_and_duplicate_import_keep_independent_defense(desk):
    c, db, *_ = desk
    slots = [{"slot_idx": 0, "symbol": A, "trig": 11, "planned_pct": 15.0, "stop": 9, "target": 13}]
    db.execute(
        "INSERT INTO user_risk_book(user_id,slots_json,trade_logs_json) VALUES ('member',?,'[]')",
        [json.dumps(slots)],
    )
    assert edit(c, PATH + "/" + A + "/levels", note="核对").status_code == 200
    db.execute("UPDATE user_research_pool SET stop_price=8, target_price=14 WHERE symbol=?", [A])
    assert add(c, A, origin_tag="09:25竞价").status_code == 200
    assert add(c, A, origin_tag="09:25竞价").status_code == 200
    saved = db.fetchone_dict("SELECT * FROM user_research_pool WHERE symbol=?", [A])
    assert (saved["stop_price"], saved["trailing_stop"], saved["target_price"], saved["tp1_price"]) == (
        8,
        9,
        14,
        13,
    )
    item = c.get(PATH).json()["items"][0]
    assert item["sources"] == ["核心计划", "09:25竞价"]
    assert item["planned_pct"] == 15 and item["note"] == "核对"


def test_note_and_reimport_do_not_reset_a_raised_trailing_stop(desk):
    c, db, *_ = desk
    assert add(c, A, low=10, high=11, stop=9, target=15, planned_pct=20).status_code == 200
    db.execute("UPDATE user_research_pool SET trailing_stop=12 WHERE symbol=?", [A])
    path = PATH + "/" + A + "/levels"
    assert edit(c, path, note="移动防守").status_code == 200
    assert add(c, A, origin_tag="选股雷达").status_code == 200
    assert edit(c, path, stop=11).status_code == 422
    row = c.get(PATH).json()["items"][0]
    assert (row["note"], row["stop"], row["planned_pct"]) == ("移动防守", 12, 20)
    assert db.fetch_scalar("SELECT stop_price FROM user_research_pool WHERE symbol=?", [A]) == 9


def test_weekend_uses_prior_session_and_dated_daily_fallback(desk):
    c, _, market, _, clock = desk
    clock.at = clock.at.replace(day=5)
    assert add(c, A, B).status_code == 200
    market.execute(
        """INSERT INTO daily_quotes(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,
                                    turnover_yi,vol_mult_5d,ma5,ma10,ma20,boll_up,boll_low)
           VALUES (?,?,'样本',10,12,9,11,10,10,1,1,10,10,10,11,9),
                  ('2026-12-03',?,'样本',10,12,9,10,10,0,1,1,10,10,10,11,9)""",
        [DAY, A, B],
    )
    data = c.get(PATH).json()
    assert data["trade_date"] == DAY and data["auction_phase"] == "AFTER_MARKET"
    assert {row["symbol"]: row["cur_price"] for row in data["items"]} == {A: 11, B: None}
