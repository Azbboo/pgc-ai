"""Run background schedulers with python -m worker.main, or pass --once for one cycle."""

from __future__ import annotations

import time

if __name__ == "__main__":
    _CLI_LAUNCH = time.time()  # Even importing schedulers can cross the trading boundary.

import argparse
import asyncio
import gc
import logging
import signal
import threading
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from worker.agent_scheduler import UnifiedAgentScheduler, run_agent_slot_sync
from worker.auction_publication import publish_auction_snapshot
from worker.auction_scheduler import CallAuctionScheduler
from worker.config import WorkerSettings, ensure_quant_api_importable
from worker.cross_market_sync import CrossMarketSync
from worker.discovery_checks import evaluate_market_shifts
from worker.intel_scheduler import build_intel_scheduler, run_intel_sync_once
from worker.intraday_timeline_runner import run_intraday_timeline_tick, settle_once
from worker.kol_scheduler import KolReviewScheduler, run_kol_backfill_once, run_kol_sync_once
from worker.market_ingestor import run_market_ingest_once, run_wide_backfill_once
from worker.ops_watchdog import OpsWatchdog
from worker.research_checks import evaluate_research_tracking
from worker.research_queue import ResearchScheduler, check_once
from worker.rule_evaluator import evaluate_all_active_rules_from_latest_snapshot
from worker.strategy_scheduler import build_strategy_scheduler, run_strategy_verify_once
from worker.thesis_notices import check_releases

ensure_quant_api_importable()

from app.config import Settings, get_settings  # noqa: E402
from app.connectors.sync_meoz_daily import sync_rolling_20d_from_meoz  # noqa: E402
from app.domains.admin.command_results import classify  # noqa: E402
from app.domains.auction import (  # noqa: E402
    backfill_cold_start_outcomes,
    backfill_theme_auction_daily,
    recompute_calibration_bands,
    run_0925_auction_pipeline,
    settle_auction_outcomes,
)
from app.domains.market.directory_service import (  # noqa: E402
    repair_misclassified_bse_symbols,
    sync_full_ashare_directory,
)
from app.domains.review.seat_analytics_service import (  # noqa: E402
    backfill_lhb_seat_history,
    repair_and_retag_local_lhb_seats,
)
from app.domains.strategy.repository import clear_bundle_cache  # noqa: E402
from app.domains.strategy.service import polish_top_pending_proposal_with_llm  # noqa: E402
from app.engines.cn_schedule import warn_calendar_expiry  # noqa: E402
from app.infra.redis_client import INTRADAY_EVENTS_CHANNEL, get_redis_runtime  # noqa: E402
from app.infra.worker_commands import ACTIONS  # noqa: E402
from app.services.intel_service import sync_intraday_intel, sync_postmarket_intel  # noqa: E402
from app.services.strategy_evolution_service import (  # noqa: E402
    rescan_single_strategy_version,
    sync_and_verify_strategy_arena,
)
from app.storage.duckdb_client import DuckDBClient, init_db_for_settings  # noqa: E402
from app.storage.snapshot_publisher import publish_duckdb_snapshot  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("pgc.worker.main")
_CN_TZ = ZoneInfo("Asia/Shanghai")


def _effective_poll_seconds(
    worker_settings: WorkerSettings,
    *,
    now_cn: datetime | None = None,
) -> int:
    """Use faster intraday polling (`60s`) during weekday 09:25-15:15 CST so quotes & rules stay fresh."""
    cn = (
        now_cn.astimezone(_CN_TZ)
        if (now_cn is not None and now_cn.tzinfo is not None)
        else (now_cn.replace(tzinfo=_CN_TZ) if now_cn is not None else datetime.now(_CN_TZ))
    )
    if cn.weekday() < 5:
        hhmm = cn.hour * 60 + cn.minute
        if (9 * 60 + 25) <= hhmm <= (15 * 60 + 15):
            return min(worker_settings.intraday_poll_seconds, worker_settings.market_poll_seconds)
    return worker_settings.market_poll_seconds


