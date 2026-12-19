"""Reproduce cross-window changes with the same two-store fixture as the desk routes."""

import json
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.domains.auction import hot_cache
from app.domains.market import marks
from app.domains.market.marks import verified_marks
from app.domains.membership import entitlement
from app.domains.review.today_desk_quotes import trigger
from app.domains.trading_agent import sync_service as sync
from app.storage.duckdb_client import get_db
from tests.test_today_plan_desk import DAY, PATH, PLAN, A, B, C, add, save_formal, seed_book
from tests.test_today_plan_desk import desk as desk


def item(c, sym=A):
    return next(row for row in c.get(PATH).json()["items"] if row["symbol"] == sym)


def candidate(c, pick_id="old", day=3):
    db = c.app.dependency_overrides[get_db]()
    now = datetime.now(UTC).replace(tzinfo=None)
    pick = dict(
        pick_id=pick_id,
        run_id="run" + pick_id,
        symbol=A,
        strike_low=10,
        strike_high=11,
        stop_price=9,
        target_price=13,
        conviction_summary="候选",
    )
    td = date(2026, 12, day)
    with db.oltp_transaction() as tx:
        assert sync._pending(tx, "member", pick, td, now)
        sync._upsert_sync_log(tx, "member", td, pick["run_id"], pick_id, A, "RESEARCH_POOL", "ACTIVE", now)


def decide(c, pick_id, action="confirm"):
    return c.post(f"{PATH}/{A}/ai-decision", json={"decision": action, "pick_id": pick_id})


def patch(c, version, **body):
    return c.patch(f"{PATH}/{A}/levels", json={**body, "expected_version": version})


def test_auto_conversion_quota_atomic_retry_and_reactivation(desk, monkeypatch):
    c, db, *_ = desk
    candidate(c)
    monkeypatch.setattr(
        entitlement, "get_user_entitlement", lambda *_a, **_k: {"quotas": {"research_pool_monthly": 1}}
    )
    assert add(c, B).status_code == 200
    assert add(c, A, origin_tag="09:25竞价").status_code == 403
    assert item(c)["tier"] == "ai_pending"
    assert decide(c, "old", "dismiss").status_code == 200
    assert add(c, A).status_code == 403
    assert c.delete(f"{PATH}/{B}").status_code == 200
    assert add(c, C, A).status_code == 403
    assert not c.get(PATH).json()["items"]
    for _ in range(2):
        assert add(c, A, A.lower()).status_code == 200
    assert entitlement.get_monthly_research_pool_count(db, "member") == 1
    db.execute("UPDATE user_research_pool SET lifecycle_stage='EXITED'")
    assert add(c, A).status_code == 200  # already counted for this month


@pytest.mark.parametrize("stage", ["EXITED", "ELIMINATED"])
def test_late_edit_after_removal_restart_and_exit(desk, stage):
    c, db, *_ = desk
    assert add(c, A, note="备注").status_code == 200
    version = item(c)["watch_version"]
    assert c.delete(f"{PATH}/{A}").status_code == 200
    assert patch(c, version, note="旧备注").status_code == 409
    assert not c.get(PATH).json()["items"]
    assert add(c, A).status_code == 200
    assert patch(c, version, note="旧备注").status_code == 409
    version = item(c)["watch_version"]
    pool_id = db.fetch_scalar("SELECT pool_id FROM user_research_pool")
    db.execute("UPDATE user_research_pool SET lifecycle_stage=?,entry_price=10.4,exit_reason='止盈'", [stage])
    assert patch(c, version, note="旧备注").status_code == 409
    assert db.fetchall_tuples(
        "SELECT pool_id,lifecycle_stage,entry_price,exit_reason FROM user_research_pool"
    ) == [(pool_id, stage, 10.4, "止盈")]


def test_level_version_changed_and_same_value_noop(desk):
    c, db, *_ = desk
    seed_book(db)
    version = item(c)["watch_version"]
    db.execute("UPDATE user_risk_book SET revision=revision+1")
    assert patch(c, version, note="过期").status_code == 409
    version = item(c)["watch_version"]
    assert patch(c, version, note="观察").status_code == 200
    assert patch(c, version, note="过期").status_code == 409
    version = item(c)["watch_version"]
    assert patch(c, version, note="新备注").status_code == 200
    assert patch(c, version, high=21).status_code == 409
    stamp = db.fetch_scalar("SELECT stage_updated_at FROM user_research_pool")
    new = item(c)["watch_version"]
    assert patch(c, new, note="新备注").status_code == 200
    assert db.fetch_scalar("SELECT stage_updated_at FROM user_research_pool") == stamp
    assert item(c)["watch_version"] == new


