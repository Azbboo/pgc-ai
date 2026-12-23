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
from app.domains.market.directory_service import sync_directory_if_stale  # noqa: E402
from app.domains.strategy.repository import clear_bundle_cache  # noqa: E402
from app.infra.redis_client import INTRADAY_EVENTS_CHANNEL, get_redis_runtime  # noqa: E402
from app.services.market_data_service import ensure_starter_directory  # noqa: E402
from app.services.screener_service import ensure_screener_window  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402
from app.storage.snapshot_publisher import publish_duckdb_snapshot  # noqa: E402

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
    publisher: Callable[[DuckDBClient, str], bool] | None = None,
) -> dict[str, Any]:
    """Run one centralized market directory + rolling snapshot hydration pass.

    Live Redis snapshot metadata and Pub/Sub heartbeats always publish immediately,
    while full-file DuckDB snapshot publishing is gated by `publish_duckdb` so 60s
    intraday ticks do not trigger heavy disk copies every minute.
    """
    ensure_starter_directory(db)
    publish = publisher or publish_duckdb_snapshot
    published = False
    if not settings.has_meoz_api_key():
        logger.info("MEOZ_API_KEY not configured; skipping remote market ingestion.")
        if publish_path.strip() and publish_duckdb:
            published = bool(publish(db, publish_path.strip()))
        return {"skipped": True, "reason": "meoz_key_missing", "duckdb_published": published}

    dir_res = sync_directory_if_stale(db, settings=settings)
    dir_synced = bool(dir_res.get("synced", dir_res.get("source") == "meoz_live"))

    # Older screeners have no observation stamp. Bound their age from the start of the fetch.
    fetch_started = datetime.now(UTC).isoformat()
    window_res = ensure_screener_window(db, days=screener_days, force=force, settings=settings)
    quotes_observed_at = window_res.get("quotes_observed_at", fetch_started)
    if publish_path.strip() and publish_duckdb:
        published = bool(publish(db, publish_path.strip()))

    rt = get_redis_runtime(settings)
    meta_payload = {
        "trade_date": window_res.get("latest_trade_date"),
        "synced": bool(window_res.get("synced") and quotes_observed_at),
        "daily_days_fetched": int(window_res.get("daily_days_fetched") or 0),
        "duckdb_published": published,
        "quotes_observed_at": quotes_observed_at,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    rt.set_json(LIVE_SNAPSHOT_META_KEY, meta_payload, ttl_seconds=180.0)

    if window_res.get("synced"):
        rt.publish_event(
            {
                "type": "snapshot_updated" if not publish_path or published else "heartbeat",
                "trade_date": window_res.get("latest_trade_date"),
                "daily_days_fetched": window_res.get("daily_days_fetched", 0),
                "duckdb_published": published,
            },
            channel=INTRADAY_EVENTS_CHANNEL,
        )
    rt.publish_event(
        {
            "type": "heartbeat",
            "label": "行情已更新" if window_res.get("synced") else "本次未更新行情",
            "trade_date": window_res.get("latest_trade_date"),
            "duckdb_published": published,
        },
        channel=INTRADAY_EVENTS_CHANNEL,
    )
    return {
        "skipped": False,
        "directory_synced": dir_synced,
        "duckdb_published": published,
        "window": window_res,
    }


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
    published = False
    if publish_path.strip():
        published = bool(publish_duckdb_snapshot(db, publish_path.strip()))
    rt = get_redis_runtime(settings)
    rt.publish_event(
        {
            "type": "snapshot_updated"
            if window_res.get("synced") and (not publish_path or published)
            else "heartbeat",
            "action": action_label,
            "target_days": target_days,
            "trade_date": window_res.get("latest_trade_date"),
            "duckdb_published": published,
        },
        channel=INTRADAY_EVENTS_CHANNEL,
    )
    return {
        "skipped": False,
        "action": action_label,
        "target_days": target_days,
        "duckdb_published": published,
        "window": window_res,
    }