def should_publish_duckdb_snapshot(
    now_ts: float,
    last_pub_ts: float,
    worker_settings: WorkerSettings,
) -> bool:
    """Throttle heavy full-file DuckDB snapshot publishing (default 300s vs 60s intraday Redis ticks)."""
    return (now_ts - last_pub_ts) >= float(worker_settings.duckdb_publish_interval_seconds)


def _handle_worker_command(
    cmd: dict[str, Any],
    db: DuckDBClient,
    api_settings: Settings,
    worker_settings: WorkerSettings,
    watchdog: OpsWatchdog | None = None,
) -> None:
    action = str(cmd.get("action") or "").strip().lower()
    publish_path = worker_settings.duckdb_publish_path.strip()
    rt = get_redis_runtime(api_settings)
    if action not in ACTIONS:
        logger.warning("Ignored unknown worker command")
        return
    rt.record_command(cmd, "running", "后台已接收，正在执行")
    result: dict[str, Any] | None = None
    already_published = False
    try:
        if action == "sync_directory":
            result = sync_full_ashare_directory(db, settings=api_settings)
        elif action == "screener_refresh":
            days = int(cmd.get("days") or worker_settings.screener_window_days)
            ingest = watchdog.ingest if watchdog is not None else run_market_ingest_once
            result = ingest(
                db,
                api_settings,
                screener_days=days,
                force=True,
                publish_path=publish_path,
            )
            already_published = True
        elif action == "intel_refresh":
            mode = str(cmd.get("mode") or "intraday")
            if mode == "intraday":
                result = sync_intraday_intel(db, settings=api_settings, force=True, trade_date=cmd.get("trade_date"))
            else:
                result = sync_postmarket_intel(
                    db, settings=api_settings, trade_date=cmd.get("trade_date"), force=True
                )
        elif action == "full_sync":
            result = sync_rolling_20d_from_meoz(db=db, settings=api_settings)
        elif action == "strategy_evolution":
            try:
                evo_res = sync_and_verify_strategy_arena(
                    db,
                    days=int(cmd.get("days") or 45),
                    run_evolution=True,
                    force_rescan=bool(cmd.get("force_rescan", False)),
                    hydrate_remote=bool(cmd.get("hydrate_remote", True)),
                    settings=api_settings,
                )
                if bool(cmd.get("polish_with_llm", False)) and evo_res.get("ok"):
                    try:
                        reviewed = asyncio.run(polish_top_pending_proposal_with_llm(db, max_proposals=3))
                    except Exception:
                        reviewed = 0
                    evo_res["model_skipped"] = bool(evo_res.get("proposals_generated") and not reviewed)
                evo_res["local_only"] = bool(
                    cmd.get("hydrate_remote") and not (evo_res.get("sync_info") or {}).get("synced")
                )
                result = evo_res
            finally:
                clear_bundle_cache()
                gc.collect()
        elif action == "rescan_strategy_version":
            vid = str(cmd.get("version_id") or "").strip()
            if vid:
                try:
                    result = rescan_single_strategy_version(
                        db,
                        vid,
                        force_rescan=bool(cmd.get("force_rescan", True)),
                        settings=api_settings,
                    )
                finally:
                    clear_bundle_cache()
                    gc.collect()
        elif action == "kol_sync":
            result = run_kol_sync_once(db, api_settings, max_symbols=int(cmd.get("max_symbols") or 55))
        elif action == "kol_backfill":
            result = run_kol_backfill_once(
                db,
                window_days=int(cmd.get("window_days") or 30),
                recompute_all=bool(cmd.get("recompute_all", False)),
            )
        elif action == "lhb_seat_backfill":
            result = backfill_lhb_seat_history(
                db, settings=api_settings, target_days=int(cmd.get("days") or 60), max_fetch_per_run=30
            )
        elif action == "auction_run":
            result = run_0925_auction_pipeline(
                db,
                api_settings,
                trade_date=cmd.get("trade_date"),
                is_frozen=bool(cmd.get("is_frozen", True)),
                run_dual_ai=bool(cmd.get("run_dual_ai", True)),
                samples=int(cmd.get("samples") or 3),
            )
        elif action == "auction_backfill":
            backfill_theme_auction_daily(db, max_days=int(cmd.get("days") or 60))
            backfill_cold_start_outcomes(db, max_days=int(cmd.get("days") or 120))
            settle_auction_outcomes(db)
            recompute_calibration_bands(db)
            result = {"ok": True}
        elif action in ("backfill_120d", "backfill_250d"):
            default_days = 250 if action == "backfill_250d" else worker_settings.wide_backfill_days
            days = int(cmd.get("days") or default_days)
            result = run_wide_backfill_once(
                db,
                api_settings,
                days=days,
                publish_path=publish_path,
            )
            already_published = True
        state, note = classify(action, result)
    except Exception:
        rt.record_command(cmd, "failed", "执行中断，请在数据检查中核对已保存的部分")
        logger.warning("Could not finish worker command %s", action)
        return

    published = None
    if publish_path and state in ("done", "partial"):
        try:
            if already_published:
                published = bool((result or {}).get("duckdb_published"))
            elif action == "auction_run":
                td = (result or {}).get("trade_date") or cmd.get("trade_date")
                published = publish_auction_snapshot(
                    db, publish_path, rt, td, action, publisher=publish_duckdb_snapshot
                )
            else:
                published = publish_duckdb_snapshot(db, publish_path)
        except Exception:
            published = False
        if not published:
            state = "partial"
            note += " · 快照未发布"
    if state in ("done", "partial") and not already_published and published is not False:
        rt.publish_event({"type": "snapshot_updated", "action": action}, channel=INTRADAY_EVENTS_CHANNEL)
    rt.record_command(cmd, state, note, published=published)
    logger.info("Worker command %s result %s", action, state)


