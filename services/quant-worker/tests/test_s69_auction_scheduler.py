from datetime import datetime
from unittest.mock import Mock

from app.config import Settings
from app.domains import auction

from worker import auction_scheduler as sched
from worker.auction_settlement import needs_legacy_bands


def test_v6_only_manual_and_scheduled_retries_never_write_legacy(monkeypatch):
    summary = dict(v6={"settled": 5}, v5_settled=0, settled=5, calibration_needed=False, complete=True)
    assert not needs_legacy_bands(summary, manual=True)
    assert needs_legacy_bands(dict(summary, v5_settled=1), manual=True)
    assert needs_legacy_bands(dict(summary, calibration_needed=True))
    settle = Mock(return_value=summary)
    bands = Mock(side_effect=AssertionError)
    monkeypatch.setattr(sched, "settle_auction_outcomes", settle)
    monkeypatch.setattr(auction, "recompute_calibration_bands", bands)
    monkeypatch.setattr(sched, "expire_pending_auction", Mock(return_value={"ok": True}))
    runner = sched.CallAuctionScheduler(Mock(), Settings())
    runner.tick_once(datetime(2026, 12, 8, 15, 35, 5))
    settle.assert_called_once_with(runner.db, trade_date="2026-12-08")
    assert "SETTLE_1535" in runner._done_by_day["2026-12-08"]
    bands.assert_not_called()


def test_observation_only_no_stage_two(monkeypatch):
    monkeypatch.setattr(
        sched,
        "run_0925_quant_freeze",
        Mock(
            return_value=dict(
                ok=True,
                is_frozen=False,
                recoverable_original=False,
                preserved_readonly=True,
                candidate_count=0,
                theme_count=1,
                core_count=0,
            )
        ),
    )
    ai = Mock(side_effect=AssertionError)
    monkeypatch.setattr(sched, "run_0925_ai_enrichment", ai)
    runner = sched.CallAuctionScheduler(Mock(), Settings())
    runner.tick_once(datetime(2026, 12, 8, 9, 25, 7))
    ai.assert_not_called()
