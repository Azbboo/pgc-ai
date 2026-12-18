"""ADR-006 CallAuctionScheduler Time-Window Dispatch & Idempotency Tests."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.infra.redis_keys import INTRADAY_EVENTS_CHANNEL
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
    monkeypatch.setattr(
        auction_scheduler, "publish_duckdb_snapshot", lambda *_: calls.append("publish") or True
    )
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
    monkeypatch.setattr(
        auction_scheduler, "publish_duckdb_snapshot", lambda *_: order.append("published") or True
    )
    monkeypatch.setattr(rt, "publish_event", lambda payload, **kw: order.append((payload, kw["channel"])))
    assert sched.tick_once(start)["actions"]["FD_0920"]["captured"] == 0
    assert not sched.tick_once(start + timedelta(seconds=9))["actions"] and not order
    assert sched.tick_once(start + timedelta(seconds=10))["actions"]["FD_0920"]["captured"] == 1
    assert frames.call_count == 2 and order[0] == "published"
    event, channel = order[1]
    assert channel == INTRADAY_EVENTS_CHANNEL
    assert event["type"] == "auction_snapshot_ready" and event["slot"] == "FD_0920"
    assert event["trade_date"] == "2026-12-08" and event["ts"]


@pytest.mark.parametrize("failure", ["compute", "publish", "permanent"])
def test_bounded_post_open_catchup_and_publish_retry(monkeypatch, failure):
    start = datetime(2026, 12, 8, 9, 31)
    data = {"ok": True, "is_frozen": False, "candidate_count": 1}
    quant = Mock(side_effect=[{"ok": False}, data] if failure == "compute" else None, return_value=data)
    publish = Mock(
        side_effect=[False, True] if failure == "publish" else None, return_value=failure != "permanent"
    )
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
    monkeypatch.setattr(
        auction_scheduler,
        "run_0925_quant_freeze",
        Mock(side_effect=[{"ok": False, "reason": "hot_cache_publish_failed"}, {"unchanged": True}]),
    )
    with monkeypatch.context() as context:
        context.setattr(rt, "renew_lease", Mock(return_value=False))
        result = sched._run_with_lock("FD_0920", "2026-12-08", lambda: {"captured": 2})
        assert result["reason"] == "lease_lost"
    monkeypatch.setattr(
        auction_scheduler,
        "run_0925_ai_enrichment",
        Mock(
            side_effect=[
                {"ok": False, "reason": "hot_cache_publish_failed"},
                {"ok": True, "ai_status": "ready"},
            ]
        ),
    )
    sched.tick_once(start)
    assert not auction_scheduler.publish_duckdb_snapshot.called
    sched.tick_once(start + timedelta(seconds=10))
    assert sched._done_by_day["2026-12-08"] == {auction_scheduler.QUANT}
    sched.tick_once(start + timedelta(seconds=25))
    assert sched._done_by_day["2026-12-08"] == {auction_scheduler.QUANT, auction_scheduler.AI}
    assert auction_scheduler.publish_duckdb_snapshot.call_count == 2


@pytest.mark.parametrize("first", [False, OSError(), None])
@pytest.mark.parametrize("recovers", [True, False])
def test_retry_publication_alone_after_collection_closes(monkeypatch, first, recovers):
    start = datetime(2026, 12, 8, 9, 29, 47)
    td = start.date().isoformat()
    slot = auction_scheduler.QUANT
    quant = Mock(return_value={"ok": True, "candidate_count": 5, "is_frozen": True})
    ai = Mock(side_effect=AssertionError)
    publish = Mock(side_effect=[first] + [recovers] * 8)
    monkeypatch.setattr(auction_scheduler, "run_0925_quant_freeze", quant)
    monkeypatch.setattr(auction_scheduler, "run_0925_ai_enrichment", ai)
    monkeypatch.setattr(auction_scheduler, "expire_pending_auction", lambda *a, **kw: {"ok": True})
    monkeypatch.setattr(auction_scheduler, "publish_duckdb_snapshot", publish)
    sched = auction_scheduler.CallAuctionScheduler(Mock(), Settings(), publish_path="test")
    rt = auction_scheduler.get_redis_runtime(sched.settings)
    monkeypatch.setattr(rt, "publish_event", Mock())

    sched.tick_once(start)
    assert (td, slot) in sched._pending_publish and slot not in sched._done_by_day[td]
    sched.tick_once(start + timedelta(seconds=9))
    assert publish.call_count == 1 and not rt.publish_event.called
    sched.tick_once(start + timedelta(seconds=15))
    assert publish.call_count == 2
    for i in range(1, 7):
        sched.tick_once(start + timedelta(seconds=15 + i * 10))
    quant.assert_called_once()
    ai.assert_not_called()
    assert publish.call_count == (2 if recovers else 4)
    assert (slot in sched._done_by_day[td]) is recovers
    if recovers:
        assert (td, slot) not in sched._pending_publish
        rt.publish_event.assert_called_once()
        event = rt.publish_event.call_args.args[0]
        assert (event["type"], event["trade_date"], event["slot"]) == ("auction_snapshot_ready", td, slot)
    else:
        rt.publish_event.assert_not_called()


@pytest.mark.parametrize("published", [True, False, None, OSError()])
def test_manual_auction_forwarded_only_after_successful_snapshot(monkeypatch, published):
    from app.ws.intraday_flash import _pubsub_forwarder

    from worker import main

    cfg = Settings()
    runtime = main.get_redis_runtime(cfg)
    monkeypatch.setattr(runtime, "record_command", Mock())
    events = []
    td = "2026-12-04"

    def publish(*_):
        assert not events
        if isinstance(published, Exception):
            raise published
        return published

    monkeypatch.setattr(
        runtime, "publish_event", lambda payload, **kw: events.append((kw["channel"], payload))
    )
    monkeypatch.setattr(main, "publish_duckdb_snapshot", publish)
    monkeypatch.setattr(
        main,
        "run_0925_auction_pipeline",
        Mock(
            return_value={
                "ok": True,
                "trade_date": td,
                "candidate_count": 5,
                "is_frozen": False,
            }
        ),
    )
    main._handle_worker_command(
        {"action": "auction_run"}, Mock(), cfg, SimpleNamespace(duckdb_publish_path="test")
    )

    async def source():
        for channel, event in events:
            assert channel == main.INTRADAY_EVENTS_CHANNEL
            yield channel, event

    sent = AsyncMock()
    stream = SimpleNamespace(socket=SimpleNamespace(send_json=sent))
    dirty = asyncio.Event()
    asyncio.run(_pubsub_forwarder(source(), stream, "", "", dirty))
    assert dirty.is_set() is (published is True)
    if published is True:
        sent.assert_awaited_once()
        frame = sent.await_args.args[0]
        assert frame["type"] == "auction_snapshot_ready" and frame["trade_date"] == td
        assert frame["slot"] == "auction_run" and frame["ts"]
    else:
        assert not events
        sent.assert_not_awaited()


def test_manual_snapshot_is_readable_when_notification_arrives(monkeypatch, tmp_path):
    from worker import main

    cfg = Settings()
    rt = main.get_redis_runtime(cfg)
    monkeypatch.setattr(rt, "record_command", Mock())
    target = tmp_path / "reader.duckdb"
    writer = DuckDBClient(tmp_path / "writer.duckdb", DEFAULT_SCHEMA_PATH)
    td = "2026-12-04"
    observed = []

    def collect(db, _cfg, **kwargs):
        db.execute(
            """INSERT INTO daily_auction(trade_date,symbol,m_price,auc_vol,auc_amt,auc_pct_chg)
               VALUES (?, '600410.SH', 10.3, 10000, 150000000, 3)""",
            [td],
        )
        return {"ok": True, "trade_date": td, "candidate_count": 1, "is_frozen": False}

    def notified(event, **kw):
        if event["type"] != "auction_snapshot_ready":
            return
        reader = DuckDBClient(target, DEFAULT_SCHEMA_PATH, read_only=True)
        try:
            observed.append(
                reader.fetch_scalar(
                    "SELECT m_price FROM daily_auction WHERE trade_date=?", [event["trade_date"]]
                )
            )
        finally:
            reader.close()

    monkeypatch.setattr(rt, "publish_event", notified)
    monkeypatch.setattr(main, "run_0925_auction_pipeline", collect)
    try:
        main._handle_worker_command(
            {"action": "auction_run", "trade_date": td},
            writer,
            cfg,
            SimpleNamespace(duckdb_publish_path=str(target)),
        )
        assert observed == [10.3]
        assert rt.record_command.call_args.kwargs["published"] is True
    finally:
        writer.close()
