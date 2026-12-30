"""Both production entry points must keep legacy data but never seed or recalibrate it."""

from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from app.domains import auction
from app.domains.auction import calibration_service as cal
from app.domains.auction import stage_runner

from worker import auction_scheduler as scheduler
from worker import main
from worker.config import WorkerSettings


@pytest.fixture
def market(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "quant-api" / "tests"))
    import test_auction_fast_loop as fixtures
    from test_s69_contract import market as prepare

    factory = getattr(fixtures, "make_desk", fixtures.desk.__wrapped__)
    monkeypatch.delenv("AUCTION_SCORER_VERSION", raising=False)
    for desk in factory(monkeypatch):
        yield prepare.__wrapped__(desk, monkeypatch)


def forbid_writes(monkeypatch):
    calls = []
    for name in ("backfill_cold_start_outcomes", "recompute_calibration_bands"):
        for obj in (main, scheduler, auction, cal):
            if hasattr(obj, name):
                guard = Mock(side_effect=AssertionError(name))
                monkeypatch.setattr(obj, name, guard)
                calls.append(guard)
    return calls


def protected(db):
    return (
        db.fetchall_tuples("SELECT * FROM auction_calibration_bands ORDER BY calib_id"),
        db.fetchall_tuples(
            "SELECT * FROM auction_ai_outcomes WHERE LEFT(outcome_id,3)='cs_' ORDER BY outcome_id"
        ),
    )


def seed(db):
    db.execute("""INSERT INTO auction_calibration_bands(calib_id,as_of_date,band_key,sample_count,band_adjust)
                  VALUES ('legacy','2026-12-01','60_70',100,-15)""")
    db.execute("""INSERT INTO auction_ai_outcomes(outcome_id,trade_date,symbol,entry_strategy)
                  VALUES ('cs_keep','2026-12-01','600099.SH','auction_hunter')""")
    return protected(db)


def runtime(market, monkeypatch):
    rt = market[-1]
    rt.publish_event.reset_mock()
    monkeypatch.setattr(rt, "record_command", Mock())
    publish = Mock(return_value=True)
    for module in (main, scheduler):
        monkeypatch.setattr(module, "publish_duckdb_snapshot", publish)
    return rt, publish


@pytest.mark.parametrize("lock", [False, True])
def test_real_queued_legacy_and_lock_contention_never_notify(market, monkeypatch, tmp_path, lock):
    from test_s70_auction_runtime import DAY, old_batch

    db, cfg, clock, _, _ = market
    old_batch(market, monkeypatch)
    rt, publish = runtime(market, monkeypatch)
    key = f"pgc:auction:lock:{stage_runner.QUANT_SLOT}:{DAY}"
    token = rt.acquire_lease(key, 120) if lock else None
    try:
        main._handle_worker_command(
            {"action": "auction_run", "trade_date": DAY, "run_dual_ai": False},
            db,
            cfg,
            WorkerSettings(DUCKDB_PUBLISH_PATH=str(tmp_path / "snap")),
        )
    finally:
        if token:
            rt.release_lease(key, token)
    publish.assert_not_called()
    rt.publish_event.assert_not_called()
    assert [c.args[1] for c in rt.record_command.call_args_list] == ["running", "skipped"]
    runner = scheduler.CallAuctionScheduler(db, cfg, publish_path="test")
    result = runner.tick_once(clock.at)["actions"]
    assert result[scheduler.QUANT].get("preserved_readonly") and scheduler.AI not in result
    assert scheduler.QUANT in runner._done_by_day[DAY]
    runner.tick_once(clock.at.replace(minute=29, second=50))
    publish.assert_not_called()
    rt.publish_event.assert_not_called()


