"""Unit tests for `UnifiedAgentScheduler` time-slot routing in `quant-worker`."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from worker.agent_scheduler import UnifiedAgentScheduler
from worker.config import WorkerSettings, ensure_quant_api_importable
from worker.main import _effective_poll_seconds

ensure_quant_api_importable()

from app.config import DEFAULT_SCHEMA_PATH, Settings  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402
from app.storage.seed_loader import seed_database_if_empty  # noqa: E402

CN_TZ = ZoneInfo("Asia/Shanghai")


def test_agent_scheduler_skips_weekend_and_triggers_settlement(monkeypatch) -> None:
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)
    sched = UnifiedAgentScheduler(db, Settings())

    # Saturday -> never triggers
    sat = datetime(2026, 12, 5, 15, 30, tzinfo=CN_TZ)
    assert sched.tick_once(sat) == []

    # Weekday 15:30 -> triggers POSTMARKET_1525 once, idempotent on second tick
    called: list[str] = []

    def _fake_run(_db, _settings, *, slot_kind: str = "POSTMARKET_1730", offline_only: bool = False):
        called.append(slot_kind)
        return {"slot_kind": slot_kind, "ok": True}

    monkeypatch.setattr("worker.agent_scheduler.run_agent_slot_sync", _fake_run)
    wed = datetime(2026, 12, 2, 15, 30, tzinfo=CN_TZ)
    first = sched.tick_once(wed)
    second = sched.tick_once(wed)
    assert first == ["POSTMARKET_1525"]
    assert second == []
    assert called == ["POSTMARKET_1525"]


def test_auction_0926_waits_for_0925_freeze_and_intraday_poll_is_60s(monkeypatch) -> None:
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)
    sched = UnifiedAgentScheduler(db, Settings())
    called: list[str] = []
    monkeypatch.setattr(
        "worker.agent_scheduler.run_agent_slot_sync",
        lambda _db, _settings, *, slot_kind="POSTMARKET_1730", offline_only=False: called.append(slot_kind) or {"ok": True},
    )

    # 09:25:30 must NOT jump ahead of CallAuctionScheduler (09:25:15 freeze)
    assert sched.tick_once(datetime(2026, 12, 8, 9, 25, 30, tzinfo=CN_TZ)) == []
    # 09:26:05 fires AUCTION_0926 cleanly once
    assert sched.tick_once(datetime(2026, 12, 8, 9, 26, 5, tzinfo=CN_TZ)) == ["AUCTION_0926"]
    assert sched.tick_once(datetime(2026, 12, 8, 9, 27, 0, tzinfo=CN_TZ)) == []
    assert called == ["AUCTION_0926"]

    ws = WorkerSettings(market_poll_seconds=300, intraday_poll_seconds=60)
    assert _effective_poll_seconds(ws, now_cn=datetime(2026, 12, 8, 10, 0, tzinfo=CN_TZ)) == 60
    assert _effective_poll_seconds(ws, now_cn=datetime(2026, 12, 8, 15, 10, tzinfo=CN_TZ)) == 60
    assert _effective_poll_seconds(ws, now_cn=datetime(2026, 12, 8, 20, 0, tzinfo=CN_TZ)) == 300
    assert _effective_poll_seconds(ws, now_cn=datetime(2026, 12, 12, 10, 0, tzinfo=CN_TZ)) == 300
