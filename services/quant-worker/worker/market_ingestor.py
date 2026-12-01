"""Centralized O(1) market directory & rolling full-market OHLCV/limit-pool ingestor."""

from __future__ import annotations

import logging
from typing import Any

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.config import Settings  # noqa: E402
from app.infra.redis_client import INTRADAY_EVENTS_CHANNEL, get_redis_runtime  # noqa: E402
from app.services.market_data_service import ensure_starter_directory, sync_full_ashare_directory  # noqa: E402
from app.services.screener_service import ensure_screener_window  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402

logger = logging.getLogger("pgc.worker.market_ingestor")


def run_market_ingest_once(
    db: DuckDBClient,
    settings: Settings,
    *,
    screener_days: int = 10,
) -> dict[str, Any]:
    """Run one centralized market directory + rolling snapshot hydration pass."""
    ensure_starter_directory(db)
    if not settings.has_meoz_api_key():
        logger.info("MEOZ_API_KEY not configured; skipping remote market ingestion.")
        return {"skipped": True, "reason": "meoz_key_missing"}

    dir_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM stock_directory") or 0)
    dir_synced = False
    if dir_cnt < 500:
        sync_full_ashare_directory(db, settings=settings)
        dir_synced = True

    window_res = ensure_screener_window(db, days=screener_days, force=False, settings=settings)
    rt = get_redis_runtime(settings)
    rt.publish_event(
        {"type": "heartbeat", "label": "快照已同步", "window": window_res},
        channel=INTRADAY_EVENTS_CHANNEL,
    )
    return {
        "skipped": False,
        "directory_synced": dir_synced,
        "window": window_res,
    }
