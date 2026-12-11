"""Compatibility facade re-exporting app.domains.strategy services."""

from __future__ import annotations

from app.domains.strategy.lifecycle_service import (
    act_on_proposal,
    get_strategy_evolution_payload,
    retire_strategy_version,
    rollback_strategy_version,
)
from app.domains.strategy.query_service import (
    get_strategy_arena_payload,
    get_strategy_history_payload,
    get_strategy_performance_payload,
)
from app.domains.strategy.repository import (
    ensure_default_strategy_versions,
    list_strategy_versions,
    load_market_history_bundle,
)
from app.domains.strategy.verification_service import (
    StrategyEvolutionScheduler,
    audit_user_battle_plan,
    rescan_single_strategy_version,
    sync_and_verify_strategy_arena,
)

__all__ = [
    "StrategyEvolutionScheduler",
    "act_on_proposal",
    "audit_user_battle_plan",
    "ensure_default_strategy_versions",
    "get_strategy_arena_payload",
    "get_strategy_evolution_payload",
    "get_strategy_history_payload",
    "get_strategy_performance_payload",
    "list_strategy_versions",
    "load_market_history_bundle",
    "rescan_single_strategy_version",
    "retire_strategy_version",
    "rollback_strategy_version",
    "sync_and_verify_strategy_arena",
]