def run_once(
    db: DuckDBClient,
    api_settings: Settings,
    worker_settings: WorkerSettings,
) -> dict[str, Any]:
    """Execute one coordinated pass across enabled worker modules."""
    summary: dict[str, Any] = {}
    summary["bse_repair"] = repair_misclassified_bse_symbols(db)
    publish_path = worker_settings.duckdb_publish_path.strip()
    if worker_settings.enable_market_ingestor:
        summary["market"] = run_market_ingest_once(
            db,
            api_settings,
            screener_days=worker_settings.screener_window_days,
            publish_path=publish_path,
        )
    if worker_settings.enable_intel_scheduler:
        summary["intel"] = run_intel_sync_once(db, api_settings)
    if worker_settings.enable_strategy_scheduler:
        summary["strategy"] = run_strategy_verify_once(
            db, api_settings, settle_timeline=worker_settings.enable_intraday_timeline,
        )
    elif worker_settings.enable_intraday_timeline:
        summary["intraday_timeline"] = settle_once(db, api_settings)
    if worker_settings.enable_rule_evaluator:
        summary["rules"] = evaluate_all_active_rules_from_latest_snapshot(db)
    if worker_settings.enable_research_checks:
        summary["research_checks"] = evaluate_research_tracking(db)
        summary["thesis_notices"] = check_releases(db)
        summary["market_changes"] = evaluate_market_shifts(db)
    if worker_settings.enable_research_queue:
        summary["research_task"] = check_once(db)
    if worker_settings.enable_agent_scheduler:
        summary["agent_settlement"] = run_agent_slot_sync(
            db, api_settings, slot_kind="POSTMARKET_1525", offline_only=not api_settings.has_meoz_api_key()
        )
    if worker_settings.enable_kol_scheduler:
        summary["kol_backfill"] = run_kol_backfill_once(db)
    summary["lhb_seat_repair"] = repair_and_retag_local_lhb_seats(db, api_settings)
    CrossMarketSync(db, api_settings).refresh_once()
    if publish_path:
        summary["snapshot_published"] = publish_duckdb_snapshot(db, publish_path)
    return summary


