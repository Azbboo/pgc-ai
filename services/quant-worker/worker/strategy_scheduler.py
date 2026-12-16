"""Standalone strategy verification & self-evolution scheduler adapter."""

from __future__ import annotations

import gc
from typing import Any

from worker.config import ensure_quant_api_importable
from worker.intraday_timeline_runner import settle_once

ensure_quant_api_importable()

from app.config import Settings  # noqa: E402
from app.domains.strategy.repository import clear_bundle_cache  # noqa: E402
from app.services.strategy_evolution_service import (  # noqa: E402
    StrategyEvolutionScheduler,
    ensure_default_strategy_versions,
    sync_and_verify_strategy_arena,
)
from app.storage.duckdb_client import DuckDBClient  # noqa: E402


def build_strategy_scheduler(db: DuckDBClient, settings: Settings) -> StrategyEvolutionScheduler:
    return StrategyEvolutionScheduler(db, settings)


def run_strategy_verify_once(
    db: DuckDBClient, settings: Settings, *, settle_timeline: bool = True,
) -> dict[str, Any]:
    ensure_default_strategy_versions(db)
    try:
        return sync_and_verify_strategy_arena(
            db,
            days=45,
            run_evolution=False,
            force_rescan=False,
            hydrate_remote=settings.has_meoz_api_key(),
        )
    finally:
        if settle_timeline:
            settle_once(db, settings)
        clear_bundle_cache()
        gc.collect()
