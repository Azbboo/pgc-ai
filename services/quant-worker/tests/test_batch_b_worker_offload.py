"""Batch B4 tests for quant-worker DuckDB publish throttling (300s) and 120d wide backfill command."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from worker import main as worker_main
from worker import market_ingestor
from worker.config import WorkerSettings, ensure_quant_api_importable

ensure_quant_api_importable()

from app.config import DEFAULT_SCHEMA_PATH, Settings  # noqa: E402
from app.infra.redis_client import RedisRuntime  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402


def test_should_publish_duckdb_snapshot_interval() -> None:
    ws = WorkerSettings(WORKER_DUCKDB_PUBLISH_INTERVAL_SECONDS=300)  # type: ignore[call-arg]
    assert worker_main.should_publish_duckdb_snapshot(160.0, 100.0, ws) is False
    assert worker_main.should_publish_duckdb_snapshot(399.9, 100.0, ws) is False
    assert worker_main.should_publish_duckdb_snapshot(400.0, 100.0, ws) is True


def test_market_ingest_decouples_redis_push_from_duckdb_publish(monkeypatch: Any, tmp_path: Path) -> None:
    db = DuckDBClient(tmp_path / "worker_b4.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        cfg = Settings(meoz_api_key="test-key-b4")  # type: ignore[arg-type]
        rt = RedisRuntime(redis_url="")
        published_calls: list[str] = []

        monkeypatch.setattr(market_ingestor, "get_redis_runtime", lambda _s: rt)
        monkeypatch.setattr(market_ingestor, "sync_directory_if_stale", lambda _db, settings=None: {"synced": False})
        monkeypatch.setattr(
            market_ingestor,
            "ensure_screener_window",
            lambda _db, days=10, force=False, settings=None: {
                "synced": True,
                "latest_trade_date": "2026-12-10",
                "daily_days_fetched": 1,
            },
        )
        monkeypatch.setattr(
            market_ingestor,
            "publish_duckdb_snapshot",
            lambda _db, target: published_calls.append(target) or True,
        )

        # 60s intraday pass: publish_duckdb=False -> Redis hot meta updated, NO full-file DuckDB copy
        res_fast = market_ingestor.run_market_ingest_once(
            db,
            cfg,
            screener_days=10,
            publish_path="/tmp/fake_pub.duckdb",
            publish_duckdb=False,
        )
        assert res_fast["duckdb_published"] is False
        assert published_calls == []
        meta = rt.get_json(market_ingestor.LIVE_SNAPSHOT_META_KEY)
        assert isinstance(meta, dict) and meta["trade_date"] == "2026-12-10"

        # 300s publish pass: publish_duckdb=True -> full-file DuckDB snapshot published once
        res_pub = market_ingestor.run_market_ingest_once(
            db,
            cfg,
            screener_days=10,
            publish_path="/tmp/fake_pub.duckdb",
            publish_duckdb=True,
        )
        assert res_pub["duckdb_published"] is True
        assert published_calls == ["/tmp/fake_pub.duckdb"]
    finally:
        db.close()


@pytest.mark.parametrize("backfill", [0, 300])
def test_market_ingestor_preserves_quote_time_across_backfill_and_publish(monkeypatch, backfill):
    rt = RedisRuntime(redis_url="")
    settings = Mock()
    settings.has_meoz_api_key.return_value = True
    clock = Mock()
    observed = datetime(2026, 12, 17, 2, 30, tzinfo=UTC)
    monkeypatch.setattr(market_ingestor, "datetime", clock)
    monkeypatch.setattr(market_ingestor, "get_redis_runtime", lambda _: rt)
    monkeypatch.setattr(market_ingestor, "ensure_starter_directory", Mock())
    monkeypatch.setattr(market_ingestor, "sync_directory_if_stale", Mock(return_value={}))

    def publish(*_):
        clock.now.return_value += timedelta(seconds=600)
        return True

    clock.now.return_value = observed - timedelta(seconds=1 if backfill else 0)

    def fetch(*_, **kwargs):
        result = {"synced": True, "latest_trade_date": "2026-12-17", "daily_days_fetched": 1}
        if backfill:
            result["quotes_observed_at"] = observed.isoformat()
            clock.now.return_value = observed + timedelta(seconds=backfill)
        return result

    monkeypatch.setattr(market_ingestor, "ensure_screener_window", fetch)
    market_ingestor.run_market_ingest_once(Mock(), settings, publish_path="snapshot", publisher=publish)
    meta = rt.get_json(market_ingestor.LIVE_SNAPSHOT_META_KEY)
    assert meta["quotes_observed_at"] == observed.isoformat()
    assert meta["updated_at"] == (observed + timedelta(seconds=backfill + 600)).isoformat()


def test_backfill_120d_worker_command_dispatch(monkeypatch: Any, tmp_path: Path) -> None:
    db = DuckDBClient(tmp_path / "worker_b4_cmd.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        cfg = Settings(meoz_api_key="test-key-b4")  # type: ignore[arg-type]
        ws = WorkerSettings(WORKER_WIDE_BACKFILL_DAYS=120, DUCKDB_PUBLISH_PATH="/tmp/pub_bf.duckdb")  # type: ignore[call-arg]
        captured: dict[str, Any] = {}

        def _fake_backfill(_db: Any, _settings: Any, *, days: int = 120, publish_path: str = "") -> dict[str, Any]:
            captured["days"] = days
            captured["publish_path"] = publish_path
            return {"skipped": False, "target_days": days}

        monkeypatch.setattr(worker_main, "run_wide_backfill_once", _fake_backfill)
        worker_main._handle_worker_command({"action": "backfill_120d"}, db, cfg, ws)
        assert captured == {"days": 120, "publish_path": "/tmp/pub_bf.duckdb"}
    finally:
        db.close()
