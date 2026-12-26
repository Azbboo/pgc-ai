"""Exercise cold-start timing and manual windows through the real Worker entry points."""

import json
import sys
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import fakeredis
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.market import sessions
from app.domains.strategy import evolution_startup
from app.domains.strategy import verification_service as verify
from app.domains.strategy.activation import POST_CLOSE
from app.infra.redis_client import RedisRuntime
from app.infra.worker_commands import dispatch
from app.storage.duckdb_client import DuckDBClient

from worker import main
from worker.config import WorkerSettings


def test_main_captures_launch_before_configuration_and_db(monkeypatch):
    started = datetime(2026, 12, 25, 15, 14, 59, 990000, tzinfo=sessions.CN)
    ready = started.replace(minute=15, second=0, microsecond=100000)
    clock = [started]
    db, api, scheduler = Mock(), Mock(), Mock()
    db.fetch_scalar.return_value = 20
    worker = WorkerSettings(
        _env_file=None,
        WORKER_ENABLE_INTEL_SCHEDULER=False,
        WORKER_ENABLE_AGENT_SCHEDULER=False,
        WORKER_ENABLE_KOL_SCHEDULER=False,
        WORKER_ENABLE_RESEARCH_QUEUE=False,
    )

    def settings():
        clock.append(ready)
        return api

    monkeypatch.setattr(sys, "argv", ["worker.main"])
    monkeypatch.setattr(main, "datetime", SimpleNamespace(now=lambda tz: clock[-1].astimezone(tz)))
    monkeypatch.setattr(main, "get_settings", settings)
    monkeypatch.setattr(main, "WorkerSettings", lambda: worker)
    monkeypatch.setattr(main, "init_db_for_settings", Mock(return_value=db))
    monkeypatch.setattr(main, "threading", SimpleNamespace(Event=lambda: Mock(is_set=lambda: True)))
    monkeypatch.setattr(main, "signal", Mock())
    monkeypatch.setattr(main, "repair_misclassified_bse_symbols", Mock(return_value={}))
    monkeypatch.setattr(main, "repair_and_retag_local_lhb_seats", Mock(return_value={}))
    monkeypatch.setattr(main, "build_strategy_scheduler", Mock(return_value=scheduler))
    for name in (
        "warn_calendar_expiry",
        "OpsWatchdog",
        "get_redis_runtime",
        "CrossMarketSync",
        "CallAuctionScheduler",
    ):
        monkeypatch.setattr(main, name, Mock())
    assert main.main() == 0 and clock[-1] == ready
    scheduler.start.assert_called_once_with(launched_at=started)
    assert evolution_startup.skip_startup(db, ready, **scheduler.start.call_args.kwargs)


def test_short_manual_redis_run_never_certifies_45_day_batch(monkeypatch):
    at = datetime(2026, 12, 25, 15, 17, tzinfo=sessions.CN)
    monkeypatch.setattr(sessions, "now_cn", lambda: at)
    monkeypatch.setattr(verify, "build_attribution_and_proposal", Mock(return_value=None))
    monkeypatch.setattr(verify, "release_os_memory", lambda: None)
    runtime = RedisRuntime()
    runtime._sync_client = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(main, "get_redis_runtime", lambda cfg: runtime)
    api = Settings(_env_file=None)
    worker = WorkerSettings(_env_file=None, DUCKDB_PUBLISH_PATH="")
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)

    def manual(days):
        dispatch(runtime, "strategy_evolution", {"days": days, "hydrate_remote": False})
        main._handle_worker_command(runtime.pop_worker_command(timeout_seconds=0), db, api, worker)
        assert runtime.command_history().items[0].state == "done"
        assert not verify._evo_lock.locked()
        rows = db.fetchall_tuples("SELECT summary_json FROM strategy_versions WHERE status='ACTIVE'")
        assert len(rows) == 6
        return [json.loads(raw) for (raw,) in rows]

    try:
        days = sessions.recent_sessions(at.date().isoformat(), 55)
        assert len(days) == 55
        db.executemany(
            """INSERT INTO screener_daily_snapshot VALUES
            (?, '600001.SH','样本',10,11,9.9,10,10,0,100000,2,1)""",
            [(day,) for day in days],
        )
        assert all(POST_CLOSE not in s for s in manual(10))
        for tick in (at.replace(minute=25), at.replace(hour=17, minute=0)):
            assert not evolution_startup.skip_startup(db, tick, launched_at=tick)
        for s in manual(50):
            assert s[POST_CLOSE]["window_days"] == 50 and s[POST_CLOSE]["run_evolution"] is True
        assert evolution_startup.skip_startup(db, tick, launched_at=tick)
        assert all(POST_CLOSE not in s for s in manual(10))
        assert not evolution_startup.skip_startup(db, tick, launched_at=tick)
    finally:
        db.close()
        runtime._sync_client.close()
