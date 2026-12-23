"""Reject mismatched reference prices without inventing corrected performance."""

import pytest

from app.domains.trading_agent.ledger_memory_service import (
    extract_episodic_memories_from_settled,
    get_ledger_scorecard,
    invalidate_anomalous_ledger_entries,
    record_decision_ledger_entry,
    settle_pending_ledger_entries,
)
from app.engines.strategy_arena.feedback_bridge import load_evolution_feedback_context
from tests.test_opening_and_decisions import DAY, SYMBOL, quote
from tests.test_opening_and_decisions import sample as sample

T1 = "2026-12-07"


def decision(db, ref=10):
    return record_decision_ledger_entry(
        db, run_id="run", trade_date=DAY, symbol=SYMBOL, name="样本", action_verdict="BUY_PLAN", ref_price=ref
    )


@pytest.mark.parametrize("case", ["d0", "no_base", "high", "open", "close", "third"])
def test_invalid_reference_never_scores(sample, case):
    db, _ = sample
    if case not in ("no_base", "close", "third"):
        quote(db, DAY)
    quote(db, T1)
    if case == "high":
        db.execute("UPDATE screener_daily_snapshot SET high=12 WHERE trade_date=?", [T1])
    if case == "open":
        db.execute("UPDATE screener_daily_snapshot SET open=8 WHERE trade_date=?", [T1])
    if case == "close":
        # Without D0, this return is inconsistent with D1's own exchange change.
        quote(db, T1, 11.6, 10.9)
    if case == "third":
        quote(db, "2026-12-08", 16)
        quote(db, "2026-12-09", 23, 16)
    decision(db, 7 if case in {"d0", "no_base"} else 10)
    assert not settle_pending_ledger_entries(db)["settled_t1"]
    (row,) = db.fetchall_dicts("SELECT * FROM agent_decision_ledger")
    assert row["audit_status"] == "INVALID_REF" and row["verdict_outcome"] == "INVALID"
    assert row["audit_note"] and all(
        row[k] is None for k in ("t1_open_pct", "t1_high_pct", "t1_close_pct", "t3_close_pct")
    )
    assert (
        not settle_pending_ledger_entries(db)["checked"] and not get_ledger_scorecard(db)["total_decisions"]
    )


@pytest.mark.parametrize("with_base", [True, False])
def test_true_unrestricted_exchange_move_is_not_invalid_but_excluded_from_learning(sample, with_base):
    db, _ = sample
    if with_base:
        quote(db, DAY)
    quote(db, T1, 20)
    decision(db)
    assert settle_pending_ledger_entries(db)["settled_t1"] == 1
    assert db.fetch_scalar("SELECT t1_close_pct FROM agent_decision_ledger") == 100
    assert not get_ledger_scorecard(db)["attack_count"]
    assert not extract_episodic_memories_from_settled(db)["memories_created"]
    assert not invalidate_anomalous_ledger_entries(db)["decision_ids"]


def test_explicit_ledger_cleanup_preview_write_retry_and_isolation(sample):
    db, _ = sample
    quote(db, DAY)
    quote(db, T1, 11)
    quote(db, "2026-12-08", 11, 11)
    quote(db, "2026-12-09", 12, 11)
    targets = [decision(db, 8), decision(db), decision(db)]
    keep = decision(db)
    db.executemany(
        """UPDATE agent_decision_ledger SET audit_status='T3_DONE', t1_open_pct=0,
        t1_high_pct=1, t1_close_pct=?, t3_close_pct=? WHERE decision_id=?""",
        [(1, 0, targets[0]), (-12.1, 0, targets[1]), (10, 81, targets[2]), (10, 20, keep)],
    )
    db.executemany(
        "INSERT INTO agent_episodic_memories(memory_id,source_decision_id) VALUES (?,?)",
        [("m1", targets[0]), ("m2", targets[1]), ("keep", keep)],
    )
    expected = {"decision_ids": sorted(targets), "memory_ids": ["m1", "m2"]}
    assert invalidate_anomalous_ledger_entries(db, dry_run=True) == expected
    assert db.fetch_scalar("SELECT count(*) FROM agent_episodic_memories WHERE is_active") == 3
    assert invalidate_anomalous_ledger_entries(db) == expected
    assert (
        db.fetch_scalar("SELECT ref_price FROM agent_decision_ledger WHERE decision_id=?", [targets[0]]) == 8
    )
    assert (
        db.fetch_scalar("""SELECT count(*) FROM agent_decision_ledger WHERE audit_status='INVALID_REF'
        AND audit_note='历史演示参考价失真，已剔除计分' AND verdict_outcome='INVALID'
        AND t1_close_pct IS NULL AND t3_close_pct IS NULL AND t1_open_pct IS NULL AND t1_high_pct IS NULL""")
        == 3
    )
    assert db.fetchall_tuples("SELECT memory_id FROM agent_episodic_memories WHERE is_active") == [("keep",)]
    assert invalidate_anomalous_ledger_entries(db) == {"decision_ids": [], "memory_ids": []}


