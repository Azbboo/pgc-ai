"""Cutoff, immutable match and settlement invariants on the scheduled paths."""

import asyncio
from datetime import timedelta

import pytest

from app.domains.auction import calibration_service as cal
from app.domains.auction import stage_runner
from app.domains.trading_agent import daily_orchestrator as daily
from tests.test_agent_market_resonance import GATE
from tests.test_s66b_auction_freeze_settle import DAY, NEXT_DAY, SYM
from tests.test_s66b_auction_freeze_settle import auction_desk as auction_desk


@pytest.mark.parametrize("seconds", [1, 60])
def test_late_recompute_cannot_enter_0926_ledger(auction_desk, monkeypatch, seconds):
    db, cfg, clock, _, _ = auction_desk
    db.execute(
        """INSERT INTO limit_pool_history(trade_date,symbol,name,limit_type,is_break,limit_times)
                  VALUES ('2026-12-03',?,'样本股','u',FALSE,1)""",
        [SYM],
    )
    clock.at = clock.at.replace(minute=26, second=0) + timedelta(seconds=seconds)
    monkeypatch.setattr(
        daily,
        "get_current_market_gate",
        lambda *a, **kw: dict(GATE, trade_date=kw["trade_date"], allow_new_buy=True),
    )
    monkeypatch.setattr(daily, "ensure_intel_baseline_if_empty", lambda *_: None)
    assert stage_runner.run_0925_quant_freeze(db, cfg)["outcome_state"] == "recomputed"
    out = asyncio.run(
        daily.run_scheduled_slot(
            db, slot_kind="AUCTION_0926", trade_date=DAY, bypass_lock=True, offline_only=True
        )
    )
    assert out["auction"] == dict(source="unavailable", confirmed=[], aborted=[], recorded=False)
    assert db.fetch_scalar("SELECT COUNT(*) FROM agent_decision_ledger") == 0
    assert SYM not in db.fetch_scalar("SELECT structured_json FROM agent_daily_briefs")
    live = daily.evaluate_auction_verdicts(
        db, run_id="live", trade_date=DAY, market_gate={"allow_new_buy": True}
    )
    assert live["confirmed"][0]["symbol"] == SYM


def test_preserved_archive_reports_real_candidate_count(auction_desk):
    db, cfg, clock, _, rt = auction_desk
    first = stage_runner.run_0925_quant_freeze(db, cfg)
    assert first["is_frozen"] and first["settleable_candidate_count"] > 0
    for restart in (False, True):
        if restart:
            rt.clear_local_state()
        result = stage_runner.run_0925_quant_freeze(db, cfg)
        assert result["unchanged"] and result.get("outcome_state") == "frozen_candidates"
        assert result.get("settleable_candidate_count") == first["settleable_candidate_count"]


def _due(auction_desk):
    db, _, clock, _, _ = auction_desk
    db.execute(
        """INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,name,is_frozen,created_at,updated_at)
                  VALUES ('old','2026-12-03',?,'样本股',TRUE,'2026-12-03 01:25:10','2026-12-03 01:28:22')""",
        [SYM],
    )
    db.execute(
        """INSERT INTO screener_daily_snapshot(trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
                  VALUES (?,?,'样本股',10.1,10.8,9.9,10.2,10,2)""",
        [DAY, SYM],
    )
    clock.at = clock.at.replace(hour=15, minute=35)
    return db, clock


@pytest.mark.parametrize("field", ["open", "high", "close"])
def test_merge_each_due_field_and_full_gap(auction_desk, field):
    db, clock = _due(auction_desk)
    cal.settle_auction_outcomes(db)
    original = db.fetchone_dict("SELECT * FROM auction_ai_outcomes")
    assert original["is_big_meat"] and original["t1_high_pct"] == 8
    # A genuinely revised high must still be incorporated if the close is missing.
    db.execute(f"UPDATE screener_daily_snapshot SET {field}=0 WHERE trade_date=?", [DAY])
    if field == "close":
        db.execute("UPDATE screener_daily_snapshot SET high=10.9 WHERE trade_date=?", [DAY])
        clock.at += timedelta(minutes=1)
        cal.settle_auction_outcomes(db)
        original = db.fetchone_dict("SELECT * FROM auction_ai_outcomes")
        assert original["t1_high_pct"] == 9 and original["t1_close_pct"] == 2
    for table in (None, "screener_daily_snapshot"):
        if table:
            db.execute("DELETE FROM screener_daily_snapshot")
        clock.at += timedelta(minutes=1)
        result = cal.settle_auction_outcomes(db)
        assert result["complete"] and result["settled"] == 0 and result["t1_settled"] == 1
        assert db.fetchone_dict("SELECT * FROM auction_ai_outcomes") == original