def _safe_publish_duckdb(db: DuckDBClient, publish_path: str) -> bool:
    try:
        return publish_duckdb_snapshot(db, publish_path)
    except OSError as exc:
        logger.warning("DuckDB publish failed (disk/IO error), deferring retry: %s", exc)
        return False


def run_daemon(
    db: DuckDBClient,
    api_settings: Settings,
    worker_settings: WorkerSettings,
    *,
    launched_at: datetime | None = None,
) -> None:
    """Run background schedulers in a single standalone worker process until signaled."""
    launched_at = launched_at or datetime.now(_CN_TZ)
    stop_event = threading.Event()
    watchdog = OpsWatchdog(run_market_ingest_once)
    cross_market = CrossMarketSync(db, api_settings)
    publish_path = worker_settings.duckdb_publish_path.strip()

    def _handle_stop(signum: int, _frame: Any) -> None:
        logger.info("Received signal %s; shutting down quant-worker gracefully...", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    intel_sched = None
    strategy_sched = None
    agent_sched = None
    kol_sched = None
    auction_sched = None
    research_sched = None
    try:
        repaired = repair_misclassified_bse_symbols(db)
        if any(v > 0 for v in repaired.values() if isinstance(v, int)):
            logger.info("Repaired historical BSE/B-share symbol suffixes: %s", repaired)
        lhb_rep = repair_and_retag_local_lhb_seats(db, api_settings)
        if lhb_rep.get("repaired_amounts") or lhb_rep.get("retagged_rows"):
            logger.info("Repaired/retagged LHB seat rows: %s", lhb_rep)
        if api_settings.has_meoz_api_key():
            try:
                lhb_days = int(db.fetch_scalar("SELECT COUNT(DISTINCT trade_date) FROM intel_lhb_seats") or 0)
                if lhb_days < 20:
                    bf = backfill_lhb_seat_history(db, api_settings, target_days=60, max_fetch_per_run=20)
                    logger.info("Startup LHB 60D backfill summary: %s", bf)
            except Exception as exc:
                logger.warning("Startup LHB backfill skipped: %s", exc)
        startup_published = bool(publish_path) and _safe_publish_duckdb(db, publish_path)

        if worker_settings.enable_market_ingestor:
            watchdog.ingest(
                db,
                api_settings,
                screener_days=worker_settings.screener_window_days,
                publish_path=publish_path,
                publish_duckdb=startup_published,
                publisher=_safe_publish_duckdb,
            )
        if api_settings.has_meoz_api_key():
            if worker_settings.enable_intel_scheduler:
                intel_sched = build_intel_scheduler(db, api_settings)
                intel_sched.start()
            if worker_settings.enable_strategy_scheduler:
                strategy_sched = build_strategy_scheduler(db, api_settings)
                strategy_sched.start(launched_at=launched_at)
        else:
            logger.warning("MEOZ_API_KEY unset; running in passive standby mode.")
        if worker_settings.enable_agent_scheduler:
            agent_sched = UnifiedAgentScheduler(db, api_settings)
            agent_sched.start()
        if worker_settings.enable_kol_scheduler:
            kol_sched = KolReviewScheduler(db, api_settings)
            kol_sched.start()
        auction_sched = CallAuctionScheduler(db, api_settings, publish_path=publish_path)
        auction_sched.start()
        if worker_settings.enable_research_queue:
            research_sched = ResearchScheduler(db)
            research_sched.start()

        rt = get_redis_runtime(api_settings)
        cross_market.start()
        logger.info(
            "PGC-AI quant-worker started (intraday_poll=%ss, offhours_poll=%ss, duckdb_publish=%ss, publish=%s).",
            worker_settings.intraday_poll_seconds,
            worker_settings.market_poll_seconds,
            worker_settings.duckdb_publish_interval_seconds,
            publish_path or "disabled",
        )
        last_poll_ts = time.monotonic()
        last_timeline_minute = -1
        last_discovery_ts = 0.0
        last_pub_ts = time.monotonic()
        while not stop_event.is_set():
            pop_t0 = time.monotonic()
            cmd = rt.pop_worker_command(timeout_seconds=1.0)
            if cmd:
                _handle_worker_command(cmd, db, api_settings, worker_settings, watchdog)
                last_pub_ts = time.monotonic()
            elif (time.monotonic() - pop_t0) < 0.5 and stop_event.wait(timeout=1.0):
                break

            now_m = time.monotonic()
            poll_due = (now_m - last_poll_ts) >= _effective_poll_seconds(worker_settings)
            if poll_due:
                last_poll_ts = now_m
                due_for_publish = bool(publish_path) and should_publish_duckdb_snapshot(
                    now_m, last_pub_ts, worker_settings
                )
                if worker_settings.enable_market_ingestor:
                    watchdog.ingest(
                        db,
                        api_settings,
                        screener_days=worker_settings.screener_window_days,
                        publish_path=publish_path,
                        publish_duckdb=due_for_publish,
                        publisher=_safe_publish_duckdb,
                    )
                elif due_for_publish:
                    _safe_publish_duckdb(db, publish_path)
                if due_for_publish:
                    # Count attempts, including disk failures, to avoid immediate retries.
                    last_pub_ts = time.monotonic()

            watchdog.tick(db, api_settings, now_m)

            # The auction job starts at 09:25:15. Sample after it has had a chance
            # to publish, then on the same second of each subsequent minute.
            minute, second = divmod(int(time.time()), 60)
            if worker_settings.enable_intraday_timeline and second >= 30 and minute != last_timeline_minute:
                last_timeline_minute = minute
                run_intraday_timeline_tick(db, api_settings)

            if poll_due or cmd:
                cross_market.pending.set()
            if poll_due:
                if worker_settings.enable_rule_evaluator:
                    evaluate_all_active_rules_from_latest_snapshot(db)
                if worker_settings.enable_research_checks:
                    if now_m - last_discovery_ts >= 300:
                        last_discovery_ts = now_m
                        try:
                            check_releases(db)
                        except Exception:
                            logger.warning("Research disclosures unavailable, retrying on the next poll")
                        try:
                            evaluate_market_shifts(db)
                        except Exception:
                            logger.warning("Sector checks unavailable, retrying on the next poll")
                    try:
                        evaluate_research_tracking(db)
                    except Exception:
                        logger.warning("Research checks unavailable, retrying on the next poll")
            elif publish_path and should_publish_duckdb_snapshot(now_m, last_pub_ts, worker_settings):
                _safe_publish_duckdb(db, publish_path)
                last_pub_ts = time.monotonic()

    finally:
        cross_market.close()
        if research_sched is not None:
            research_sched.close()
        if intel_sched is not None:
            intel_sched.stop()
        if strategy_sched is not None:
            strategy_sched.stop()
        if agent_sched is not None:
            agent_sched.stop()
        if kol_sched is not None:
            kol_sched.stop()
        if auction_sched is not None:
            auction_sched.stop()
        logger.info("PGC-AI quant-worker stopped cleanly.")


def main() -> int:
    started_at = datetime.fromtimestamp(_CLI_LAUNCH, _CN_TZ) if __name__ == "__main__" else datetime.now(_CN_TZ)
    parser = argparse.ArgumentParser(description="PGC-AI standalone background worker.")
    parser.add_argument(
        "--once", action="store_true", help="Run a single coordinated ingestion/verification cycle and exit."
    )
    parser.add_argument(
        "--research-once", action="store_true", help="Run only one authorized research task and exit."
    )
    args = parser.parse_args()

    api_settings = get_settings()
    api_settings.validate_security_posture()
    warn_calendar_expiry()
    worker_settings = WorkerSettings()
    db = init_db_for_settings(api_settings)

    if args.research_once:
        logger.info("Research delivered: %s", check_once(db))
        return 0
    if args.once:
        res = run_once(db, api_settings, worker_settings)
        logger.info("Worker one-shot summary: %s", res)
        return 0

    run_daemon(db, api_settings, worker_settings, launched_at=started_at)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
