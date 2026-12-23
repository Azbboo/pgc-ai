"""Regression tests for ADR-007 Phase 1 quant-worker `backfill_250d` command support."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.storage.duckdb_client import DuckDBClient

from worker.config import WorkerSettings
from worker.main import _handle_worker_command
from worker.market_ingestor import run_wide_backfill_once


def test_worker_handles_backfill_250d_command(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "worker_bf250.duckdb", DEFAULT_SCHEMA_PATH)
    api_cfg = Settings()
    w_cfg = WorkerSettings()

    with patch("worker.main.run_wide_backfill_once") as mock_bf:
        _handle_worker_command({"action": "backfill_250d"}, db, api_cfg, w_cfg)

    mock_bf.assert_called_once()
    kwargs = mock_bf.call_args.kwargs
    assert kwargs["days"] == 250
    db.close()


@pytest.mark.parametrize("force", [False, True])
def test_run_wide_backfill_once_supports_250_days(tmp_path, force) -> None:
    db = DuckDBClient(tmp_path / "worker_bf250_run.duckdb", DEFAULT_SCHEMA_PATH)
    api_cfg = Settings(MEOZ_API_KEY="test-key-redacted")

    with (
        patch("worker.market_ingestor.ensure_screener_window", return_value={"synced": True, "latest_trade_date": "2026-12-04"}) as mock_win,
        patch("worker.market_ingestor.get_redis_runtime") as mock_rt,
        patch("worker.market_ingestor.clear_bundle_cache") as clear,
        patch("worker.market_ingestor.gc.collect") as collect,
    ):
        res = run_wide_backfill_once(db, api_cfg, days=250, **({"force": True} if force else {}))
    clear.assert_called_once()
    collect.assert_called_once()

    assert res["skipped"] is False
    assert res["target_days"] == 250
    assert res["action"] == "backfill_250d"
    mock_win.assert_called_once_with(db, days=250, force=force, settings=api_cfg, refresh_latest=True)
    mock_rt.return_value.publish_event.assert_called_once()
    db.close()
