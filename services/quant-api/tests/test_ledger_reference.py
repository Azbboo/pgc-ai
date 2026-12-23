"""Reject mismatched reference prices without inventing corrected performance."""

import pytest

from app.domains.trading_agent.ledger_memory_service import (
    extract_episodic_memories_from_settled,
    get_ledger_scorecard,
    invalidate_anomalous_ledger_entries,
    record_decision_ledger_entry,
    settle_pending_ledger_entries,
)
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
    if case != "no_base":
        quote(db, DAY)
    quote(db, T1)
    if case == "high":
        db.execute("UPDATE screener_daily_snapshot SET high=12 WHERE trade_date=?", [T1])
    if case == "open":
        db.execute("UPDATE screener_daily_snapshot SET open=8 WHERE trade_date=?", [T1])
    if case == "close":
        db.execute("UPDATE screener_daily_snapshot SET high=12,close=12 WHERE trade_date=?", [DAY])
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


def test_true_unrestricted_exchange_move_is_not_invalid_but_excluded_from_learning(sample):
    db, _ = sample
    quote(db, DAY)
    quote(db, T1, 14)
    decision(db)
    assert settle_pending_ledger_entries(db)["settled_t1"] == 1
    assert db.fetch_scalar("SELECT t1_close_pct FROM agent_decision_ledger") == 40
    assert not get_ledger_scorecard(db)["attack_count"]
    assert not extract_episodic_memories_from_settled(db)["memories_created"]
    assert not invalidate_anomalous_ledger_entries(db)["decision_ids"]


def test_explicit_ledger_cleanup_preview_write_retry_and_isolation(sample):
    db, _ = sample
    quote(db, DAY)
    quote(db, T1, 11)
    targets = [decision(db, 8), decision(db), decision(db)]
    keep = decision(db)
    db.executemany(
        """UPDATE agent_decision_ledger SET audit_status='T3_DONE', t1_open_pct=0,
        t1_high_pct=1, t1_close_pct=?, t3_close_pct=? WHERE decision_id=?""",
        [(1, 0, targets[0]), (-12.1, 0, targets[1]), (1, 81, targets[2]), (10, 20, keep)],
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


def test_late_invalid_third_day_retires_memory_created_at_first_settlement(sample):
    db, _ = sample
    quote(db, DAY)
    quote(db, T1)
    target = decision(db)
    assert settle_pending_ledger_entries(db)["settled_t1"] == 1
    db.execute("INSERT INTO agent_episodic_memories(memory_id,source_decision_id) VALUES ('m',?)", [target])
    quote(db, "2026-12-08", 16)
    quote(db, "2026-12-09", 23, 16)
    assert not settle_pending_ledger_entries(db)["settled_t3"]
    assert db.fetch_scalar("SELECT audit_status FROM agent_decision_ledger") == "INVALID_REF"
    assert not db.fetch_scalar("SELECT is_active FROM agent_episodic_memories WHERE memory_id='m'")