@pytest.mark.parametrize("kind", ["old", "new", "mixed", "empty", "partial", "conflict"])
def test_actual_settlement_and_startup(market, monkeypatch, kind):
    from test_auction_fast_loop import SYM
    from test_s69_settlement import DUE, bars

    db, cfg, clock, _, _ = market
    before = seed(db)
    deny = forbid_writes(monkeypatch)
    if kind in ("new", "mixed", "partial", "conflict"):
        assert stage_runner.run_0925_quant_freeze(db, cfg)["candidate_count"] == 5
    if kind in ("old", "mixed"):
        db.execute(
            """INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,name,is_frozen,created_at,updated_at)
                      VALUES ('legacy','2026-12-03',?,'旧记录',TRUE,'2026-12-03 01:25:10','2026-12-03 01:28:22')""",
            [SYM],
        )
        db.execute(
            """INSERT INTO auction_ai_outcomes(outcome_id,trade_date,symbol,entry_strategy)
                      VALUES ('cs_same','2026-12-03',?,'auction_hunter')""",
            [SYM],
        )
    bars(db, clock, monkeypatch)
    if kind == "partial":
        db.execute("UPDATE screener_daily_snapshot SET high=0 WHERE trade_date=? AND symbol=?", [DUE, SYM])
    if kind == "conflict":
        db.execute("UPDATE auction_ai_score_traces SET model_routing_json='{}' WHERE symbol=?", [SYM])
    rt, publish = runtime(market, monkeypatch)
    themes = Mock(return_value={"backfilled_days": 0})
    monkeypatch.setattr(scheduler, "backfill_theme_auction_daily", themes)
    runner = scheduler.CallAuctionScheduler(db, cfg, publish_path="test")
    runner._backfill()
    themes.assert_called_once_with(db, max_days=60)
    publish.assert_not_called()
    result = runner.tick_once(clock.at)["actions"]["SETTLE_1535"]
    for guard in deny:
        guard.assert_not_called()
    assert result["bands"] == 0
    settled = result["settled"]
    expected = {"mixed": 6, "new": 5, "old": 1, "empty": 0, "partial": 5, "conflict": 0}[kind]
    assert settled["settled"] == expected
    if kind == "mixed":
        assert settled["v5_settled"] == 1 and settled["v6"]["settled"] == 5
        assert settled["calibration_needed"]
    assert settled["complete"] is (kind not in ("partial", "conflict"))
    assert ("SETTLE_1535" in runner._done_by_day[DUE]) is settled["complete"]
    assert publish.call_count == rt.publish_event.call_count == int(expected > 0)
    assert protected(db) == before  # Same-key cs_same alone is replaced by the actual V5 settlement.
    if kind in ("partial", "conflict"):
        if kind == "partial":
            db.execute(
                "UPDATE screener_daily_snapshot SET high=5.6 WHERE trade_date=? AND symbol=?", [DUE, SYM]
            )
        retry = runner.tick_once(clock.at + timedelta(seconds=65))["actions"]["SETTLE_1535"]
        assert retry["settled"]["complete"] is (kind == "partial")
        assert publish.call_count == (2 if kind == "partial" else 0)
    publish.reset_mock()
    rt.publish_event.reset_mock()
    second = scheduler.CallAuctionScheduler(db, cfg, publish_path="test")
    assert second.tick_once(clock.at)["actions"]["SETTLE_1535"]["settled"]["settled"] == 0
    publish.assert_not_called()
    rt.publish_event.assert_not_called()
    assert protected(db) == before
    for guard in deny:
        guard.assert_not_called()


@pytest.mark.parametrize(
    "themes,writes,complete", [(0, 0, True), (1, 0, True), (0, 2, True), (0, 1, False), (0, 0, False)]
)
def test_manual_backfill_receipt_and_publication(market, monkeypatch, tmp_path, themes, writes, complete):
    db, cfg, *_ = market
    before = seed(db)
    guards = forbid_writes(monkeypatch)
    rt, publish = runtime(market, monkeypatch)
    theme = Mock(return_value=dict(backfilled_days=themes))
    summary = dict(
        settled=writes,
        v5_settled=min(writes, 1),
        calibration_needed=True,
        complete=complete,
        pending_missing_bars=int(not complete),
    )
    settlement = Mock(return_value=summary)
    classify = Mock(wraps=main.classify)
    monkeypatch.setattr(main, "classify", classify)
    monkeypatch.setattr(main, "backfill_theme_auction_daily", theme)
    monkeypatch.setattr(main, "settle_auction_outcomes", settlement)
    main._handle_worker_command(
        {"action": "auction_backfill"}, db, cfg, WorkerSettings(DUCKDB_PUBLISH_PATH=str(tmp_path / "snap"))
    )
    for guard in guards:
        guard.assert_not_called()
    assert protected(db) == before
    theme.assert_called_once_with(db, max_days=60)
    settlement.assert_called_once_with(db)
    classify.assert_called_once_with("auction_backfill", {"ok": complete, "settled": summary})
    assert rt.record_command.call_args.args[1] == ("done" if complete else "partial" if writes else "failed")
    assert publish.call_count == rt.publish_event.call_count == int(bool(themes or writes))
