"""Modular PGC-AI v7.0 6-Strategy Arena, Backtest Simulator & Self-Evolving Engine."""

from __future__ import annotations

from app.engines.strategy_arena.backtest import (
    backtest_strategy_params,
    compute_pick_outcome,
    simulate_dual_track_metrics,
)
from app.engines.strategy_arena.evolution import (
    _candidate_mutations_for_strategy,
    build_attribution_and_proposal,
)
from app.engines.strategy_arena.exit_simulator import (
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
    BUILTIN_UPGRADES,
    EMOTION_CAP_MAP,
    EMOTION_LABEL_MAP,
    EMOTION_STAGES,
    LEGACY_V1_PARAMS,
    STRATEGY_BY_ID,
    STRATEGY_CATALOG,
    EvalContext,
    MarketHistoryBundle,
    derive_emotion_stage_from_pulse,
)
from app.engines.strategy_arena.registry import STRATEGY_EVALUATORS, evaluate_strategy_on_date

__all__ = [
    "BUILTIN_UPGRADES",
    "EMOTION_CAP_MAP",
    "EMOTION_LABEL_MAP",
    "EMOTION_STAGES",
    "EvalContext",
    "ExitProfile",
    "LEGACY_V1_PARAMS",
    "MarketHistoryBundle",
    "STRATEGY_BY_ID",
    "STRATEGY_CATALOG",
    "STRATEGY_CATEGORIES",
    "STRATEGY_EVALUATORS",
    "_candidate_mutations_for_strategy",
    "backtest_strategy_params",
    "build_attribution_and_proposal",
    "build_feedback_driven_mutations",
    "compute_pick_outcome",
    "derive_emotion_stage_from_pulse",
    "evaluate_strategy_on_date",
    "format_active_params_thresholds",
    "get_exit_profile",
    "get_strategy_category",
    "get_strategy_guide",
    "load_evolution_feedback_context",
    "simulate_dual_track_metrics",
    "simulate_multiday_slot_portfolio",
    "simulate_trade_exit_on_bundle",
    "summarize_feedback_attribution",
]
