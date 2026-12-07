"""PGC-AI Standalone Background Worker Entrypoint.

Usage:
    python -m worker.main --once     # Execute one deterministic ingestion/audit pass and exit
    python -m worker.main            # Run continuous background schedulers until SIGINT/SIGTERM
"""

from __future__ import annotations

import argparse
import logging
import signal
import threading
from typing import Any

from worker.agent_scheduler import UnifiedAgentScheduler, run_agent_slot_sync
from worker.config import WorkerSettings, ensure_quant_api_importable
from worker.intel_scheduler import build_intel_scheduler, run_intel_sync_once
from worker.market_ingestor import run_market_ingest_once
from worker.rule_evaluator import evaluate_all_active_rules_from_latest_snapshot
from worker.strategy_scheduler import build_strategy_scheduler, run_strategy_verify_once

ensure_quant_api_importable()

from app.config import Settings, get_settings  # noqa: E402
from app.storage.duckdb_client import DuckDBClient, init_db_for_settings  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("pgc.worker.main")


def run_once(
    db: DuckDBClient,
    api_settings: Settings,
    worker_settings: WorkerSettings,
) -> dict[str, Any]:
    """Execute one coordinated pass across enabled worker modules."""
    summary: dict[str, Any] = {}
    if worker_settings.enable_market_ingestor:
        summary["market"] = run_market_ingest_once(
            db,
            api_settings,
            screener_days=worker_settings.screener_window_days,
        )
    if worker_settings.enable_intel_scheduler:
        summary["intel"] = run_intel_sync_once(db, api_settings)
    if worker_settings.enable_strategy_scheduler:
        summary["strategy"] = run_strategy_verify_once(db, api_settings)
    if worker_settings.enable_rule_evaluator:
        summary["rules"] = evaluate_all_active_rules_from_latest_snapshot(db)
    if worker_settings.enable_agent_scheduler:
        summary["agent_settlement"] = run_agent_slot_sync(
            db, api_settings, slot_kind="POSTMARKET_1525", offline_only=not api_settings.has_meoz_api_key()
        )
    return summary


def run_daemon(
    db: DuckDBClient,
    api_settings: Settings,
    worker_settings: WorkerSettings,
) -> None:
    """Run background schedulers in a single standalone worker process until signaled."""
    stop_event = threading.Event()

    def _handle_stop(signum: int, _frame: Any) -> None:
        logger.info("Received signal %s; shutting down quant-worker gracefully...", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    intel_sched = None
    strategy_sched = None
    agent_sched = None
    try:
        if worker_settings.enable_market_ingestor:
            run_market_ingest_once(
                db,
                api_settings,
                screener_days=worker_settings.screener_window_days,
            )
        if api_settings.has_meoz_api_key():
            if worker_settings.enable_intel_scheduler:
                intel_sched = build_intel_scheduler(db, api_settings)
                intel_sched.start()
            if worker_settings.enable_strategy_scheduler:
                strategy_sched = build_strategy_scheduler(db, api_settings)
                strategy_sched.start()
        else:
            logger.warning("MEOZ_API_KEY unset; running in passive standby mode.")
        if worker_settings.enable_agent_scheduler:
            agent_sched = UnifiedAgentScheduler(db, api_settings)
            agent_sched.start()

        logger.info("PGC-AI quant-worker started (poll=%ss).", worker_settings.market_poll_seconds)
        while not stop_event.wait(timeout=worker_settings.market_poll_seconds):
            if worker_settings.enable_market_ingestor:
                run_market_ingest_once(
                    db,
                    api_settings,
                    screener_days=worker_settings.screener_window_days,
                )
            if worker_settings.enable_rule_evaluator:
                evaluate_all_active_rules_from_latest_snapshot(db)
    finally:
        if intel_sched is not None:
            intel_sched.stop()
        if strategy_sched is not None:
            strategy_sched.stop()
        if agent_sched is not None:
            agent_sched.stop()
        logger.info("PGC-AI quant-worker stopped cleanly.")


def main() -> int:
    parser = argparse.ArgumentParser(description="PGC-AI standalone background worker.")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single coordinated ingestion/verification cycle and exit.",
    )
    args = parser.parse_args()

    api_settings = get_settings()
    api_settings.validate_security_posture()
    worker_settings = WorkerSettings()
    db = init_db_for_settings(api_settings)

    if args.once:
        res = run_once(db, api_settings, worker_settings)
        logger.info("Worker one-shot summary: %s", res)
        return 0

    run_daemon(db, api_settings, worker_settings)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