@pytest.mark.parametrize("decision", ["confirm", "dismiss"])
def test_pick_generation_and_log(desk, decision):
    c, db, *_ = desk
    candidate(c)
    old = item(c)["ai_pick_id"]
    sync._cleanup_expired_auto_items(
        c.app.dependency_overrides[get_db](), "member", date(2026, 12, 4), watchlist=False
    )
    candidate(c, "new", 4)
    assert decide(c, old, decision).status_code == 409
    assert item(c)["ai_pick_id"] == "new" and item(c)["tier"] == "ai_pending"
    db.execute("UPDATE user_agent_sync_log SET status='ARCHIVED' WHERE pick_id='new'")
    assert decide(c, "new", decision).status_code == 409
    db.execute("UPDATE user_agent_sync_log SET status='ACTIVE' WHERE pick_id='new'")
    for _ in range(2):
        assert decide(c, "new", decision).status_code == 200
    assert decide(c, "new", "dismiss" if decision == "confirm" else "confirm").status_code == 409


def test_archive_confirmation_is_bound_to_the_full_set(desk):
    c, db, *_ = desk
    save_formal(c)
    assert item(c)["formal_revisions"] == [{"plan_id": PLAN, "revision": 1}]
    url = f"{PATH}/{A}?archive_formal=true&formal_revisions="
    for invalid in ("", "bad:1", PLAN + ":0", f"{PLAN}:1,{PLAN}:1"):
        assert c.delete(url + invalid).status_code == 422
    assert c.delete(url + PLAN + ":3").status_code == 409
    assert c.delete(url + PLAN + ":1").status_code == 200
    assert add(c, A).status_code == 200
    assert c.delete(url + PLAN + ":1").status_code == 200
    assert item(c)["tier"] == "watch"  # replay cannot remove a newly created observation
    event = dict(plan_id=PLAN, action="restore", revision=2, from_revision=1, confirmed=True)
    assert c.post("/user/plans", json={"event": event}).status_code == 200
    assert c.delete(url + PLAN + ":1").status_code == 409
    assert item(c)["book"]["revision"] == 3
    other = "b" * 32
    terms = item(c)["book"]["terms"]
    create = dict(plan_id=other, revision=0, action="save", confirmed=True, terms=terms)
    assert c.post("/user/plans", json={"event": create}).status_code == 200
    assert c.delete(url + PLAN + ":3").status_code == 409
    assert c.delete(url + f"{other}:1,{PLAN}:3").status_code == 200
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_plan_versions WHERE action='archive'") == 3


def test_expired_mark_never_reverts_to_auction(desk, monkeypatch):
    c, _, market, _, clock = desk
    now = clock.at
    assert add(c, A, low=10, high=10.2, stop=9.8, target=10.4).status_code == 200
    market.execute(
        """INSERT INTO daily_auction(trade_date,symbol,m_price,auc_pct_chg,auc_amt,auc_vol)
           VALUES (?, ?, 9.6,-4,1e8,1000)""",
        [DAY, A],
    )
    market.execute(
        """INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol)
           VALUES (?,?,'样本一',9.6,10.2,9.6,10.1,10,1,10000)""",
        [DAY, A],
    )
    marker = dict(trade_date=DAY, is_closed_final=False, ts=now.timestamp(), verified_symbols=[A])
    monkeypatch.setattr(marks, "verified_marks", verified_marks)
    monkeypatch.setattr(marks, "get_redis_runtime", lambda: SimpleNamespace(get_json=lambda _: marker))
    clock.at = now.replace(hour=9, minute=25)
    assert item(c)["trigger_position"] == "defense"
    clock.at = now + timedelta(seconds=180)
    assert item(c)["trigger_position"] == "inside"
    for clock.at in (now + timedelta(seconds=181), now.replace(hour=15, minute=5)):
        r = item(c)
        assert r["m_price"] == 9.6 and r["cur_price"] is None
        assert r["trigger_label"] == "待出价" and r["dist_to_trigger_pct"] is None