@pytest.mark.parametrize("field", ["open", "high"])
def test_partial_is_not_a_sample_and_retries_across_sessions(auction_desk, field):
    db, clock = _due(auction_desk)
    db.execute(f"UPDATE screener_daily_snapshot SET {field}=0 WHERE trade_date=?", [DAY])
    result = cal.settle_auction_outcomes(db)
    assert not result["complete"] and result["t1_missing_bars"] == 1 and result["t1_settled"] == 0
    assert not result["calibration_needed"] and cal.recompute_calibration_bands(db) == []
    clock.at += timedelta(days=3)
    assert cal.settle_auction_outcomes(db)["older_missing_bars"] == 1
    db.execute("UPDATE screener_daily_snapshot SET open=10.1,high=10.8,close=0 WHERE trade_date=?", [DAY])
    result = cal.settle_auction_outcomes(db, trade_date=NEXT_DAY)
    assert result["complete"] and result["older_missing_bars"] == 0 and result["settled"] == 1
    assert db.fetchall_tuples(
        "SELECT t1_open_pct,t1_high_pct,t1_close_pct,is_big_meat FROM auction_ai_outcomes"
    ) == [(1, 8, 2, True)]
    assert sum(b["sample_count"] for b in cal.recompute_calibration_bands(db)) == 1


def test_due_and_excluded_partition_with_missing_base(auction_desk):
    db, _ = _due(auction_desk)
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date < ?", [DAY])
    db.execute(
        """INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,is_frozen,created_at,updated_at)
                  VALUES ('invalid',?,'600009.SH',FALSE,'2026-12-04 01:25:10','2026-12-04 01:28:22')""",
        [DAY],
    )
    result = cal.settle_auction_outcomes(db)
    assert result["pending_missing_bars"] == result["t1_missing_bars"] == 1
    assert result["t0_excluded"] == 1
    for day in ("t0", "t1"):
        assert result[day + "_eligible"] == sum(
            result[day + suffix] for suffix in ("_settled", "_missing_bars", "_excluded")
        )


@pytest.mark.parametrize("source", ["recompute", "hydration"])
def test_later_input_cannot_reprice_a_frozen_match(auction_desk, monkeypatch, source):
    from app.domains.auction import query_service
    from app.domains.auction.input_rows import _fetch_live_auction_inputs

    db, cfg, clock, adapter, _ = auction_desk
    assert stage_runner.run_0925_quant_freeze(db, cfg)["is_frozen"]
    db.execute(
        "UPDATE auction_candidates_daily SET verdict_tier='CORE_MEAT',dual_veto=FALSE WHERE symbol=?", [SYM]
    )
    original = db.fetch_scalar("SELECT m_price FROM daily_auction WHERE symbol=?", [SYM])
    clock.at = clock.at.replace(minute=27)
    if source == "recompute":
        adapter.fetch_daily_auc.return_value = [
            dict(adapter.fetch_daily_auc.return_value[0], m_price=11, auc_pct_chg=10)
        ]
        _fetch_live_auction_inputs(db, cfg, DAY, persist_olap=True)
        assert db.fetch_scalar("SELECT m_price FROM daily_auction WHERE symbol=?", [SYM]) == original
    else:
        # A separate end-of-day hydrator can replace the entire analytical slice.
        db.execute("UPDATE daily_auction SET m_price=12, auc_pct_chg=20 WHERE symbol=?", [SYM])
    monkeypatch.setattr(query_service, "_cst_now", lambda: clock.at)
    trace = query_service.get_auction_trace_detail(db, SYM, trade_date=DAY)
    assert trace and "frozen_match" not in trace.get("model_routing_json", {})
    out = daily.evaluate_auction_verdicts(
        db,
        run_id="archive",
        trade_date=DAY,
        market_gate={"allow_new_buy": True},
        cutoff_cn=clock.at.replace(minute=26, second=0),
    )
    assert any(row["symbol"] == SYM and row["auc_pct"] == 3 for row in out["confirmed"])
    assert db.fetch_scalar("SELECT ref_price FROM agent_decision_ledger WHERE symbol=?", [SYM]) == original
