"""No side effects before approval or on expiry, mismatched inputs and concurrent edits."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from app.domains.review import plan_versions
from app.domains.trading_agent import advisor_actions, advisor_context, proposal_policy, proposal_targets
from app.domains.trading_agent.proposal_service import list_user_proposals, resolve_proposal
from app.domains.trading_agent.tool_registry import create_validated_proposal
from tests.test_advisor_observations import STOCK, chart
from tests.test_shared_market_cycle import DAY
from tests.test_shared_market_cycle import db as db

GATE = {
    "trade_date": DAY, "position_cap_pct": 20, "single_pos_cap_pct": 4,
    "market_known": True, "allow_new_buy": True, "emotion_stage": "启动",
}
OWNER = "member-one"
RULE = "MONITOR_RULE_CREATE"
PLAN = "BATTLE_PLAN_UPSERT"
SLOT = "RISK_BOOK_PLAN"


@pytest.fixture
def desk(db, monkeypatch):
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES (?, '600410', '样本甲')", [STOCK])
    monkeypatch.setattr(proposal_policy, "get_universal_kline", lambda *a, **kw: chart())
    return db


def suggest(db, kind=PLAN, payload=None, owner=OWNER, **gates):
    return create_validated_proposal(
        db, user_id=owner, run_id="run-id", proposal_type=kind, symbol=STOCK, title="新建议",
        rationale="仅核对走势", payload=payload or {}, market_gate={**GATE, **gates},
    )


def apply(db, prop, decision="ACCEPT", owner=OWNER, **edits):
    return resolve_proposal(
        db, user_id=owner, proposal_id=prop["proposal_id"], decision=decision,
        payload_override=edits or None, role="admin" if owner == "member-admin" else "trader",
    )


@pytest.mark.parametrize("message", [
    "请分析计划风险", "不要帮我创建止损提醒", "如何设置提醒", "不需要计划", "帮我分析止损位",
    "甲说“帮我生成计划”", "如果跌到10元，是不是要提醒我？", "提醒我复盘要注意什么",
    "帮我生成计划并直接写入", "如果跌到10元再涨到11元提醒我",
])
def test_discussing_an_action_is_not_consent(message):
    assert advisor_actions.request(message, STOCK, {"name": "样本甲"}) is None
    assert not any(t.startswith("propose") for t in advisor_actions.READERS)
    assert "get_user_portfolio_and_plan" not in advisor_actions.READERS


def test_explicit_scoped_instructions_keep_user_values(desk):
    stock = {"name": "样本甲", "symbol": STOCK, "as_of": DAY, "quote_available": True, "ma10": 16.5}
    for message, rule, threshold in [
        ("若无", "", 0),
        ("如果样本甲跌破 12.50 元，提醒我", "PRICE_BELOW", 12.5),
        ("600410 涨幅超过 3% 提醒我", "PCT_SURGE", 3),
        ("帮我设置量比达到 2 倍提醒", "VOL_SPIKE", 2),
        ("股价突破 18.4 提醒我", "PRICE_ABOVE", 18.4),
        ("生成止损提醒", "STOP_LOSS", 15.84),
    ]:
        prop, note = advisor_actions.prepare(desk, OWNER, "one", message, STOCK, stock, GATE)
        if not rule:
            assert not prop and not note
            continue
        assert prop["payload"]["rule_type"] == rule
        assert prop["payload"]["threshold"] == threshold
    for message, kind in [("生成独立预案", PLAN), ("请帮我生成五格计划", SLOT)]:
        prop, note = advisor_actions.prepare(desk, OWNER, "one", message, STOCK, stock, GATE)
        assert prop and prop["proposal_type"] == kind and note
    assert desk.fetch_scalar("SELECT COUNT(*) FROM monitor_rules") == 0
    assert desk.fetch_scalar("SELECT COUNT(*) FROM user_plan_versions") == 0
    assert desk.fetch_scalar("SELECT COUNT(*) FROM user_risk_book") == 0


def test_single_and_total_constraints_remain_binding(desk, monkeypatch):
    for gate in ({"position_cap_pct": 0}, {"single_pos_cap_pct": 0}, {"market_known": False},
                 {"allow_new_buy": False}, {"hard_vetoes":["依据不足"]}, {"single_pos_cap_pct": None}):
        assert suggest(desk, **gate)["blocked"]
    for kind in (PLAN, SLOT):
        for value in (0, -2, float("inf"), True):
            assert suggest(desk, kind, {"planned_pct": value})["blocked"]
        prop = suggest(desk, kind, {"planned_pct": 9}, position_cap_pct=2.5)
        assert prop["payload"]["planned_pct"] == prop["risk_check"]["single_pos_cap_pct"] == 2.5
        assert prop["payload"]["basis"] and prop["payload"]["as_of"] == DAY
        assert prop["payload"]["method"] and prop["expires_at"]
    assert suggest(desk, owner="user-demo-trader")["blocked"]
    assert suggest(desk, kind="UNKNOWN")["blocked"]
    assert suggest(desk, payload={"symbol":"600519.SH"})["blocked"]
    monkeypatch.setattr(proposal_policy, "get_universal_kline", lambda *a, **kw: chart(8))
    assert suggest(desk)["blocked"]
    assert suggest(desk, RULE, {"rule_type":"PRICE_ABOVE","threshold":23})["status"] == "PENDING"


def test_expiry_is_checked_even_without_listing_and_other_members_are_untouched(desk):
    old = suggest(desk)
    suggest(desk, owner="else")
    desk.execute("UPDATE agent_proposals SET expires_at=?", [datetime.now(UTC).replace(tzinfo=None)-timedelta(seconds=1)])
    with pytest.raises(HTTPException) as exc:
        apply(desk, old)
    assert exc.value.status_code == 409
    assert list_user_proposals(desk, OWNER, status="EXPIRED")[0]["proposal_id"] == old["proposal_id"]
    assert not list_user_proposals(desk, OWNER, status="PENDING")
    assert desk.fetch_scalar("SELECT COUNT(*) FROM agent_proposals WHERE status='PENDING'") == 2
    assert desk.fetch_scalar("SELECT COUNT(*) FROM user_plan_versions") == 0


def test_edits_cannot_change_identity_or_widen_limits(desk):
    prop = suggest(desk)
    for edits in ({"symbol":"600519.SH"}, {"as_of": DAY}, {"planned_pct":4.01}, {"stop_price":20},
                  {"strike_low":1}, {"target_price":0}, {"ref_price":1}, {"strike_high":float("nan")}):
        with pytest.raises(HTTPException):
            apply(desk, prop, "MODIFY_ACCEPT", **edits)
    with pytest.raises(HTTPException):
        apply(desk, prop, "UNKNOWN")
    with pytest.raises(HTTPException):
        apply(desk, prop, owner="member-admin")
    desk.execute("INSERT INTO user_trading_profiles(user_id,max_single_pos_pct) VALUES (?,2)", [OWNER])
    with pytest.raises(HTTPException):
        apply(desk, prop)
    change = apply(desk, prop, "MODIFY_ACCEPT", planned_pct=1.25)
    assert change["payload"]["planned_pct"] == 1.25 and change["risk_check"]["original"]["planned_pct"] == 4
    plan, = plan_versions.list_versions(desk, OWNER)
    assert plan["id"] == change["target_ref_id"] and "1.25%" in plan["goal"]
    assert not plan_versions.list_versions(desk, "else")
    assert apply(desk, prop, "UNDO")["status"] == "REVERSED"
    assert not plan_versions.list_versions(desk, OWNER)
    assert plan_versions.list_versions(desk, OWNER, archived=True)[0]["id"] == plan["id"]


def test_confirmation_is_atomic_idempotent_and_preserves_manual_history(desk, monkeypatch):
    desk.execute("""INSERT INTO user_research_pool(pool_id,user_id,symbol,name,source_tag,strike_low,ai_summary_json)
                    VALUES ('kept',?,?,'样本甲','手工',5,'{}')""", [OWNER, STOCK])
    prop = suggest(desk)

    def resolve(_):
        try:
            return apply(desk, prop)["status"]
        except HTTPException as exc:
            return str(exc.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(resolve, range(2))) == ["409", "ACCEPTED"]
    plan, = plan_versions.list_versions(desk, OWNER)
    assert desk.fetch_scalar("SELECT strike_low FROM user_research_pool WHERE pool_id='kept'") == 5
    terms = {**plan["book"]["terms"], "goal":"手动调整"}
    plan_versions.commit_plan(desk, OWNER, plan_versions.ChangePlan.model_validate({"event":{
        "plan_id": plan["id"][5:], "revision":1, "action":"save", "terms":terms, "confirmed":True,
    }}))
    with pytest.raises(HTTPException) as exc:
        apply(desk, prop, "UNDO")
    assert exc.value.status_code == 409
    assert plan_versions.list_versions(desk, OWNER)[0]["goal"] == "手动调整"

    broken = suggest(desk)
    real_apply = proposal_targets.apply

    def after_insert(*args):
        real_apply(*args)
        raise RuntimeError("simulated rollback")

    monkeypatch.setattr(proposal_targets, "apply", after_insert)
    with pytest.raises(RuntimeError):
        apply(desk, broken)
    assert len(plan_versions.list_versions(desk, OWNER)) == 1
    assert list_user_proposals(desk, OWNER, status="PENDING")[0]["proposal_id"] == broken["proposal_id"]


def test_slot_deduplicates_checks_combined_total_and_preserves_subsequent_edits(desk):
    original = suggest(desk, SLOT)
    first = apply(desk, original)
    assert first["target_ref_id"] == "slot_0"
    assert desk.fetch_scalar("SELECT revision FROM user_risk_book") == 1
    with pytest.raises(HTTPException, match="已有该股票"):
        apply(desk, suggest(desk, SLOT))
    with pytest.raises(HTTPException, match="合计"):
        apply(desk, suggest(desk, SLOT, position_cap_pct=5))
    assert apply(desk, original, "UNDO")["status"] == "REVERSED"
    assert desk.fetch_scalar("SELECT revision FROM user_risk_book") == 2
    assert STOCK not in desk.fetch_scalar("SELECT slots_json FROM user_risk_book")
    assert STOCK not in desk.fetch_scalar("SELECT sop_picks_json FROM user_risk_book")
    newer = suggest(desk, SLOT)
    apply(desk, newer)
    desk.execute("UPDATE user_risk_book SET revision=revision+1")
    with pytest.raises(HTTPException, match="原记录已有变化"):
        apply(desk, newer, "UNDO")
    assert STOCK in desk.fetch_scalar("SELECT slots_json FROM user_risk_book")


def test_alert_enforces_type_and_value_reuses_duplicates_and_only_reverses_new_rules(desk):
    uid = "member-admin"
    payload = {"threshold":15.4,"rule_type":"PRICE_BELOW"}
    for change in ({"threshold":None},{"threshold":0},{"threshold":1e6},{"rule_type":"unsupported"}):
        assert suggest(desk, RULE, payload | change, uid)["blocked"]
    rules = [suggest(desk, RULE, payload, uid) for _ in range(3)]
    for change in ({"threshold":0},{"rule_type":"PCT_SURGE"},{"threshold":float("nan")}):
        with pytest.raises(HTTPException):
            apply(desk, rules[0], "MODIFY_ACCEPT", uid, **change)
    first, second = (apply(desk, p, owner=uid) for p in rules[:2])
    assert first["target_ref_id"] == second["target_ref_id"]
    assert second["risk_check"]["receipt"]["reused"]
    with pytest.raises(HTTPException):
        apply(desk, rules[1], "UNDO", uid)
    assert desk.fetch_scalar("SELECT count(*) FROM monitor_rules WHERE enabled") == 1
    apply(desk, rules[0], "UNDO", uid)
    assert desk.fetch_scalar("SELECT count(*) FROM monitor_rules WHERE enabled") == 0
    last = apply(desk, rules[2], "MODIFY_ACCEPT", uid, threshold=16)
    desk.execute("UPDATE monitor_rules SET threshold=17 WHERE rule_id=?", [last["target_ref_id"]])
    with pytest.raises(HTTPException):
        apply(desk, rules[2], "UNDO", uid)


def test_private_context_never_crosses_a_stock_or_owner(desk):
    def open_thread(session=None, owner=OWNER, symbol=STOCK):
        return advisor_context._get_or_create_session(
            desk, session_id=session, user_id=owner, symbol=symbol, title="研究",
        )
    session = open_thread()
    assert open_thread(session) == session
    assert len({session, open_thread(session,"other"), open_thread(session,symbol="600519.SH")}) == 3
