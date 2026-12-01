"""Smoke tests for standalone services/quant-worker orchestration & API embedded-scheduler toggle."""

from __future__ import annotations

from worker.config import WorkerSettings, ensure_quant_api_importable
from worker.main import run_once

ensure_quant_api_importable()

from app.config import DEFAULT_SCHEMA_PATH, Settings  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402
from app.storage.seed_loader import seed_database_if_empty  # noqa: E402


def test_worker_run_once_offline_smoke(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "worker_smoke.duckdb", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)
    api_cfg = Settings(
        DUCKDB_PATH=str(tmp_path / "worker_smoke.duckdb"),
        ENABLE_EMBEDDED_SCHEDULERS=False,
    )
    worker_cfg = WorkerSettings(
        WORKER_ENABLE_MARKET_INGESTOR=True,
        WORKER_ENABLE_INTEL_SCHEDULER=True,
        WORKER_ENABLE_STRATEGY_SCHEDULER=False,
        WORKER_ENABLE_RULE_EVALUATOR=True,
    )
    summary = run_once(db, api_cfg, worker_cfg)
    assert summary["market"]["skipped"] is True
    assert summary["intel"]["skipped"] is True
    assert "rules" in summary
    assert api_cfg.enable_embedded_schedulers is False
    db.close()
