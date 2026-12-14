"""Member-specific research actions, deliberate consent and subsequent observation only."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from app.domains.screener.service import reanalyze_research_pool, transition_research_pool_item
from app.domains.trading_agent.member_actions import handle_pick_user_action, hidden_picks, observe_stock
from app.domains.trading_agent.profile_service import (
    get_trading_profile,
    profile_history,
    update_trading_profile,
)
from app.domains.trading_agent.proposal_service import resolve_proposal
from app.domains.trading_agent.service import get_review_ai_picks, get_stock_agent_verdict
from app.domains.trading_agent.sync_service import sync_s_grade_picks_for_user
from app.services.research_pool_service import list_research_pool, update_battle_plan_meta
from tests.test_shared_market_cycle import DAY, PRIOR
from tests.test_shared_market_cycle import db as db

STOCK = "600410.SH"
ME = "observer"
OTHER = "visitor"


@pytest.fixture
def desk(db):
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES (?, '600410', '样本甲')", [STOCK])
    for uid in (ME, OTHER):
        db.execute(
            """INSERT INTO users(user_id,username,display_name,password_hash,role,status)
               VALUES (?,?,?, 'disabled','trader','active')""",
            [uid, uid, uid],
        )
    return db


def consent(db, **overrides):
    return update_trading_profile(
        db,
        ME,
        {
            "auto_sync_enabled": True,
            "sync_research_pool": True,
            "sync_review_plan": True,
            "sync_confirmed": True,
            **overrides,
        },
    )


def seed(db, rid="one", day=PRIOR, *, owner="", kind="SCHEDULED_POSTMARKET", status="COMPLETED", early=False):
    now = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=int(early))
    db.execute(
        """INSERT INTO agent_runs(run_id,trade_date,run_kind,status,owner_user_id,finished_at)
           VALUES (?,?,?,?,?,?)""",
        [rid, day, kind, status, owner, now],
    )
    db.execute(
        """INSERT INTO intel_agent_picks(pick_id,run_id,trade_date,symbol,name,grade,conviction_summary,
           strike_low,strike_high,stop_price,target_price,auto_sync_eligible)
           VALUES (?,?,?,?,'样本甲','S','核对成交',10,11,9,14,TRUE)""",
        [rid, rid, day, STOCK],
    )


def sync(db, rid="one", day=PRIOR):
    return sync_s_grade_picks_for_user(db, user_id=ME, run_id=rid, trade_date=day)


def act(db, action, pid="one", owner=ME, **kw):
    return handle_pick_user_action(db, user_id=owner, pick_id=pid, action=action, **kw)


def test_old_default_does_not_authorize_and_edits_require_current_approval(desk):
    assert not get_trading_profile(desk, ME)["auto_sync_enabled"]
    assert not desk.fetch_scalar("SELECT COUNT(*) FROM user_trading_profiles")
    desk.execute("INSERT INTO user_trading_profiles(user_id,auto_sync_enabled) VALUES (?,TRUE)", [ME])
    assert not get_trading_profile(desk, ME)["auto_sync_enabled"]
    for args in (
        {"sync_confirmed": False},
        {"sync_watchlist": False, "sync_review_plan": False, "sync_research_pool": False},
    ):
        with pytest.raises(HTTPException) as exc:
            consent(desk, **args)
        assert exc.value.status_code == 422
    assert not profile_history(desk, ME)
    first = consent(desk, max_single_pos_pct=0)
    assert first["revision"] == 1 and first["max_single_pos_pct"] == 0
    with pytest.raises(HTTPException) as exc:
        consent(desk)
    assert exc.value.status_code == 409
    with pytest.raises(HTTPException) as exc:
        update_trading_profile(desk, ME, {"revision": 1, "watchlist_retention_days": 5})
    assert exc.value.status_code == 422
    next_one = update_trading_profile(desk, ME, {"revision": 1, "max_single_pos_pct": 3.25})
    assert next_one["max_single_pos_pct"] == 3.25 and next_one["authorized_at"] == first["authorized_at"]
    stop = update_trading_profile(desk, ME, {"revision": 2, "auto_sync_enabled": False})
    assert not stop["authorized_at"] and stop["revision"] == 3
    assert [x["revision"] for x in profile_history(desk, ME)] == [3, 2, 1]
    assert profile_history(desk, OTHER) == []
    seed(desk)
    assert sync(desk)["reason"] == "user_paused"


def test_only_new_completed_public_runs_and_valid_members_can_participate(desk):
    consent(desk)
    for idx, kw in enumerate(
        ({"owner": OTHER}, {"status": "FAILED"}, {"kind": "USER_MISSION"}, {"early": True})
    ):
        pid = str(idx)
        seed(desk, pid, **kw)
        assert sync(desk, pid)["reason"] == "not_authorized_run"
        if idx < 2:
            with pytest.raises(HTTPException) as exc:
                act(desk, "DISMISS", pid)
            assert exc.value.status_code == 404
    assert not desk.fetch_scalar("SELECT COUNT(*) FROM user_agent_sync_log")
    seed(desk)
    desk.execute("UPDATE users SET status='disabled' WHERE user_id=?", [ME])
    assert sync(desk)["skipped"]
    for who in (ME, "user-demo-trader", "", "inactive"):
        with pytest.raises(HTTPException) as exc:
            act(desk, "ADD_WATCHLIST", owner=who)
        assert exc.value.status_code == 403


def test_manual_groups_and_plans_are_not_rewritten_on_repeat_or_dismiss(desk, monkeypatch):
    from app.domains.screener.pool_analysis import _pending
    from app.services import research_pool_service

    monkeypatch.setattr(
        research_pool_service,
        "analyze_pool_stock",
        lambda db, sym, source_tag: _pending(
            {"quote": {}, "symbol": sym, "name": "样本甲"}, source_tag, "等待资料"
        ),
    )
    consent(desk)
    seed(desk)
    one = act(desk, "ADD_WATCHLIST", group_name="自己的分组")
    assert one["group_name"] == "自己的分组"
    assert act(desk, "ADD_WATCHLIST")["existing"]
    with pytest.raises(HTTPException):
        act(desk, "ADD_RESEARCH_POOL", planned_pct=15)
    new = act(desk, "ADD_RESEARCH_POOL")
    assert new["planned_pct"] == 0 and new["plan_status"] == "WATCH"
    update_battle_plan_meta(desk, ME, STOCK, plan_status="READY", planned_pct=13)
    assert observe_stock(desk, user_id=ME, symbol=STOCK, action="ADD_RESEARCH_POOL")["existing"]
    assert not sync(desk)["research_pool_synced"]
    with pytest.raises(HTTPException):
        act(desk, "CONFIRM_PENDING")
    act(desk, "DISMISS")
    assert desk.fetch_scalar("SELECT group_name FROM user_watchlists WHERE user_id=?", [ME]) == "自己的分组"
    plan = list_research_pool(desk, ME)[0]
    assert plan["planned_pct"] == 13 and plan["plan_status"] == "READY"


def test_pending_is_not_a_plan_and_confirmation_is_scoped_and_idempotent(desk):
    consent(desk)
    seed(desk)
    assert sync(desk)["research_pool_synced"] == 1
    assert sync(desk)["reason"] == "already_synced"
    item = reanalyze_research_pool(desk, ME)[0]
    assert item["plan_status"] == "AI_PENDING" and item["planned_pct"] == 0
    with pytest.raises(HTTPException):
        update_battle_plan_meta(desk, ME, STOCK, plan_status="READY")
    with pytest.raises(HTTPException):
        transition_research_pool_item(desk, ME, item["pool_id"], "CONFIRM_ENTRY", entry_price=10)
    with pytest.raises(HTTPException):
        act(desk, "CONFIRM_PENDING", owner=OTHER)
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda _: act(desk, "CONFIRM_PENDING"), range(2)))
    assert sum(bool(x.get("existing")) for x in answers) == 1
    keep = list_research_pool(desk, ME)[0]
    assert keep["plan_status"] == "WATCH" and keep["origin_type"] == "MANUAL" and keep["planned_pct"] == 0
    assert reanalyze_research_pool(desk, ME)[0]["agent_pick_id"] == keep["agent_pick_id"]
    logs = desk.fetchall_dicts("SELECT target_module,status FROM user_agent_sync_log WHERE user_id=?", [ME])
    assert {r["target_module"] for r in logs if r["status"] == "CONFIRMED"} == {"RESEARCH_POOL"}
    act(desk, "DISMISS")
    assert list_research_pool(desk, ME)[0]["plan_status"] == "WATCH"


def test_dismissal_only_affects_that_member_and_session_and_restore_does_not_save_again(desk):
    consent(desk)
    seed(desk)
    sync(desk)
    assert get_review_ai_picks(desk, user_id=ME)["items"][0]["synced"]
    seed(desk, "two", DAY)
    sync(desk, "two", DAY)
    with pytest.raises(HTTPException):
        act(desk, "CONFIRM_PENDING")
    act(desk, "DISMISS")
    assert list_research_pool(desk, ME)[0]["agent_pick_id"] == "two"
    assert desk.fetch_scalar("SELECT agent_pick_id FROM user_watchlists WHERE user_id=?", [ME]) == "two"
    assert not get_review_ai_picks(desk, user_id=ME, trade_date=PRIOR)["items"]
    assert get_review_ai_picks(desk, user_id=OTHER, trade_date=PRIOR)["items"]
    act(desk, "DISMISS", "two")
    assert list_research_pool(desk, ME) == []
    assert not get_stock_agent_verdict(desk, STOCK, user_id=ME)["has_verdict"]
    assert get_stock_agent_verdict(desk, STOCK, user_id=OTHER)["has_verdict"]
    assert {x["pick_id"] for x in hidden_picks(desk, ME)} == {"one", "two"}
    assert not hidden_picks(desk, OTHER)
    assert len(hidden_picks(desk, ME, offset=1)) == 1
    act(desk, "RESTORE", "two")
    assert [x["pick_id"] for x in hidden_picks(desk, ME)] == ["one"]
    assert get_stock_agent_verdict(desk, STOCK, user_id=ME)["has_verdict"]
    assert list_research_pool(desk, ME) == []
    assert not desk.fetch_scalar("SELECT COUNT(*) FROM user_watchlists WHERE user_id=?", [ME])


def test_expired_platform_suggestion_cannot_be_accepted_even_by_admin(desk):
    desk.execute(
        """INSERT INTO agent_proposals(proposal_id,run_id,proposal_type,title,status,expires_at)
           VALUES ('expired','old','STRATEGY_EVOLUTION','策略校验','PENDING',?)""",
        [datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)],
    )
    with pytest.raises(HTTPException) as exc:
        resolve_proposal(desk, proposal_id="expired", user_id="member-admin", role="admin", decision="ACCEPT")
    assert exc.value.status_code in (409, 410)


@pytest.fixture
def manual_pool(desk, monkeypatch):
    from app.domains.screener.pool_analysis import _pending
    from app.services import research_pool_service

    monkeypatch.setattr(
        research_pool_service,
        "analyze_pool_stock",
        lambda db, sym, source_tag: _pending(
            {"quote": {}, "symbol": sym, "name": "样本甲"}, source_tag, "等待资料"
        ),
    )
    consent(desk)
    seed(desk)
    return desk


def test_removal_checks_current_version_and_never_inherits_a_previous_allocation(manual_pool):
    from app.domains.screener.service import remove_research_pool_entry

    db = manual_pool
    act(db, "ADD_RESEARCH_POOL")
    first = list_research_pool(db, ME)[0]
    pid = first["pool_id"]
    updated = update_battle_plan_meta(
        db, ME, STOCK, plan_status="READY", planned_pct=12, expected=first["version"]
    )[0]
    for member, code in [(OTHER, 404), (ME, 409)]:
        with pytest.raises(HTTPException) as e:
            remove_research_pool_entry(db, member, pid, first["version"])
        assert e.value.status_code == code
    with pytest.raises(HTTPException):
        update_battle_plan_meta(db, ME, STOCK, planned_pct=0, expected=first["version"])
    assert list_research_pool(db, ME)[0]["planned_pct"] == 12
    assert remove_research_pool_entry(db, ME, pid, updated["version"]) == []
    assert not db.fetch_scalar("SELECT COUNT(*) FROM user_battle_plan_meta WHERE user_id=?", [ME])
    assert not act(db, "ADD_RESEARCH_POOL")["existing"]
    second = list_research_pool(db, ME)[0]
    assert second["pool_id"] != pid and second["planned_pct"] == 0
    update_battle_plan_meta(db, ME, STOCK, planned_pct=8)
    db.execute("DELETE FROM user_research_pool WHERE user_id=?", [ME])
    assert not act(db, "ADD_RESEARCH_POOL")["existing"]
    assert list_research_pool(db, ME)[0]["planned_pct"] == 0


def test_archived_unconfirmed_item_can_become_a_new_manual_observation(manual_pool, monkeypatch):
    from datetime import date

    from app.domains.screener.service import remove_research_pool_entry
    from app.domains.trading_agent.sync_service import _cleanup_expired_auto_items
    from app.services import research_pool_service as pools

    db = manual_pool
    sync(db)
    pending = list_research_pool(db, ME)[0]
    with pytest.raises(HTTPException):
        pools.add_and_analyze_pool(db, ME, [STOCK])
    with pytest.raises(HTTPException):
        remove_research_pool_entry(db, ME, pending["pool_id"])
    _cleanup_expired_auto_items(db, ME, date.fromisoformat(DAY))
    assert not list_research_pool(db, ME)
    with monkeypatch.context() as mp:

        def fail(*a, **kw):
            raise RuntimeError

        mp.setattr(pools, "analyze_pool_stock", fail)
        with pytest.raises(RuntimeError):
            pools.add_and_analyze_pool(db, ME, [STOCK])
    assert (
        db.fetch_scalar("SELECT plan_status FROM user_battle_plan_meta WHERE user_id=?", [ME])
        == "AI_ARCHIVED"
    )
    fresh = pools.add_and_analyze_pool(db, ME, [STOCK], planned_pct=0)[0]
    assert fresh["pool_id"] != pending["pool_id"]
    assert not fresh["agent_pick_id"] and fresh["plan_status"] == "WATCH" and fresh["planned_pct"] == 0


def test_defense_and_optional_alert_share_a_transaction(manual_pool, monkeypatch):
    from app.domains.monitor import service

    db = manual_pool
    act(db, "ADD_RESEARCH_POOL")
    item = list_research_pool(db, ME)[0]
    pid = item["pool_id"]
    args = {"entry_price": 12.5, "mount_defense_alert": True, "expected": item["version"]}
    with monkeypatch.context() as mp:

        def quota(*a, **kw):
            raise HTTPException(403, "盯盘规则已满")

        mp.setattr(service, "enforce_asset_cap", quota)
        with pytest.raises(HTTPException) as e:
            transition_research_pool_item(db, ME, pid, "CONFIRM_ENTRY", **args)
        assert e.value.status_code == 403
    before = list_research_pool(db, ME)[0]
    assert before["version"] == item["version"] and before["entry_price"] is None
    assert not before["alerts_mounted"] and before["plan_status"] == "WATCH"
    entered = transition_research_pool_item(db, ME, pid, "CONFIRM_ENTRY", **args)[0]
    assert entered["alerts_mounted"] and entered["entry_price"] == 12.5
    with pytest.raises(HTTPException):
        transition_research_pool_item(db, ME, pid, "CONFIRM_ENTRY", **args)
    with pytest.raises(HTTPException):
        transition_research_pool_item(db, ME, pid, "RESET_WATCH")
    transition_research_pool_item(db, ME, pid, "MARK_EXITED", expected=entered["version"])
    again = transition_research_pool_item(db, ME, pid, "RESET_WATCH")[0]
    assert again["entry_price"] is None and again["plan_status"] == "WATCH"
    assert again["watch_days"] == 0 and again["ai_summary"]["watch_started_on"]
    assert again["trailing_stop"] == again["tp1_price"] == 0
    assert not again["stop_price"] and "v3_action_hint" not in again["ai_summary"]
    assert again["alerts_mounted"]
    args["expected"] = again["version"]
    [existing] = service.list_monitor_rules(db, ME)
    rule_id = existing["rule_id"]
    service.toggle_user_monitor_rule(db, ME, rule_id, False)
    with pytest.raises(HTTPException) as e:
        transition_research_pool_item(db, ME, pid, "CONFIRM_ENTRY", **args)
    assert e.value.status_code == 409
    assert not service.list_monitor_rules(db, ME)[0]["enabled"]
    service.toggle_user_monitor_rule(db, ME, rule_id, True)
    restored = transition_research_pool_item(db, ME, pid, "CONFIRM_ENTRY", **args)[0]
    assert restored["entry_price"] == 12.5
    assert [r["rule_id"] for r in service.list_monitor_rules(db, ME)] == [rule_id]


def test_member_failure_does_not_stop_the_batch_or_mark_it_as_done(desk, monkeypatch):
    from app.domains.trading_agent import sync_service

    consent(desk)
    update_trading_profile(
        desk, OTHER, {"auto_sync_enabled": True, "sync_watchlist": True, "sync_confirmed": True}
    )
    seed(desk)
    sync_batch = sync_service.sync_active_users_after_postmarket
    run = sync_service._sync

    def fail_one(tx, uid, *a):
        result = run(tx, uid, *a)
        if uid == ME:
            raise RuntimeError
        return result

    with monkeypatch.context() as mp:
        mp.setattr(sync_service, "_sync", fail_one)
        batch = sync_batch(desk, run_id="one", trade_date=PRIOR)
    assert batch == {"active_users_checked": 2, "users_synced": 1, "users_failed": 1}
    assert not list_research_pool(desk, ME)
    assert sync_batch(desk, run_id="one", trade_date=PRIOR) == {
        "active_users_checked": 1,
        "users_synced": 1,
        "users_failed": 0,
    }
