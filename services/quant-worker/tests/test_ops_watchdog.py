"""Worker ops checks use isolated storage and never contact external services."""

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
from app.infra import redis_ops
from app.infra.redis_client import get_redis_runtime
from app.infra.secret_crypto import encrypt_secret
from app.schemas import IntradayFreshnessStatus
from app.storage.duckdb_client import DuckDBClient

from worker import ops_watchdog as ops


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
    get_redis_runtime(settings)._sync_client = redis
    ops.disk_usage.return_value = (92, 5)
    for now in [1000, 1299, 1300]:
        monkeypatch.setattr(redis_ops, "time", SimpleNamespace(time=lambda ts=now: ts))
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
