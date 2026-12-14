"""ADR-006 CallAuctionScheduler Time-Window Dispatch & Idempotency Tests."""

from __future__ import annotations

from datetime import datetime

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
        "run_0925_auction_pipeline",
        lambda *_a, **_kw: calls.append("FREEZE_0925") or {"ok": True},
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

    # Weekday 09:25:20 -> fires FREEZE_0925 once
    res2 = sched.tick_once(datetime(2026, 12, 8, 9, 25, 20))
    assert "FREEZE_0925" in res2["actions"]

    # Weekday 15:35:05 -> fires SETTLE_1535 once
    res3 = sched.tick_once(datetime(2026, 12, 8, 15, 35, 5))
    assert "SETTLE_1535" in res3["actions"]
    assert calls == ["FD_0920", "FREEZE_0925", "SETTLE", "CALIB"]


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
