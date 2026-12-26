"""The startup guard belongs to the daemon, never to the queued admin command."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import fakeredis
import pytest
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.market import sessions
from app.domains.strategy import repository
from app.domains.strategy import verification_service as verify
from app.infra.redis_client import RedisRuntime
from app.infra.worker_commands import dispatch
from app.storage.duckdb_client import DuckDBClient

from worker import main
from worker.config import WorkerSettings


def test_daemon_ingestion_cannot_hide_intraday_launch(monkeypatch):
    started = datetime(2026, 12, 25, 15, 14, tzinfo=sessions.CN)
    ready = started.replace(minute=17)
    now = [started]
    db, api = Mock(), Mock()
    db.fetch_scalar.return_value = 20
    worker = WorkerSettings(
        _env_file=None,
        WORKER_ENABLE_INTEL_SCHEDULER=False,
        WORKER_ENABLE_AGENT_SCHEDULER=False,
        WORKER_ENABLE_KOL_SCHEDULER=False,
        WORKER_ENABLE_RESEARCH_QUEUE=False,
    )
    scheduler = main.build_strategy_scheduler(db, api)
    monkeypatch.setattr(
        scheduler._stop_event, "wait", lambda s: scheduler._stop_event.set() if s == 60 else False
    )

    def thread(*, target, args=(), **kwargs):
        return SimpleNamespace(start=lambda: target(*args), is_alive=lambda: False)

    monkeypatch.setattr(verify, "threading", SimpleNamespace(Thread=thread))
    monkeypatch.setattr(main, "threading", SimpleNamespace(Event=lambda: Mock(is_set=lambda: True)))
    monkeypatch.setattr(main, "signal", Mock())
    monkeypatch.setattr(main, "datetime", SimpleNamespace(now=lambda tz: now[-1].astimezone(tz)))
    monkeypatch.setattr(verify, "datetime", main.datetime)
    monkeypatch.setattr(sessions, "now_cn", lambda: now[-1])
    monkeypatch.setattr(main, "repair_misclassified_bse_symbols", Mock(return_value={}))
    monkeypatch.setattr(main, "repair_and_retag_local_lhb_seats", Mock(return_value={}))
    monkeypatch.setattr(main, "build_strategy_scheduler", Mock(return_value=scheduler))
    monkeypatch.setattr(
        main, "OpsWatchdog", Mock(return_value=Mock(ingest=lambda *a, **kw: now.append(ready)))
    )
    monkeypatch.setattr(main, "get_redis_runtime", Mock())
    monkeypatch.setattr(main, "CrossMarketSync", Mock())
    monkeypatch.setattr(main, "CallAuctionScheduler", Mock())
    run = Mock(return_value={"ok": True})
    monkeypatch.setattr(verify, "sync_and_verify_strategy_arena", run)
    main.run_daemon(db, api, worker)
    assert now[-1] == ready and run.call_count == 0


@pytest.mark.parametrize("hour", [10, 17])
def test_skipped_startup_leaves_lock_free_for_manual_evolution(monkeypatch, hour):
    at = datetime(2026, 12, 25, hour, 30, tzinfo=sessions.CN)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=UTC):
            return at.astimezone(tz)

    monkeypatch.setattr(verify, "datetime", Clock)
    monkeypatch.setattr(repository, "datetime", Clock)
    monkeypatch.setattr(sessions, "now_cn", lambda: at)
    monkeypatch.setattr(verify, "build_attribution_and_proposal", Mock(return_value=None))
    monkeypatch.setattr(verify, "release_os_memory", lambda: None)
    runtime = RedisRuntime()
    runtime._sync_client = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(main, "get_redis_runtime", lambda cfg: runtime)
    api = Settings(_env_file=None)
    worker = WorkerSettings(_env_file=None, DUCKDB_PUBLISH_PATH="")
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        db.execute("""INSERT INTO screener_daily_snapshot VALUES
            ('2026-12-25','600001.SH','样本',10,11,9.9,10,10,0,100000,2,1)""")
        if hour == 17:
            assert verify.sync_and_verify_strategy_arena(db)["strategies_verified"] == 6
        scheduler = main.build_strategy_scheduler(db, api)
        monkeypatch.setattr(
            scheduler._stop_event,
            "wait",
            lambda seconds: scheduler._stop_event.set() if seconds == 60 else False,
        )
        startup = Mock(return_value={"ok": True})
        monkeypatch.setattr(verify, "sync_and_verify_strategy_arena", startup)
        scheduler._run_loop()
        assert not repository._evo_lock.locked()

        locks = []
        original = verify._run_track_verification

        def observe(*args, **kwargs):
            locks.append((repository._evo_lock.locked(), kwargs["run_evolution"], kwargs["force_rescan"]))
            return original(*args, **kwargs)

        monkeypatch.setattr(verify, "_run_track_verification", observe)
        dispatch(runtime, "strategy_evolution", {"hydrate_remote": False, "force_rescan": True})
        cmd = runtime.pop_worker_command(timeout_seconds=0)
        main._handle_worker_command(cmd, db, api, worker)
        assert runtime.command_history().items[0].state == "done"
        assert locks == [(True, True, True)] * 2 and not repository._evo_lock.locked()
        assert startup.call_count == 0
    finally:
        db.close()
        runtime._sync_client.close()