def test_late_invalid_third_day_without_base_retires_memory_created_at_first_settlement(sample):
    db, _ = sample
    quote(db, T1)
    target = decision(db)
    assert settle_pending_ledger_entries(db)["settled_t1"] == 1
    db.execute("INSERT INTO agent_episodic_memories(memory_id,source_decision_id) VALUES ('m',?)", [target])
    quote(db, "2026-12-08", 16)
    quote(db, "2026-12-09", 23, 16)
    assert not settle_pending_ledger_entries(db)["settled_t3"]
    assert db.fetch_scalar("SELECT audit_status FROM agent_decision_ledger") == "INVALID_REF"
    assert not db.fetch_scalar("SELECT is_active FROM agent_episodic_memories WHERE memory_id='m'")


def seed_entry(db, symbol, day, next_day, ref, low, high, close, following, previous=None):
    db.executemany(
        """INSERT INTO screener_daily_snapshot VALUES (?,?,'样本',?,?,?,?,?,0,100,10,1)""",
        [
            (
                day,
                symbol,
                min(high, max(ref, low)),
                high,
                low,
                close,
                round(close / 1.10, 2) if close > ref else close,
            ),
            (next_day, symbol, following, following, following, following, previous or close),
        ],
    )
    return record_decision_ledger_entry(
        db,
        run_id="run",
        trade_date=day,
        symbol=symbol,
        name="样本",
        action_verdict="BUY_PLAN",
        ref_price=ref,
    )


@pytest.mark.parametrize(
    "symbol,day,next_day,ref,low,high,close,following,expected",
    [
        ("002368.SZ", "2026-12-18", "2026-12-21", 13.33, 13.05, 14.32, 14.32, 15.75, 18.15),
        ("603119.SH", "2026-12-14", "2026-12-15", 53.30, 53.30, 56.24, 56.24, 61.86, 16.06),
        (SYMBOL, DAY, T1, 100, 94.52, 100, 94.52, 85.07, -14.93),
        (SYMBOL, DAY, T1, 100, 97, 100, 97, 87.91, -12.09),
        (SYMBOL, DAY, T1, 100, 100, 104, 104, 112.54, 12.54),
    ],
)
def test_entry_day_move_is_not_part_of_the_next_days_limit(
    sample,
    symbol,
    day,
    next_day,
    ref,
    low,
    high,
    close,
    following,
    expected,
):
    db, clock = sample
    clock.at = clock.at.replace(day=23)
    did = seed_entry(db, symbol, day, next_day, ref, low, high, close, following)
    assert settle_pending_ledger_entries(db)["settled_t1"] == 1
    assert db.fetchall_tuples("""SELECT audit_status,t1_open_pct,t1_high_pct,t1_close_pct
        FROM agent_decision_ledger""") == [("T1_DONE", expected, expected, expected)]
    assert extract_episodic_memories_from_settled(db)["memories_created"] == 1
    for dry_run in (True, False):
        assert invalidate_anomalous_ledger_entries(db, dry_run=dry_run) == {
            "decision_ids": [],
            "memory_ids": [],
        }
    assert db.fetch_scalar("SELECT is_active FROM agent_episodic_memories WHERE source_decision_id=?", [did])
    assert get_ledger_scorecard(db)["avg_t1_return_pct"] == expected


@pytest.mark.parametrize(
    "symbol,ref,d0,d1,d2,d3,first,third",
    [
        ("300001.SZ", 8, 12, 14.40, 17.28, 20.74, 80, 159.25),
        ("920001.BJ", 10, 13, 16.90, 21.97, 28.56, 69, 185.60),
    ],
)
def test_multiple_limit_ups_preserve_true_returns_and_exclude_tampered_third(
    sample,
    symbol,
    ref,
    d0,
    d1,
    d2,
    d3,
    first,
    third,
):
    db, _ = sample
    did = seed_entry(db, symbol, DAY, T1, ref, ref, d0, d0, d1)
    db.execute("UPDATE screener_daily_snapshot SET prev_close=10 WHERE trade_date=?", [DAY])
    db.executemany(
        """INSERT INTO screener_daily_snapshot VALUES (?,?,'样本',?,?,?,?,?,0,100,10,1)""",
        [
            (day, symbol, price, price, price, price, previous)
            for day, price, previous in [("2026-12-08", d2, d1), ("2026-12-09", d3, d2)]
        ],
    )
    db.execute("UPDATE agent_decision_ledger SET action_verdict='AUCTION_CONFIRM'")
    assert settle_pending_ledger_entries(db)["settled_t3"] == 1
    assert db.fetchall_tuples("SELECT t1_close_pct,t3_close_pct FROM agent_decision_ledger") == [
        (first, third)
    ]
    assert not invalidate_anomalous_ledger_entries(db)["decision_ids"]
    assert get_ledger_scorecard(db)["attack_count"] == 1
    assert load_evolution_feedback_context(db)["ledger_auction_count"] == 1
    assert extract_episodic_memories_from_settled(db)["memories_created"] == 1
    db.execute("UPDATE agent_decision_ledger SET t3_close_pct=5")
    assert invalidate_anomalous_ledger_entries(db)["decision_ids"] == [did]
    assert not db.fetch_scalar("SELECT is_active FROM agent_episodic_memories")
    assert not load_evolution_feedback_context(db)["ledger_auction_count"]