def test_hot_quote_has_own_timestamp_and_session(desk, monkeypatch):
    c, _, _, _, clock = desk
    assert add(c, A, stop=8, target=12).status_code == 200
    row = dict(
        symbol=A, m_price=10, auc_pct_chg=2, cur_price=7.5, quote_status="SNAPSHOT", quote_time="09:32"
    )
    hot = dict(trade_date=DAY, candidates=[row], bellwethers=[], recorded_at_utc="2026-12-04T01:25:20+00:00")
    monkeypatch.setattr(hot_cache, "load_hot_auction_matrix", lambda *_: hot)
    for stamp in ("09:32", None, "10:01", "2026-12-03T10:00:00+08:00"):
        row["quote_time"] = stamp
        assert item(c)["cur_price"] is None
    row["quote_time"] = "09:57:00"
    assert item(c)["trigger_position"] == "defense"
    clock.at += timedelta(seconds=1)
    assert item(c)["trigger_position"] == "waiting"
    clock.at = clock.at.replace(hour=15, minute=5)
    row["quote_status"] = "CLOSED"
    assert item(c)["cur_price"] == 7.5
    row["trade_date"] = "2026-12-03"
    assert item(c)["cur_price"] is None


def test_defense_target_only():
    assert trigger(dict(stop=8, target=12, cur_price=10))["trigger_label"] == "未触及防守或目标"


@pytest.mark.parametrize("pct", [0, 12.5])
def test_slot_weight_roundtrip(desk, pct):
    c, db, *_ = desk
    slot = dict(slot_idx=0, symbol=A, trig=10, stop=9, target=14, planned_pct=pct)
    db.execute(
        "INSERT INTO user_risk_book(user_id,slots_json,trade_logs_json) VALUES ('member',?,'[]')",
        [json.dumps([slot])],
    )
    for value in (pct, 20, None, 0):
        body = {"note": "观察"} if value == pct and item(c)["planned_pct"] == pct else {"planned_pct": value}
        assert patch(c, item(c)["watch_version"], **body).status_code == 200
        assert item(c)["planned_pct"] == value
        assert patch(c, item(c)["watch_version"], note="核对").status_code == 200
        assert item(c)["planned_pct"] == value


def test_unlinked_legacy_pick_refresh_cannot_reuse_a_previous_confirmation(desk):
    c, db, *_ = desk
    assert add(c, A).status_code == 200
    db.execute("UPDATE user_battle_plan_meta SET plan_status='AI_PENDING'")
    old = item(c)["ai_pick_id"]
    db.execute("UPDATE user_battle_plan_meta SET updated_at=updated_at + INTERVAL '1 day'")
    assert decide(c, old).status_code == 409
    current = item(c)["ai_pick_id"]
    assert current != old
    for _ in range(2):
        assert decide(c, current).status_code == 200
    db.execute("UPDATE user_battle_plan_meta SET plan_status='AI_ARCHIVED'")
    assert decide(c, current, "dismiss").status_code == 409


def test_settlement_requires_per_symbol_proof_and_complete_historical_receipts(desk, monkeypatch):
    from app.domains.screener.daily_batch import daily_batch, save_batch

    c, _, market, _, clock = desk
    assert add(c, A, B, low=10, high=10.2, stop=9.8).status_code == 200
    marker = {}
    monkeypatch.setattr(marks, "get_redis_runtime", lambda: SimpleNamespace(get_json=marker.get))
    key = f"pgc:screener:last_sync:{DAY}"
    close = clock.at.replace(hour=15, minute=5)
    tomorrow = close + timedelta(days=1)

    def publish(quotes, final=True):
        rows = [
            dict(trade_date=DAY, symbol=s, open=10, high=11, low=9, close=p, pre_close=10, amount=1e8, vol=5000)
            for s, p in quotes.items()
        ]
        batch = daily_batch(DAY, rows)
        stamp = clock.at.timestamp()
        receipt_id = save_batch(market, batch, started=stamp, received=stamp + 1, is_close=final)
        if batch.verified:
            marker[key] = dict(
                trade_date=DAY, is_closed_final=final, verified_symbols=[s.lower() for s in batch.verified],
                receipt_id=receipt_id, ts=stamp,
            )

    def read(at, expected_a, expected_b):
        clock.at = at
        rows = {r["symbol"]: r for r in c.get(PATH, params={"day": DAY}).json()["items"]}
        assert {s: r["cur_price"] for s, r in rows.items()} == {A: expected_a, B: expected_b}
        if expected_a is None:
            assert rows[A]["dist_to_trigger_pct"] is None and rows[A]["trigger_label"] == "待出价"

    clock.at = close.replace(hour=14, minute=48)
    publish({A: 9.31}, final=False)
    read(close, None, None)
    read(tomorrow, None, None)
    marker.clear()
    read(tomorrow, None, None)
    read(close, None, None)
    marker[key] = dict(trade_date="2026-12-03", is_closed_final=True, verified_symbols=[A])
    read(close, None, None)
    marker.clear()
    publish({})
    read(tomorrow, None, None)
    read(close, None, None)
    publish({B: 10.2})
    good = marker[key].copy()
    marker[key]["receipt_id"] = "not-yet-published"
    read(close, None, None)
    read(tomorrow, None, None)
    marker[key] = good
    read(close, None, 10.2)
    read(tomorrow, None, 10.2)
    marker.clear()
    read(tomorrow, None, None)
    market.execute(
        """INSERT INTO daily_quotes(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,
                                    turnover_yi,vol_mult_5d,ma5,ma10,ma20,boll_up,boll_low)
           VALUES (?,?,'样本',10,12,9,11,10,10,1,1,10,10,10,11,9)""",
        [DAY, A],
    )
    read(tomorrow, 11, None)
    read(close, 11, None)
    publish({A: 10.15, B: 10.1})
    read(close, 10.15, 10.1)
    marker.clear()
    read(close, 11, None)
    read(tomorrow, 10.15, 10.1)


