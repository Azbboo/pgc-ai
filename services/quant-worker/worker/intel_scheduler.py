"""Standalone intelligence (LHB, hot ranks, catalyst news) scheduler adapter."""

from __future__ import annotations

from typing import Any

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.config import Settings  # noqa: E402
from app.services.intel_service import (  # noqa: E402
    IntelBackgroundScheduler,
    ensure_intel_baseline_if_empty,
    sync_intraday_intel,
)
from app.storage.duckdb_client import DuckDBClient  # noqa: E402


def build_intel_scheduler(db: DuckDBClient, settings: Settings) -> IntelBackgroundScheduler:
    return IntelBackgroundScheduler(db, settings)


def run_intel_sync_once(db: DuckDBClient, settings: Settings) -> dict[str, Any]:
    if not settings.has_meoz_api_key():
        ensure_intel_baseline_if_empty(db)
        return {"skipped": True, "reason": "meoz_key_missing"}
    return sync_intraday_intel(db, settings=settings, force=False)
