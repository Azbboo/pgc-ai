"""Tests for Worker atomic snapshot publishing, command queue handling, and zero-price rule guard."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from worker.config import WorkerSettings, ensure_quant_api_importable
from worker.main import _handle_worker_command, run_once
from worker.rule_evaluator import evaluate_all_active_rules_from_latest_snapshot

ensure_quant_api_importable()

from app.config import DEFAULT_SCHEMA_PATH, Settings  # noqa: E402
from app.infra.redis_client import RedisRuntime, get_redis_runtime, reset_redis_runtime  # noqa: E402
from app.services.monitor_service import create_monitor_rule  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402
from app.storage.seed_loader import seed_database_if_empty  # noqa: E402


def test_worker_run_once_and_command_publishes_atomic_snapshot(tmp_path: Path) -> None:
    reset_redis_runtime(None)
    src_db = tmp_path / "worker_write.duckdb"
    pub_db = tmp_path / "api_read.duckdb"
    db = DuckDBClient(src_db, DEFAULT_SCHEMA_PATH)
    reader = DuckDBClient(pub_db, DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        seed_database_if_empty(db, force=True)
        api_cfg = Settings(
            DUCKDB_PATH=str(src_db),
            ENABLE_EMBEDDED_SCHEDULERS=False,
        )
        worker_cfg = WorkerSettings(
            DUCKDB_PUBLISH_PATH=str(pub_db),
            WORKER_ENABLE_MARKET_INGESTOR=True,
            WORKER_ENABLE_INTEL_SCHEDULER=False,
            WORKER_ENABLE_STRATEGY_SCHEDULER=False,
            WORKER_ENABLE_RULE_EVALUATOR=True,
        )
        summary = run_once(db, api_cfg, worker_cfg)
        assert summary["snapshot_published"] is True
        assert pub_db.is_file()
        assert not Path(f"{pub_db}.wal").exists()
        assert reader.fetch_scalar("SELECT COUNT(*) FROM stock_directory") >= 10

        rt = get_redis_runtime(api_cfg)
        queued = rt.enqueue_worker_command("screener_refresh", {"days": 10})
        assert queued["action"] == "screener_refresh"
        popped = rt.pop_worker_command()
        assert popped is not None and popped["action"] == "screener_refresh"
        _handle_worker_command(popped, db, api_cfg, worker_cfg)
        assert not Path(f"{pub_db}.wal").exists()
    finally:
        reader.close()
        db.close()
        reset_redis_runtime(None)


def test_worker_rule_evaluator_skips_non_positive_snapshot_close(tmp_path: Path) -> None:
    rt = RedisRuntime("")
    reset_redis_runtime(rt)
    db = DuckDBClient(tmp_path / "worker_rules.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        create_monitor_rule(
            db,
            "worker-zero-user",
            "600410.SH",
            "华胜天成",
            "STOP_LOSS",
            12.0,
        )
        db.execute(
            """
            INSERT OR REPLACE INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
            VALUES ('2026-12-07', '600410.SH', '华胜天成', 0.0, 0.0, 0.0, 0.0, 12.5, 0.0, 0, 0.0)
            """
        )
        sample_time = datetime.fromisoformat("2026-12-07T10:00:00+08:00")
        rt.set_json("pgc:screener:last_sync:2026-12-07", {
            "trade_date": "2026-12-07", "ts": sample_time.timestamp(), "is_closed_final": False,
            "verified_symbols": ["600410.SH"],
        })
        res = evaluate_all_active_rules_from_latest_snapshot(db, now_cn=sample_time)
        assert res["users_checked"] == 1
        assert res["alerts_triggered"] == 0
    finally:
        db.close()
        reset_redis_runtime(None)
