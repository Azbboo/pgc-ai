"""ADR-006 CallAuctionScheduler Time-Window Dispatch & Idempotency Tests."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.storage.duckdb_client import DuckDBClient

from worker import auction_scheduler


def test_call_auction_scheduler_time_windows_and_idempotency(tmp_path, monkeypatch) -> None:
    db = DuckDBClient(tmp_path / "sched.duckdb", DEFAULT_SCHEMA_PATH)
    cfg = Settings()
    calls: list[str] = []

    monkeypatch.setattr(
        auction_scheduler,
        "capture_0920_fd_frame",
        lambda *_a, **_kw: calls.append("FD_0920") or {"captured": 2},
    )
    monkeypatch.setattr(
        auction_scheduler,
        "run_0925_quant_freeze",
        lambda *_a, **_kw: calls.append("QUANT") or {"ok": True, "theme_count": 1},
    )
    monkeypatch.setattr(
        auction_scheduler,
        "run_0925_ai_enrichment",
        lambda *_a, **_kw: calls.append("AI") or {"ok": True, "ai_status": "ready"},
    )
    monkeypatch.setattr(
        auction_scheduler,
        "settle_auction_outcomes",
        lambda *_a, **_kw: calls.append("SETTLE") or {"settled": 1},
    )
    monkeypatch.setattr(
        auction_scheduler,
        "recompute_calibration_bands",
        lambda *_a, **_kw: calls.append("CALIB") or [{"band_key": "70_80"}],
    )

    sched = auction_scheduler.CallAuctionScheduler(db, cfg)

    # Weekend -> skipped
    sat = datetime(2026, 12, 12, 9, 25, 20)
    assert sched.tick_once(sat).get("skipped") == "weekend"

    assert sched.tick_once(datetime(2026, 10, 1, 9, 25, 20)) == {"skipped": "closed_or_unknown"}
    assert sched.tick_once(datetime(2030, 1, 2, 9, 25, 20)) == {"skipped": "closed_or_unknown"}

    # Weekday 09:20:10 -> fires FD_0920 once
    t_0920 = datetime(2026, 12, 8, 9, 20, 10)
    res1 = sched.tick_once(t_0920)
    assert "FD_0920" in res1["actions"]
    res1_repeat = sched.tick_once(datetime(2026, 12, 8, 9, 20, 30))
    assert res1_repeat["actions"] == {}

    assert not sched.tick_once(datetime(2026, 12, 8, 9, 25, 4))["actions"]
    res2 = sched.tick_once(datetime(2026, 12, 8, 9, 25, 5))
    assert list(res2["actions"]) == ["FREEZE_0925_QUANT", "FREEZE_0925_AI"]
    assert not sched.tick_once(datetime(2026, 12, 8, 9, 25, 10))["actions"]
    assert sched._poll_interval_seconds(datetime(2026, 12, 8, 9, 30)) == 5.0

    # Weekday 15:35:05 -> fires SETTLE_1535 once
    res3 = sched.tick_once(datetime(2026, 12, 8, 15, 35, 5))
    assert "SETTLE_1535" in res3["actions"]
    assert calls == ["FD_0920", "QUANT", "AI", "SETTLE", "CALIB"]
    db.close()


def test_worker_auction_backfill_command_runs_theme_auction_backfill(tmp_path, monkeypatch) -> None:
    from worker import main as worker_main
    from worker.config import WorkerSettings

    db = DuckDBClient(tmp_path / "bf.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        cfg = Settings()
        ws = WorkerSettings(DUCKDB_PUBLISH_PATH="")  # type: ignore[call-arg]
        calls: list[str] = []
        monkeypatch.setattr(
            worker_main,
            "backfill_theme_auction_daily",
            lambda *_a, **_k: calls.append("theme_bf") or {"backfilled_days": 5},
        )
        monkeypatch.setattr(
            worker_main, "backfill_cold_start_outcomes", lambda *_a, **_k: calls.append("cold_bf") or {}
        )
        monkeypatch.setattr(
            worker_main, "settle_auction_outcomes", lambda *_a, **_k: calls.append("settle") or {}
        )
        monkeypatch.setattr(
            worker_main, "recompute_calibration_bands", lambda *_a, **_k: calls.append("calib") or []
        )

        worker_main._handle_worker_command({"action": "auction_backfill", "days": 60}, db, cfg, ws)
        assert calls == ["theme_bf", "cold_bf", "settle", "calib"]
    finally:
        db.close()


@pytest.mark.parametrize(
    "failure",
    [RuntimeError(), {"ok": False}, {"skipped": "locked"}, {"candidate_count": 0, "theme_count": 0}],
)
def test_freeze_retry_and_publish_after_success(monkeypatch, failure):
    start = datetime(2026, 12, 8, 9, 25, 5)
    calls = []

    def publish(*_):
        calls.append("publish")
        return True

    quant = Mock(side_effect=[failure, {"unchanged": True}])
    ai = Mock(side_effect=[{"skipped": "locked"}, {"ai_status": "degraded"}])
    monkeypatch.setattr(auction_scheduler, "run_0925_quant_freeze", quant)
    monkeypatch.setattr(auction_scheduler, "run_0925_ai_enrichment", ai)
    monkeypatch.setattr(auction_scheduler, "publish_duckdb_snapshot", publish)
    sched = auction_scheduler.CallAuctionScheduler(Mock(), Settings(), publish_path="test")

    def tick(seconds):
        return list(sched.tick_once(start + timedelta(seconds=seconds))["actions"])

    assert tick(0) == [auction_scheduler.QUANT]
    assert tick(9) == [] and calls == []
    assert tick(10) == [auction_scheduler.QUANT, auction_scheduler.AI]
    assert calls == ["publish"]
    assert tick(24) == []
    assert tick(25) == [auction_scheduler.AI]
    assert calls == ["publish", "publish"] and tick(55) == []
    assert quant.call_count == ai.call_count == 2


@pytest.mark.parametrize(
    ("minute", "second", "expected"),
    [
        (25, 5, ["quant", "publish", "ai", "publish"]),
        (29, 48, ["quant", "publish"]),
        (31, 10, ["quant", "publish"]),
    ],
)
def test_startup_catches_up_before_backfill(monkeypatch, minute, second, expected):
    start = datetime(2026, 12, 8, 9, minute, second)
    calls = []
    monkeypatch.setattr(auction_scheduler, "_cst_now", lambda: start)
    monkeypatch.setattr(auction_scheduler, "publish_duckdb_snapshot", lambda *_: calls.append("publish"))
    monkeypatch.setattr(
        auction_scheduler,
        "run_0925_quant_freeze",
        lambda *a, **kw: calls.append("quant") or {"candidate_count": 1},
    )
    monkeypatch.setattr(
        auction_scheduler,
        "run_0925_ai_enrichment",
        lambda *a, **kw: calls.append("ai") or {"ai_status": "ready"},
    )
    db = Mock()
    db.fetch_scalar.return_value = 0
    sched = auction_scheduler.CallAuctionScheduler(db, Settings(), publish_path="test")
    monkeypatch.setattr(sched, "_backfill", Mock())
    monkeypatch.setattr(sched._stop, "wait", lambda **kw: True)
    sched._loop()
    assert calls == expected


def test_fd_retry_and_notification_only_after_publication(monkeypatch):
    start = datetime(2026, 12, 8, 9, 20, 5)
    frames = Mock(side_effect=[{"captured": 0}, {"captured": 1}])
    monkeypatch.setattr(auction_scheduler, "capture_0920_fd_frame", frames)
    sched = auction_scheduler.CallAuctionScheduler(Mock(), Settings(), publish_path="test")
    rt = auction_scheduler.get_redis_runtime(sched.settings)
    order = []
    monkeypatch.setattr(auction_scheduler, "publish_duckdb_snapshot", lambda *_: order.append("published") or True)
    monkeypatch.setattr(rt, "publish_event", lambda payload, **kw: order.append((payload, kw["channel"])))
    assert sched.tick_once(start)["actions"]["FD_0920"]["captured"] == 0
    assert not sched.tick_once(start + timedelta(seconds=9))["actions"] and not order
    assert sched.tick_once(start + timedelta(seconds=10))["actions"]["FD_0920"]["captured"] == 1
    assert frames.call_count == 2 and order[0] == "published"
    event, channel = order[1]
    assert channel == auction_scheduler.INTRADAY_EVENTS_CHANNEL
    assert event["type"] == "auction_snapshot_ready" and event["slot"] == "FD_0920"
    assert event["trade_date"] == "2026-12-08" and event["ts"]


@pytest.mark.parametrize("failure", ["compute", "publish", "permanent"])
def test_bounded_post_open_catchup_and_publish_retry(monkeypatch, failure):
    start = datetime(2026, 12, 8, 9, 31)
    data = {"ok": True, "is_frozen": False, "candidate_count": 1}
    quant = Mock(side_effect=[{"ok": False}, data] if failure == "compute" else None, return_value=data)
    publish = Mock(side_effect=[False, True] if failure == "publish" else None, return_value=failure != "permanent")
    ai = Mock(side_effect=AssertionError)
    monkeypatch.setattr(auction_scheduler, "run_0925_quant_freeze", quant)
    monkeypatch.setattr(auction_scheduler, "run_0925_ai_enrichment", ai)
    monkeypatch.setattr(auction_scheduler, "publish_duckdb_snapshot", publish)
    monkeypatch.setattr(auction_scheduler, "expire_pending_auction", lambda *_a, **_kw: {"ok": True})
    sched = auction_scheduler.CallAuctionScheduler(Mock(), Settings(), publish_path="test")
    rt = auction_scheduler.get_redis_runtime(sched.settings)
    monkeypatch.setattr(rt, "publish_event", Mock())
    sched._freeze(start, {}, startup=True)
    assert not sched.tick_once(start + timedelta(seconds=9))["actions"]
    for idx in range(1, 8):
        sched.tick_once(start + timedelta(seconds=30 * idx))
    assert publish.call_count == {"compute": 1, "publish": 2, "permanent": 4}[failure]
    assert quant.call_count == (2 if failure == "compute" else 1)
    assert not quant.call_args.kwargs["expect_ai"] and not ai.called
    assert rt.publish_event.call_count == int(failure != "permanent")
    if failure != "permanent":
        assert rt.publish_event.call_args.args[0]["slot"] == auction_scheduler.QUANT


def test_lost_owner_and_failed_hot_publication_are_not_done(monkeypatch):
    start = datetime(2026, 12, 8, 9, 25, 5)
    sched = auction_scheduler.CallAuctionScheduler(Mock(), Settings(), publish_path="test")
    rt = auction_scheduler.get_redis_runtime(sched.settings)
    monkeypatch.setattr(auction_scheduler, "publish_duckdb_snapshot", Mock(return_value=True))
    monkeypatch.setattr(auction_scheduler, "run_0925_quant_freeze", Mock(side_effect=[
        {"ok": False, "reason": "hot_cache_publish_failed"}, {"unchanged": True}
    ]))
    with monkeypatch.context() as context:
        context.setattr(rt, "renew_lease", Mock(return_value=False))
        result = sched._run_with_lock("FD_0920", "2026-12-08", lambda: {"captured": 2})
        assert result["reason"] == "lease_lost"
    monkeypatch.setattr(auction_scheduler, "run_0925_ai_enrichment", Mock(side_effect=[
        {"ok": False, "reason": "hot_cache_publish_failed"}, {"ok": True, "ai_status": "ready"}
    ]))
    sched.tick_once(start)
    assert not auction_scheduler.publish_duckdb_snapshot.called
    sched.tick_once(start + timedelta(seconds=10))
    assert sched._done_by_day["2026-12-08"] == {auction_scheduler.QUANT}
    sched.tick_once(start + timedelta(seconds=25))
    assert sched._done_by_day["2026-12-08"] == {auction_scheduler.QUANT, auction_scheduler.AI}
    assert auction_scheduler.publish_duckdb_snapshot.call_count == 2
