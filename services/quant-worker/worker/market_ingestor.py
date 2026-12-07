"""Centralized O(1) market directory & rolling full-market OHLCV/limit-pool ingestor."""

from __future__ import annotations

import logging
from typing import Any

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.config import Settings  # noqa: E402
from app.domains.market.directory_service import sync_directory_if_stale  # noqa: E402
from app.infra.redis_client import INTRADAY_EVENTS_CHANNEL, get_redis_runtime  # noqa: E402
from app.services.market_data_service import ensure_starter_directory  # noqa: E402
from app.services.screener_service import ensure_screener_window  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402
from app.storage.snapshot_publisher import publish_duckdb_snapshot  # noqa: E402

logger = logging.getLogger("pgc.worker.market_ingestor")


def run_market_ingest_once(
    db: DuckDBClient,
    settings: Settings,
    *,
    screener_days: int = 10,
    force: bool = False,
    publish_path: str = "",
) -> dict[str, Any]:
    """Run one centralized market directory + rolling snapshot hydration pass."""
    ensure_starter_directory(db)
    if not settings.has_meoz_api_key():
        logger.info("MEOZ_API_KEY not configured; skipping remote market ingestion.")
        if publish_path.strip():
            publish_duckdb_snapshot(db, publish_path.strip())
        return {"skipped": True, "reason": "meoz_key_missing"}

    dir_res = sync_directory_if_stale(db, settings=settings)
    dir_synced = bool(dir_res.get("synced", dir_res.get("source") == "meoz_live"))

    window_res = ensure_screener_window(db, days=screener_days, force=force, settings=settings)
    if publish_path.strip():
        publish_duckdb_snapshot(db, publish_path.strip())
    rt = get_redis_runtime(settings)
    if window_res.get("synced"):
        rt.publish_event(
            {
                "type": "snapshot_updated",
                "trade_date": window_res.get("latest_trade_date"),
                "daily_days_fetched": window_res.get("daily_days_fetched", 0),
            },
            channel=INTRADAY_EVENTS_CHANNEL,
        )
    rt.publish_event(
        {"type": "heartbeat", "label": "快照已同步", "window": window_res},
        channel=INTRADAY_EVENTS_CHANNEL,
    )
    return {
        "skipped": False,
        "directory_synced": dir_synced,
        "window": window_res,
    }
