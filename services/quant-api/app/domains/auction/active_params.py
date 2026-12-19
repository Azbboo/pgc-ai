"""Active Evolved Parameter Loader & Post-Filter for 09:25 Call-Auction Live Pipeline.

Bridges `strategy_versions` (ACTIVE) into `pipeline_service.run_matrix_computation` so
approved auction strategy evolutions take effect immediately at the next morning's 09:25 auction.
"""

from __future__ import annotations

from typing import Any

from app.domains.strategy.repository import list_strategy_versions
from app.engines.strategy_arena.models import STRATEGY_BY_ID
from app.engines.strategy_arena.selection import passes_dna, passes_hunter_sector
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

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
        if sid in defaults and isinstance(ver.get("params"), dict):
            if ver["params"]:
                defaults[sid] = dict(ver["params"])
    return defaults


def filter_auction_candidates_by_params(
    strategy_id: str,
    candidates: list[dict[str, Any]],
    params: dict[str, Any],
    *,
    emotion_stage: str,
    has_theme_map: bool | None = None,
) -> list[dict[str, Any]]:
    """Apply evolved ACTIVE strategy thresholds and emotion blocked_stages to 09:25 candidates."""
    blocked = {str(s).strip() for s in (params.get("blocked_stages") or []) if str(s).strip()}
    if emotion_stage and emotion_stage in blocked:
        return []

    min_sec = params.get("min_sector_score")
    min_amt = params.get("min_auc_amt_yi")
    min_pv = params.get("min_pv_pct")
    min_hs = params.get("min_hunter_score")
    max_open = params.get("max_open_pct")

    filtered: list[dict[str, Any]] = []
    for item in candidates:
        if strategy_id == "auction_hunter":
            if not passes_dna(item.get("dna") or {}, params) or not passes_hunter_sector(item, params, has_theme_map):
                continue
        elif min_sec is not None and safe_float(item.get("sector_score"), 0.0) < safe_float(min_sec, 0.0):
            continue
        if min_amt is not None and safe_float(item.get("auc_amt_yi"), 0.0) < safe_float(min_amt, 0.0):
            continue
        if min_pv is not None and safe_float(item.get("auc_to_pre_vol_pct"), 0.0) < safe_float(min_pv, 0.0):
            continue
        if (
            strategy_id == "auction_hunter"
            and min_hs is not None
            and safe_float(item.get("hunter_score"), 0.0) < safe_float(min_hs, 0.0)
        ):
            continue
        if max_open is not None and safe_float(item.get("auc_pct_chg"), 0.0) > safe_float(max_open, 99.0):
            continue
        filtered.append(item)
    return filtered