@pytest.mark.parametrize("receipts", [False, True])
def test_backfill_or_close_only_is_eligible_without_intraday_writes(desk, monkeypatch, receipts):
    c, _, market, _, clock = desk
    assert add(c, A).status_code == 200
    market.execute(
        """INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
           VALUES (?,?,'样本',10,12,9,11,10,10)""", [DAY, A]
    )
    if receipts:
        market.execute(
            """INSERT INTO market_feed_receipts VALUES ('final',?,now(),now(),TRUE,1,1,0,0,0,'[]')""", [DAY]
        )
    clock.at += timedelta(days=1)
    marker = {}
    monkeypatch.setattr(marks, "get_redis_runtime", lambda: SimpleNamespace(get_json=lambda _: marker))
    assert item(c)["cur_price"] == 11
    marker.update(trade_date=DAY, is_closed_final=False, verified_symbols=[A])
    assert item(c)["cur_price"] is None
    marker.update(is_closed_final=True, verified_symbols=[])
    assert item(c)["cur_price"] is None


def fractional_slot(c, db):
    slot = dict(slot_idx=0, symbol=A, trig=10, stop=9, target=14, planned_pct=12.5)
    db.execute(
        "INSERT INTO user_risk_book(user_id,slots_json,trade_logs_json) VALUES ('member',?,'[]')",
        [json.dumps([slot])],
    )
    assert patch(c, item(c)["watch_version"], note="先看量").status_code == 200


def saved_summary(db):
    return json.loads(db.fetch_scalar("SELECT ai_summary_json FROM user_research_pool WHERE symbol=?", [A]))


@pytest.mark.parametrize("new_pct", [20, 0])
def test_pool_allocation_wins_and_later_desk_notes_preserve_it(desk, new_pct):
    from app.routes.screener import router

    c, db, _, who, _ = desk
    who.role = "admin"
    c.app.include_router(router)
    fractional_slot(c, db)
    old = item(c)["watch_version"]
    first = c.get("/research-pool").json()[0]
    assert first["planned_pct"] == item(c)["planned_pct"] == saved_summary(db)["desk_planned_pct"] == 12.5

    def check():
        assert db.fetch_scalar("SELECT planned_pct FROM user_battle_plan_meta") == new_pct
        assert item(c)["planned_pct"] == c.get("/research-pool").json()[0]["planned_pct"] == new_pct
        assert "desk_planned_pct" not in saved_summary(db)

    body = dict(planned_pct=new_pct, version=first["version"])
    assert c.patch(f"/research-pool/{A}/meta", json=body).status_code == 200
    check()
    assert item(c)["note"] == "先看量"
    assert patch(c, old, note="过期").status_code == 409
    assert patch(c, item(c)["watch_version"], note="仅修改备注").status_code == 200
    assert add(c, A, origin_tag="选股雷达").status_code == 200
    check()
    assert patch(c, item(c)["watch_version"], planned_pct=None).status_code == 200
    assert patch(c, item(c)["watch_version"], note="清空后再改备注").status_code == 200
    assert "desk_planned_pct" not in saved_summary(db)
    assert item(c)["planned_pct"] is db.fetch_scalar("SELECT planned_pct FROM user_battle_plan_meta") is None