@pytest.mark.parametrize("cleanup", [True, False])
def test_changed_first_return_is_detected_even_inside_limit_and_after_distribution(sample, cleanup):
    db, _ = sample
    did = seed_entry(db, SYMBOL, DAY, T1, 10, 10, 10.5, 10.5, 5.1, 5)
    assert settle_pending_ledger_entries(db)["settled_t1"] == 1
    assert db.fetch_scalar("SELECT t1_close_pct FROM agent_decision_ledger") == 7.1
    db.execute("UPDATE agent_decision_ledger SET t1_close_pct=7.6")
    assert not invalidate_anomalous_ledger_entries(db)["decision_ids"]
    db.execute("UPDATE agent_decision_ledger SET t1_close_pct=7.61")
    quote(db, "2026-12-08", 5.2, 5.1)
    quote(db, "2026-12-09", 5.1, 5.2)
    if cleanup:
        assert invalidate_anomalous_ledger_entries(db)["decision_ids"] == [did]
    else:
        assert not settle_pending_ledger_entries(db)["settled_t3"]
    assert db.fetchall_tuples("SELECT audit_status,t1_close_pct,t3_close_pct FROM agent_decision_ledger") == [
        ("INVALID_REF", None, None)
    ]


@pytest.mark.parametrize("day,next_day,ref", [("2026-11-27", "2026-11-30", 5), (T1, "2026-12-08", 10.50)])
@pytest.mark.parametrize("cleanup", [True, False])
def test_demo_or_stale_reference_outside_same_day_range(sample, day, next_day, ref, cleanup):
    db, _ = sample
    did = seed_entry(db, SYMBOL, day, next_day, ref, 9.95, 10.05, 10, 10.1)
    if cleanup:
        db.execute("UPDATE agent_decision_ledger SET audit_status='T1_DONE',t1_close_pct=1")
        assert invalidate_anomalous_ledger_entries(db)["decision_ids"] == [did]
    else:
        assert not settle_pending_ledger_entries(db)["settled_t1"]
    assert db.fetchall_tuples("SELECT ref_price,audit_status,t1_close_pct FROM agent_decision_ledger") == [
        (ref, "INVALID_REF", None)
    ]


def test_missing_market_evidence_is_not_a_mismatch_and_no_base_keeps_fallback(sample):
    db, _ = sample
    quote(db, DAY)
    quote(db, "2026-12-09", 10)
    decision(db)
    db.execute("UPDATE agent_decision_ledger SET audit_status='T3_DONE',t1_close_pct=16,t3_close_pct=130")
    assert not invalidate_anomalous_ledger_entries(db)["decision_ids"]
    quote(db, T1, 11)
    db.execute("UPDATE agent_decision_ledger SET t1_close_pct=10")
    assert not invalidate_anomalous_ledger_entries(db)["decision_ids"]
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date=?", [DAY])
    assert len(invalidate_anomalous_ledger_entries(db)["decision_ids"]) == 1


@pytest.mark.parametrize("stored,invalid", [(12.00, False), (-12.01, True)])
def test_no_base_cleanup_threshold_without_exchange_evidence(sample, stored, invalid):
    db, _ = sample
    did = decision(db)
    db.execute("UPDATE agent_decision_ledger SET audit_status='T1_DONE', t1_close_pct=?", [stored])
    assert invalidate_anomalous_ledger_entries(db)["decision_ids"] == ([did] if invalid else [])


