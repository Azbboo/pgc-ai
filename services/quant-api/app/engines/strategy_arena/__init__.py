"""Modular PGC-AI v7.0 6-Strategy Arena, Backtest Simulator & Self-Evolving Engine."""

from __future__ import annotations

from app.engines.strategy_arena.backtest import (
    backtest_strategy_params,
    compute_pick_outcome,
    resolve_canonical_entry_price,
    simulate_dual_track_metrics,
)
from app.engines.strategy_arena.evolution import (
    _candidate_mutations_for_strategy,
    build_attribution_and_proposal,
    evaluate_is_oos_gate,
)
from app.engines.strategy_arena.exit_simulator import (
    BURST_PULLBACK_PROFILE,
    DEFAULT_T1_PROFILE,
    DEFENSIVE_ROTATION_PROFILE,
    TREND_CORE_PROFILE,
    TREND_ROTATION_PROFILE,
    ExitProfile,
    get_exit_profile,
    simulate_multiday_slot_portfolio,
    simulate_trade_exit_on_bundle,
)
from app.engines.strategy_arena.feedback_bridge import (
    build_feedback_driven_mutations,
    load_evolution_feedback_context,
    summarize_feedback_attribution,
)
from app.engines.strategy_arena.guides import (
    STRATEGY_CATEGORIES,
    format_active_params_thresholds,
    get_strategy_category,
    get_strategy_guide,
)
from app.engines.strategy_arena.models import (
    AUCTION_STRATEGY_IDS,
    BUILTIN_UPGRADES,
    CORE_ACTIVE_STRATEGY_IDS,
    EMOTION_CAP_MAP,
    EMOTION_LABEL_MAP,
    EMOTION_STAGES,
    LEGACY_V1_PARAMS,
    LIVE_STRATEGY_CATALOG,
    LIVE_STRATEGY_IDS,
    RETIRED_STRATEGY_IDS,
    STRATEGY_BY_ID,
    STRATEGY_CATALOG,
    EvalContext,
    MarketHistoryBundle,
    derive_emotion_stage_from_pulse,
    get_strategy_track,
    is_excluded_new_or_st_stock,
    is_retired_strategy,
)
from app.engines.strategy_arena.mutation_space import (
    MAX_BLOCKED_STAGES,
    cap_blocked_stages,
    generate_bounded_mutations,
)
from app.engines.strategy_arena.registry import STRATEGY_EVALUATORS, evaluate_strategy_on_date

__all__ = [
    "AUCTION_STRATEGY_IDS",
    "BUILTIN_UPGRADES",
    "EMOTION_CAP_MAP",
    "EMOTION_LABEL_MAP",
    "EMOTION_STAGES",
    "EvalContext",
    "ExitProfile",
    "LEGACY_V1_PARAMS",
    "MAX_BLOCKED_STAGES",
    "MarketHistoryBundle",
    "CORE_ACTIVE_STRATEGY_IDS",
    "LIVE_STRATEGY_CATALOG",
    "LIVE_STRATEGY_IDS",
    "RETIRED_STRATEGY_IDS",
    "is_retired_strategy",
    "STRATEGY_BY_ID",
    "STRATEGY_CATALOG",
    "STRATEGY_CATEGORIES",
    "STRATEGY_EVALUATORS",
    "BURST_PULLBACK_PROFILE",
    "DEFAULT_T1_PROFILE",
    "DEFENSIVE_ROTATION_PROFILE",
    "TREND_CORE_PROFILE",
    "TREND_ROTATION_PROFILE",
    "_candidate_mutations_for_strategy",
    "backtest_strategy_params",
    "build_attribution_and_proposal",
    "build_feedback_driven_mutations",
    "cap_blocked_stages",
    "compute_pick_outcome",
    "derive_emotion_stage_from_pulse",
    "evaluate_is_oos_gate",
    "evaluate_strategy_on_date",
    "format_active_params_thresholds",
    "generate_bounded_mutations",
    "get_exit_profile",
    "get_strategy_category",
    "get_strategy_guide",
    "get_strategy_track",
    "is_excluded_new_or_st_stock",
    "load_evolution_feedback_context",
    "resolve_canonical_entry_price",
    "simulate_dual_track_metrics",
    "simulate_multiday_slot_portfolio",
    "simulate_trade_exit_on_bundle",
    "summarize_feedback_attribution",
]
