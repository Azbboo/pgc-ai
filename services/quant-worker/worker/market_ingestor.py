"""Centralized O(1) market directory & rolling full-market OHLCV/limit-pool ingestor."""

from __future__ import annotations

import gc
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.config import Settings  # noqa: E402
from app.domains.market import sessions  # noqa: E402
from app.domains.market.directory_service import sync_directory_if_stale  # noqa: E402
from app.domains.strategy.repository import clear_bundle_cache  # noqa: E402
from app.infra.redis_client import INTRADAY_EVENTS_CHANNEL, get_redis_runtime  # noqa: E402
from app.services.market_data_service import ensure_starter_directory  # noqa: E402
from app.services.screener_service import ensure_screener_window  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402
from app.storage.snapshot_publisher import Publication, publish_duckdb_snapshot  # noqa: E402

from worker.snapshot_schedule import attempt, details  # noqa: E402

logger = logging.getLogger("pgc.worker.market_ingestor")
LIVE_SNAPSHOT_META_KEY = "pgc:market:snapshot:latest"


def run_market_ingest_once(
    db: DuckDBClient,
    settings: Settings,
    *,
    screener_days: int = 10,
    force: bool = False,
    publish_path: str = "",
    publish_duckdb: bool = True,
    publisher: Callable[[DuckDBClient, str], bool | Publication] | None = None,
) -> dict[str, Any]:
    """Run one centralized market directory + rolling snapshot hydration pass.

    Live Redis snapshot metadata and Pub/Sub heartbeats always publish immediately,
    while full-file DuckDB snapshot publishing is gated by `publish_duckdb` so 60s
    intraday ticks do not trigger heavy disk copies every minute.
    """
    path = publish_path.strip()
    publish = publisher or publish_duckdb_snapshot
    try:
        ensure_starter_directory(db)
        if not settings.has_meoz_api_key():
            outcome = attempt(db, path, publish, publish_duckdb)
            logger.info("Market skipped reason=meoz_key_missing publication=%s", outcome)
            return {"skipped": True, "reason": "meoz_key_missing", **details(outcome)}
        dir_res = sync_directory_if_stale(db, settings=settings)
        fetch_started = datetime.now(UTC)
        window = ensure_screener_window(db, days=screener_days, force=force, settings=settings)
    except Exception as exc:
        logger.warning("Market ingestion interrupted category=%s", type(exc).__name__)
        _heartbeat(settings, {"reason": "interrupted", "synced": False, "quotes_observed_at": None},
                   "not_due" if path else "disabled", None)
        raise

    outcome = attempt(db, path, publish, publish_duckdb)
    shared = _heartbeat(settings, window, outcome, fetch_started)
    return {
        "skipped": False,
        "directory_synced": bool(dir_res.get("synced", dir_res.get("source") == "meoz_live")),
        "window": window, "market_shared": shared, **details(outcome),
    }


def _heartbeat(settings, window, outcome, fetch_started):
    now = datetime.now(UTC)
    day = window.get("latest_trade_date")
    legacy = "quotes_observed_at" not in window
    observed = fetch_started.isoformat() if legacy else window["quotes_observed_at"]
    fetched = int(window.get("daily_days_fetched") or 0)
    valid = bool(window.get("synced") and observed and fetched and window.get("accepted", 1))
    if valid:
        try:
            stamp = now.fromisoformat(observed)
            valid = (stamp <= now and str(stamp.astimezone(sessions.CN).date()) == day
                     and str(now.astimezone(sessions.CN).date()) == day
                     and window.get("latest_requested", True) is True)
        except (TypeError, ValueError):
            valid = False
    fields = ("reason", "latest_requested", "requested_at", "responded_at", "submitted", "accepted", "receipt_count",
              "receipt_id", "is_closed_final", "screener_shared")
    meta = {k: window[k] for k in fields if k in window}
    meta.update(trade_date=day, synced=valid, daily_days_fetched=fetched, quotes_observed_at=observed,
                updated_at=now.isoformat(), **details(outcome))
    rt = get_redis_runtime(settings)
    stored = rt.set_json(LIVE_SNAPSHOT_META_KEY, meta, ttl_seconds=180.0, shared=True)
    shared = stored is True and rt.is_redis_enabled is True
    logger.info("Market observation %s shared=%s", meta, shared)
    if outcome == "copied":
        rt.publish_event({"type": "snapshot_updated", "trade_date": day, "daily_days_fetched": fetched,
                          "duckdb_published": True}, channel=INTRADAY_EVENTS_CHANNEL)
    rt.publish_event(
        {"type": "heartbeat", "label": "行情已更新" if valid else "本次未更新行情",
         "trade_date": day, "duckdb_published": outcome == "copied"},
        channel=INTRADAY_EVENTS_CHANNEL,
    )
    return shared


def run_wide_backfill_once(
    db: DuckDBClient,
    settings: Settings,
    *,
    days: int = 120,
    force: bool = False,
    publish_path: str = "",
) -> dict[str, Any]:
    """Incrementally backfill up to 250-day wide OHLCV / QFQ / screener snapshots and publish DuckDB once."""
    ensure_starter_directory(db)
    target_days = max(20, min(250, int(days)))
    action_label = "backfill_250d" if target_days >= 200 else "backfill_120d"
    if not settings.has_meoz_api_key():
        return {"skipped": True, "reason": "meoz_key_missing", "target_days": target_days}
    try:
        window_res = ensure_screener_window(
            db, days=target_days, force=force, settings=settings, refresh_latest=True,
        )
    finally:
        clear_bundle_cache()
        gc.collect()
    outcome = attempt(db, publish_path.strip(), publish_duckdb_snapshot)
    rt = get_redis_runtime(settings)
    rt.publish_event(
        {
            "type": "snapshot_updated"
            if outcome == "copied"
            else "heartbeat",
            "action": action_label,
            "target_days": target_days,
            "trade_date": window_res.get("latest_trade_date"),
            **details(outcome),
        },
        channel=INTRADAY_EVENTS_CHANNEL,
    )
    return {
        "skipped": False,
        "action": action_label,
        "target_days": target_days,
        **details(outcome),
        "window": window_res,
    }