def test_d1_previous_close_is_required_for_a_known_entry_session(sample):
    db, _ = sample
    seed_entry(db, SYMBOL, DAY, T1, 10, 10, 10.5, 10.5, 5.1, 5)
    db.execute("UPDATE screener_daily_snapshot SET prev_close=0 WHERE trade_date=?", [T1])
    assert settle_pending_ledger_entries(db)["settled_t1"] == 0
    assert db.fetchall_tuples("SELECT audit_status,t1_close_pct FROM agent_decision_ledger") == [("PENDING", None)]
    assert not extract_episodic_memories_from_settled(db)["memories_created"]
    assert not invalidate_anomalous_ledger_entries(db)["decision_ids"]
    db.execute("UPDATE screener_daily_snapshot SET prev_close=5 WHERE trade_date=?", [T1])
    assert settle_pending_ledger_entries(db)["settled_t1"] == 1
    assert db.fetch_scalar("SELECT t1_close_pct FROM agent_decision_ledger") == 7.1


def test_missing_base_does_not_invalidate_three_supported_limit_moves(sample):
    db, _ = sample
    sym = "920001.BJ"
    record_decision_ledger_entry(
        db, run_id="run", trade_date=DAY, symbol=sym, name="样本", action_verdict="BUY_PLAN", ref_price=10
    )
    db.executemany(
        """INSERT INTO screener_daily_snapshot VALUES (?,?,'样本',?,?,?,?,?,30,100,10,1)""",
        [(td, sym, px, px, px, px, prev) for td, px, prev in
         [(T1, 13, 10), ("2026-12-08", 16.90, 13), ("2026-12-09", 21.97, 16.90)]],
    )
    assert settle_pending_ledger_entries(db)["settled_t3"] == 1
    assert db.fetchall_tuples("SELECT t1_close_pct,t3_close_pct FROM agent_decision_ledger") == [(30, 119.7)]
    assert not invalidate_anomalous_ledger_entries(db)["decision_ids"]
    db.execute("UPDATE agent_decision_ledger SET t3_close_pct=110")
    assert invalidate_anomalous_ledger_entries(db)["decision_ids"]


@pytest.mark.parametrize("name,valid", [("N新股", True), ("C新股", True), ("普通股", False)])
def test_unrestricted_intraday_high_uses_the_sessions_own_name(sample, name, valid):
    db, _ = sample
    quote(db, DAY)
    quote(db, T1, 10.5)
    db.execute("UPDATE screener_daily_snapshot SET name=?,high=16 WHERE trade_date=?", [name, T1])
    decision(db)
    assert settle_pending_ledger_entries(db)["settled_t1"] == int(valid)
    assert db.fetchall_tuples("SELECT audit_status,t1_high_pct FROM agent_decision_ledger") == [
        ("T1_DONE", 60) if valid else ("INVALID_REF", None)
    ]


def test_invalidated_after_candidate_read_cannot_create_active_memory(sample, monkeypatch):
    db, _ = sample
    quote(db, DAY)
    quote(db, T1, 11)
    decision(db)
    settle_pending_ledger_entries(db)
    read = db.fetchall_dicts

    def invalidate_after_query(sql, *args):
        results = read(sql, *args)
        if "SELECT l.* FROM agent_decision_ledger" in sql:
            assert len(results) == 1
            db.execute("UPDATE agent_decision_ledger SET audit_status='INVALID_REF'")
        return results

    monkeypatch.setattr(db, "fetchall_dicts", invalidate_after_query)
    assert not extract_episodic_memories_from_settled(db)["memories_created"]
    assert not db.fetch_scalar("SELECT count(*) FROM agent_episodic_memories WHERE is_active")


def test_existing_invalid_source_is_filtered_reconciled_and_cannot_be_reactivated(sample):
    from fastapi import HTTPException

    from app.domains.trading_agent.ledger_memory_service import (
        list_episodic_memories,
        update_episodic_memory_status,
    )

    db, _ = sample
    did = decision(db)
    db.execute("""INSERT INTO agent_episodic_memories(memory_id,source_decision_id,scope,user_id,
               lesson_type,emotion_stage,is_active) VALUES ('m',?,'PLATFORM','','MISTAKE','启动',TRUE)""", [did])
    assert list_episodic_memories(db)
    assert load_evolution_feedback_context(db)["mistake_memories_by_stage"]
    db.execute("UPDATE agent_decision_ledger SET audit_status='INVALID_REF'")
    assert not list_episodic_memories(db)
    assert not load_evolution_feedback_context(db)["mistake_memories_by_stage"]
    expected = {"decision_ids": [], "memory_ids": ["m"]}
    assert invalidate_anomalous_ledger_entries(db, dry_run=True) == expected
    assert invalidate_anomalous_ledger_entries(db) == expected
    with pytest.raises(HTTPException) as error:
        update_episodic_memory_status(db, memory_id="m", user_id="", is_admin=True, is_active=True)
    assert error.value.status_code == 409
    assert not db.fetch_scalar("SELECT is_active FROM agent_episodic_memories")
    assert invalidate_anomalous_ledger_entries(db) == {"decision_ids": [], "memory_ids": []}
