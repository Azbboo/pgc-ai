"""Worker ops checks use isolated storage and never contact external services."""

import errno
from types import SimpleNamespace
from unittest.mock import Mock

import fakeredis
import pytest
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.admin.ops_alerts import OpsAlertConfig, OpsAlertTestResponse
from app.domains.admin.settings_store import (
    KEY_OPS_ALERT_CONFIG,
    KEY_OPS_ALERT_LAST_EVENT,
    get_setting,
    set_setting,
)
from app.infra import redis_client, redis_ops
from app.infra.redis_client import get_redis_runtime
from app.infra.secret_crypto import encrypt_secret
from app.schemas import IntradayFreshnessStatus
from app.storage.duckdb_client import DuckDBClient

from worker import main, market_ingestor
from worker import ops_watchdog as ops
from worker.config import WorkerSettings


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    db = DuckDBClient(tmp_path / "ops.duckdb", DEFAULT_SCHEMA_PATH)
    settings = Settings(_env_file=None, DUCKDB_PATH=str(db.db_path), REDIS_URL="")
    config = OpsAlertConfig(
        enabled=True,
        webhook_url_enc=encrypt_secret("https://example.org", settings=settings),
        cooldown_minutes=5,
        disk_threshold_pct=90,
        stale_threshold_minutes=10,
    )
    set_setting(db, KEY_OPS_ALERT_CONFIG, config.model_dump())
    send = Mock(return_value=OpsAlertTestResponse(ok=True, status_code=200, message="已发送"))
    monkeypatch.setattr(ops, "send_ops_webhook", send)
    monkeypatch.setattr(ops, "disk_usage", Mock(return_value=(45, 23)))
    monkeypatch.setattr(
        ops,
        "intraday_freshness",
        Mock(
            return_value=IntradayFreshnessStatus(
                status="closed",
                is_trading_session=False,
            )
        ),
    )
    try:
        yield db, settings, send
    finally:
        db.close()


@pytest.mark.parametrize("config", [{"enabled": True}, {"enabled": False, "webhook_url_enc": "enc:v1:"}])
def test_disabled_or_missing_webhook(desk, config):
    db, settings, send = desk
    set_setting(db, KEY_OPS_ALERT_CONFIG, config)
    ops.run_ops_watchdog(db, settings, consecutive_ingest_failures=3)
    ops.disk_usage.assert_not_called()
    ops.intraday_freshness.assert_not_called()
    send.assert_not_called()


def test_disk_threshold_and_redis_cooldown(desk):
    db, settings, send = desk
    redis = fakeredis.FakeRedis(decode_responses=True)
    get_redis_runtime(settings)._sync_client = redis
    ops.disk_usage.return_value = (90, 4)
    for _ in range(2):
        ops.run_ops_watchdog(db, settings, consecutive_ingest_failures=0)
    assert send.call_count == 1 and send.call_args.kwargs["alert_key"] == "disk_high"
    key = "pgc:ops:alert:cooldown:disk_high"
    assert redis.get(key) == "1" and 295 <= redis.ttl(key) <= 300
    last = get_setting(db, KEY_OPS_ALERT_LAST_EVENT)
    assert last["last_alert_at"] and last["last_alert_title"] == send.call_args.kwargs["title"]


@pytest.mark.parametrize(
    "active,status,age,expected",
    [
        (False, "closed", None, False),
        (False, "stale", 720, False),
        (True, "stale", 599, False),
        (True, "stale", 600, True),
        (True, "live", 610, False),
        (True, "stale", None, True),
    ],
)
def test_only_stale_in_trading_session(desk, active, status, age, expected):
    db, settings, send = desk
    ops.intraday_freshness.return_value = IntradayFreshnessStatus(
        is_trading_session=active,
        status=status,
        stale_seconds=age,
    )
    ops.run_ops_watchdog(db, settings, consecutive_ingest_failures=2)
    assert send.called is expected
    if expected:
        assert send.call_args.kwargs["alert_key"] == "intraday_stale"


def test_cooldown_fallback_is_per_key_and_expires(desk, monkeypatch):
    db, settings, send = desk
    redis = Mock()
    redis.set.side_effect = ConnectionError
    redis.setex.side_effect = ConnectionError
    get_redis_runtime(settings)._sync_client = redis
    ops.disk_usage.return_value = (92, 5)
    for now in [1000, 1180, 1299, 1300]:
        clock = SimpleNamespace(time=lambda ts=now: ts)
        monkeypatch.setattr(redis_ops, "time", clock)
        monkeypatch.setattr(redis_client, "time", clock)
        ops.run_ops_watchdog(db, settings, consecutive_ingest_failures=3)
    assert [c.kwargs["alert_key"] for c in send.call_args_list] == ["disk_high", "ingest_failures"] * 2