@pytest.mark.parametrize("new_pct", [None, 0, 20])
def test_desk_explicit_allocation_removes_fraction_even_if_metadata_already_matches(desk, new_pct):
    c, db, *_ = desk
    fractional_slot(c, db)
    if new_pct is not None:
        db.execute("UPDATE user_battle_plan_meta SET planned_pct=?", [new_pct])
        assert item(c)["planned_pct"] == new_pct
    assert patch(c, item(c)["watch_version"], planned_pct=new_pct).status_code == 200
    assert "desk_planned_pct" not in saved_summary(db)
    assert patch(c, item(c)["watch_version"], note="继续观察").status_code == 200
    assert item(c)["planned_pct"] == new_pct


def test_pool_reanalysis_keeps_fraction_until_explicit_change(desk):
    from app.services.research_pool_service import add_and_analyze_pool

    c, db, *_ = desk
    fractional_slot(c, db)
    store = c.app.dependency_overrides[get_db]()
    assert add_and_analyze_pool(store, "member", [A])[0]["planned_pct"] == 12.5
    assert add_and_analyze_pool(store, "member", [A], planned_pct=0)[0]["planned_pct"] == 0
    assert "desk_planned_pct" not in saved_summary(db)
    assert item(c)["planned_pct"] == 0


@pytest.mark.parametrize("state", ["EXITED", "ELIMINATED", "AI_ARCHIVED"])
@pytest.mark.parametrize("slot", [True, False])
def test_independent_list_requires_explicit_rejoin_before_editing(desk, state, slot):
    c, db, *_ = desk
    db.execute(
        """INSERT INTO user_risk_book(user_id,sop_picks_json,slots_json,trade_logs_json)
           VALUES ('member',?,?,'[]')""",
        ["[]" if slot else json.dumps([A]), json.dumps([{"symbol": A, "trig": 10}]) if slot else "[]"],
    )
    version = item(c)["watch_version"]
    assert version and item(c)["needs_rejoin"] is False
    if state == "AI_ARCHIVED":
        candidate(c)
        assert decide(c, "old", "dismiss").status_code == 200
    else:
        assert add(c, A).status_code == 200
        db.execute("UPDATE user_research_pool SET lifecycle_stage=?, exit_reason='已结案'", [state])
    retired = item(c)
    assert retired["tier"] == "watch" and retired["watch_version"] is None and retired["needs_rejoin"]
    assert retired["sources"] == ["核心计划" if slot else "复盘观察"]
    audit = db.fetchall_tuples("SELECT pool_id,lifecycle_stage,exit_reason FROM user_research_pool")
    assert patch(c, version, note="迟到请求").status_code == 409
    assert db.fetchall_tuples("SELECT pool_id,lifecycle_stage,exit_reason FROM user_research_pool") == audit
    assert add(c, A, origin_tag=retired["origin_label"]).status_code == 200
    fresh = item(c)
    assert fresh["needs_rejoin"] is False and fresh["watch_version"] and fresh["tier"] == "watch"
    assert patch(c, fresh["watch_version"], note="重新跟踪").status_code == 200
    assert saved_summary(db)["desk_note"] == item(c)["note"] == "重新跟踪"


def test_retired_pool_does_not_block_formal_plan_or_other_user(desk):
    c, db, _, who, _ = desk
    seed_book(db)
    assert add(c, A).status_code == 200
    db.execute("UPDATE user_research_pool SET lifecycle_stage='EXITED'")
    save_formal(c)
    assert item(c)["tier"] == "formal" and not item(c)["needs_rejoin"]
    who.user_id = "other"
    assert add(c, A).status_code == 200
    assert not item(c)["needs_rejoin"] and item(c)["watch_version"]


@pytest.mark.parametrize("invalid", [True, "12.5", float("nan"), float("inf")])
def test_allocation_requires_a_finite_numeric_fallback(invalid):
    from app.domains.screener.pool_defense import planned_allocation

    summary = {"desk_planned_pct": invalid}
    assert planned_allocation({}, summary) is None
    assert planned_allocation({}, summary, 15) == 15
    assert planned_allocation({"planned_pct": 0}, summary, 15) == 0


def test_rejoining_ignored_independent_pick_honors_quota(desk, monkeypatch):
    c, db, *_ = desk
    seed_book(db)
    candidate(c)
    assert decide(c, "old", "dismiss").status_code == 200
    monkeypatch.setattr(
        entitlement, "get_user_entitlement", lambda *_a, **_k: {"quotas": {"research_pool_monthly": 1}}
    )
    assert add(c, B).status_code == 200
    assert add(c, A, origin_tag=item(c)["origin_label"]).status_code == 403
    assert item(c)["needs_rejoin"] and item(c)["watch_version"] is None
    assert db.fetch_scalar("SELECT plan_status FROM user_battle_plan_meta WHERE symbol=?", [A]) == "AI_ARCHIVED"
