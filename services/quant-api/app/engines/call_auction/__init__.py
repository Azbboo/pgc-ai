"""ADR-006 Phase 2 Call-Auction Engine: Sector Strength v3, Seal State Machine, 4 Strategies & Dual Scorer."""

from app.engines.call_auction.dual_scorer import (
    build_8dim_stock_brief,
    retrieve_similar_cases,
    score_candidates_dual_async,
)
from app.engines.call_auction.seal_state_machine import (
    evaluate_seal_state,
    is_20cm_symbol,
    is_locked_yizi,
)
from app.engines.call_auction.sector_strength import (
    compute_sector_strength_v3,
    compute_stock_sector_score,
)
from app.engines.call_auction.strategies import (
    eval_r03_leader_relay_auction,
    eval_r08_weak_to_strong_auction,
    eval_r09_anti_nuke_auction,
    score_auction_hunter_candidates,
)

__all__ = [
    "build_8dim_stock_brief",
    "compute_sector_strength_v3",
    "compute_stock_sector_score",
    "eval_r03_leader_relay_auction",
    "eval_r08_weak_to_strong_auction",
    "eval_r09_anti_nuke_auction",
    "evaluate_seal_state",
    "is_20cm_symbol",
    "is_locked_yizi",
    "retrieve_similar_cases",
    "score_auction_hunter_candidates",
    "score_candidates_dual_async",
]
