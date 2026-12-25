"""Active Evolved Parameter Loader & Post-Filter for 09:25 Call-Auction Live Pipeline.

Bridges `strategy_versions` (ACTIVE) into `pipeline_service.run_matrix_computation` so
approved auction strategy evolutions take effect immediately at the next morning's 09:25 auction.
"""

from __future__ import annotations

from typing import Any

from app.domains.strategy.repository import list_strategy_versions
from app.engines.strategy_arena.models import STRATEGY_BY_ID, is_retired_strategy
from app.engines.strategy_arena.selection import (
    filter_auction_candidates_by_params as filter_auction_candidates_by_params,
)
from app.storage.duckdb_client import DuckDBClient

AUCTION_STRATEGY_IDS = (
    "r08_weak_to_strong",
    "auction_hunter",
    "r03_leader_relay",
    "r09_anti_nuke",
)


def load_active_auction_params(db: DuckDBClient, *, archived:bool=False) -> dict[str, dict[str, Any]]:
    """Load current ACTIVE parameters for all 4 call-auction strategies, falling back to defaults."""
    defaults = {
        sid: dict(STRATEGY_BY_ID[sid]["default_params"])
        for sid in AUCTION_STRATEGY_IDS
        if sid in STRATEGY_BY_ID
    }
    if archived:
        return defaults
    try:
        active_vers = list_strategy_versions(db, status_filter="ACTIVE")
    except Exception:
        return defaults
    for ver in active_vers:
        sid = str(ver.get("strategy_id") or "")
        if sid in defaults and not is_retired_strategy(sid) and isinstance(ver.get("params"), dict):
            if ver["params"]:
                defaults[sid] = dict(ver["params"])
    return defaults