def test_consecutive_ingest_failure_count_and_recovery(desk):
    db, settings, send = desk
    watchdog = ops.OpsWatchdog(
        Mock(
            side_effect=[
                RuntimeError,
                {"window": {"synced": False}},
                {"ok": False},
                {"skipped": True},
                {"window": {"synced": True}},
            ]
        )
    )
    for expected in [1, 2, 3]:
        watchdog.ingest()
        assert watchdog.consecutive_ingest_failures == expected
    watchdog.tick(db, settings, 0)
    assert send.call_count == 1 and send.call_args.kwargs["alert_key"] == "ingest_failures"
    watchdog.ingest()
    assert watchdog.consecutive_ingest_failures == 3
    watchdog.ingest()
    assert watchdog.consecutive_ingest_failures == 0
    watchdog.tick(db, settings, 299)
    ops.intraday_freshness.assert_called_once()
    watchdog.tick(db, settings, 300)
    assert ops.intraday_freshness.call_count == 2


def test_failed_delivery_keeps_previous_event(desk):
    db, settings, send = desk
    send.return_value = OpsAlertTestResponse(ok=False, status_code=None, message="发送失败")
    ops.run_ops_watchdog(db, settings, consecutive_ingest_failures=3)
    assert get_setting(db, KEY_OPS_ALERT_LAST_EVENT) is None


def test_failed_delivery_retries_before_success_cooldown(desk, monkeypatch):
    db, settings, send = desk
    clock = SimpleNamespace(time=Mock())
    monkeypatch.setattr(redis_ops, "time", clock)
    monkeypatch.setattr(redis_client, "time", clock)
    config = ops.load_ops_alert_config(db)
    config.cooldown_minutes = 15
    set_setting(db, KEY_OPS_ALERT_CONFIG, config.model_dump())
    failure = OpsAlertTestResponse(ok=False, status_code=None, message="接收失败")
    send.side_effect = [failure, send.return_value, send.return_value]
    for now, attempts in [(1000, 1), (1179, 1), (1180, 2), (2079, 2), (2080, 3)]:
        clock.time.return_value = now
        ops.run_ops_watchdog(db, settings, consecutive_ingest_failures=3)
        assert send.call_count == attempts
        assert bool(get_setting(db, KEY_OPS_ALERT_LAST_EVENT)) == (attempts > 1)


def test_failed_delivery_uses_short_redis_reservation(desk):
    db, settings, send = desk
    redis = fakeredis.FakeRedis(decode_responses=True)
    get_redis_runtime(settings)._sync_client = redis
    send.return_value = OpsAlertTestResponse(ok=False, status_code=503, message="发送失败")
    for _ in range(2):
        ops.run_ops_watchdog(db, settings, consecutive_ingest_failures=3)
    assert send.call_count == 1
    assert 175 <= redis.ttl("pgc:ops:alert:cooldown:ingest_failures") <= 180


@pytest.mark.parametrize("ingest", [True, False])
def test_daemon_survives_full_disk_and_keeps_watchdog_schedule(desk, monkeypatch, caplog, ingest):
    db, settings, send = desk
    worker = WorkerSettings(
        _env_file=None, DUCKDB_PUBLISH_PATH=str(db.db_path.with_name("snapshot.duckdb")),
        WORKER_DUCKDB_PUBLISH_INTERVAL_SECONDS=300, WORKER_ENABLE_MARKET_INGESTOR=ingest,
        WORKER_ENABLE_AGENT_SCHEDULER=False, WORKER_ENABLE_KOL_SCHEDULER=False,
        WORKER_ENABLE_INTRADAY_TIMELINE=False, WORKER_ENABLE_RULE_EVALUATOR=False,
        WORKER_ENABLE_RESEARCH_CHECKS=False, WORKER_ENABLE_RESEARCH_QUEUE=False,
    )
    times = [1, 301, 302, 601, 602, 901]
    stop = Mock()
    stop.is_set.side_effect = [False] * len(times) + [True]
    stop.wait.return_value = False
    now = 0
    attempts = []

    def advance(**kwargs):
        nonlocal now
        now = times.pop(0)

    def full_disk(client, path):
        assert client is db and path == worker.duckdb_publish_path
        attempts.append(now)
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(main, "threading", SimpleNamespace(Event=lambda: stop))
    monkeypatch.setattr(main, "time", SimpleNamespace(monotonic=lambda: now, time=lambda: now))
    monkeypatch.setattr(main, "signal", Mock())
    monkeypatch.setattr(main, "CallAuctionScheduler", Mock())
    monkeypatch.setattr(main, "_effective_poll_seconds", lambda _: 600)
    monkeypatch.setattr(main, "repair_misclassified_bse_symbols", Mock(return_value={}))
    monkeypatch.setattr(main, "repair_and_retag_local_lhb_seats", Mock(return_value={}))
    monkeypatch.setattr(main, "publish_duckdb_snapshot", full_disk)
    monkeypatch.setattr(market_ingestor, "ensure_starter_directory", Mock())
    monkeypatch.setattr(get_redis_runtime(settings), "pop_worker_command", advance)
    ops.disk_usage.return_value = (100, 0)
    main.run_daemon(db, settings, worker)
    assert attempts == [0, 301, 601, 901]
    assert caplog.text.count("DuckDB publish failed (disk/IO error)") == len(attempts)
    assert ops.disk_usage.call_count == 4
    assert send.call_count == 1 and send.call_args.kwargs["alert_key"] == "disk_high"
