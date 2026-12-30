"""S66B A2/A3 worker scheduler red-to-green tests: state separation, no false success, publication retry."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import Mock

from app.config import Settings

from worker import auction_scheduler


def test_a2_scheduler_rejects_false_rows_and_nested_zero_settlement(monkeypatch):
    # 16 rows with is_frozen=False inside 09:25 window MUST NOT be treated as frozen success.
    false_batch = {"ok": True, "is_frozen": False, "candidate_count": 16, "theme_count": 2}
    quant = Mock(side_effect=[false_batch, {"ok": True, "is_frozen": True, "candidate_count": 3, "theme_count": 1}])
    ai = Mock(return_value={"ok": True, "ai_status": "ready"})
    publish = Mock(return_value=True)
    monkeypatch.setattr(auction_scheduler, "run_0925_quant_freeze", quant)
    monkeypatch.setattr(auction_scheduler, "run_0925_ai_enrichment", ai)
    monkeypatch.setattr(auction_scheduler, "publish_duckdb_snapshot", publish)

    sched = auction_scheduler.CallAuctionScheduler(Mock(), Settings(), publish_path="test")
    t0 = datetime(2026, 12, 8, 9, 25, 5)
    sched.tick_once(t0)
    assert auction_scheduler.QUANT not in sched._done_by_day["2026-12-08"]
    assert publish.call_count == 0
    assert ai.call_count == 0

    # Retries inside 09:25 window and succeeds on true frozen batch.
    sched.tick_once(t0 + timedelta(seconds=10))
    assert auction_scheduler.QUANT in sched._done_by_day["2026-12-08"]
    assert auction_scheduler.AI in sched._done_by_day["2026-12-08"]
    assert publish.call_count == 2


def test_a2_themes_only_unsettleable_publishes_without_ai(monkeypatch):
    themes_only = {"ok": True, "is_frozen": True, "candidate_count": 0, "theme_count": 2, "bellwether_count": 0}
    quant = Mock(return_value=themes_only)
    ai = Mock(side_effect=AssertionError("AI must not run when candidate_count == 0"))
    publish = Mock(return_value=True)
    monkeypatch.setattr(auction_scheduler, "run_0925_quant_freeze", quant)
    monkeypatch.setattr(auction_scheduler, "run_0925_ai_enrichment", ai)
    monkeypatch.setattr(auction_scheduler, "publish_duckdb_snapshot", publish)

    sched = auction_scheduler.CallAuctionScheduler(Mock(), Settings(), publish_path="test")
    sched.tick_once(datetime(2026, 12, 8, 9, 25, 10))
    assert auction_scheduler.QUANT in sched._done_by_day["2026-12-08"]
    assert publish.call_count == 1
    assert ai.call_count == 0


def test_a3_scheduler_settlement_retries_missing_bars_and_retries_interrupted_publication(monkeypatch):
    # First call: nested settled=0 (missing bars) -> must NOT mark SETTLE_1535 done.
    # A failed publication retries the committed result, never the bands or the settlement.
    settle_fn = Mock(
        side_effect=[
            {"settled": 0, "pending_missing_bars": 2, "complete": False},
            {"settled": 1, "pending_missing_bars": 0, "complete": True, "calibration_needed": True},
        ]
    )
    publish = Mock(side_effect=[False, True])
    monkeypatch.setattr(auction_scheduler, "settle_auction_outcomes", settle_fn)
    monkeypatch.setattr(auction_scheduler, "publish_duckdb_snapshot", publish)
    monkeypatch.setattr(auction_scheduler, "expire_pending_auction", lambda *_a, **_kw: {"ok": True})

    sched = auction_scheduler.CallAuctionScheduler(Mock(), Settings(), publish_path="test")
    t0 = datetime(2026, 12, 8, 15, 35, 5)
    sched.tick_once(t0)
    assert "SETTLE_1535" not in sched._done_by_day["2026-12-08"]
    assert publish.call_count == 0

    # Minute backoff retry: 30s later still cooling, 65s later runs attempt 2 (publication fails).
    sched.tick_once(t0 + timedelta(seconds=30))
    assert settle_fn.call_count == 1
    sched.tick_once(t0 + timedelta(seconds=65))
    assert settle_fn.call_count == 2
    assert "SETTLE_1535" not in sched._done_by_day["2026-12-08"]

    result = sched.tick_once(t0 + timedelta(seconds=80))["actions"]["SETTLE_1535"]
    assert result["bands"] == 0 and result["settled"]["settled"] == 1
    assert settle_fn.call_count == 2 and publish.call_count == 2
    assert "SETTLE_1535" in sched._done_by_day["2026-12-08"]


def test_a3_scheduler_raw_nested_zero_not_marked_success():
    assert auction_scheduler.CallAuctionScheduler._success("SETTLE_1535", {"settled": {"settled": 0}, "bands": 0}) is False
