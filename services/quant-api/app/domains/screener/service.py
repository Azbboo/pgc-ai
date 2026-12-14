"""Screener & research-pool domain helpers."""

from __future__ import annotations

from typing import Any

from app.domains.audit.logger import write_audit_log
from app.domains.membership.entitlement import get_user_quota_lock
from app.domains.screener.lifecycle_service import (
    advance_user_research_pool_lifecycle,
    transition_research_pool_item,
)
from app.domains.screener.pool_records import remove_manual
from app.domains.trading_agent.profile_service import lock_member
from app.services.research_pool_service import add_and_analyze_pool, list_research_pool
from app.services.strategy_evolution_service import audit_user_battle_plan
from app.storage.duckdb_client import DuckDBClient


def audit_research_pool(db: DuckDBClient, user_id: str) -> dict[str, Any]:
    updated = audit_user_battle_plan(db, user_id=user_id)
    lifecycle_updated = advance_user_research_pool_lifecycle(db, user_id)
    write_audit_log(
        db,
        category="user_action",
        action="research_pool_update",
        actor_user_id=user_id,
        resource_type="research_pool",
        resource_id=user_id,
        detail={"op": "audit", "audited_count": updated, "lifecycle_updated": lifecycle_updated},
    )
    return {"audited": updated, "lifecycle_updated": lifecycle_updated, "items": list_research_pool(db, user_id)}


def reanalyze_research_pool(db: DuckDBClient, user_id: str) -> list[dict[str, Any]]:
    existing = list_research_pool(db, user_id)
    if not existing:
        return []
    syms: list[str] = []
    for item in existing:
        if item.get("plan_status") == "AI_PENDING":
            continue
        syms.append(str(item["symbol"]))
        add_and_analyze_pool(
            db,
            user_id,
            symbols=[item["symbol"]],
            source_tag=item["source_tag"],
            emit_audit=False,
            refresh_list=False,
            refresh_only=True,
        )
    advance_user_research_pool_lifecycle(db, user_id)
    write_audit_log(
        db,
        category="user_action",
        action="research_pool_update",
        actor_user_id=user_id,
        resource_type="research_pool",
        resource_id=",".join(syms)[:64],
        detail={"op": "reanalyze", "symbols": syms},
    )
    return list_research_pool(db, user_id)


__all__ = [
    "advance_user_research_pool_lifecycle",
    "audit_research_pool",
    "reanalyze_research_pool",
    "remove_research_pool_entry",
    "transition_research_pool_item",
]


def remove_research_pool_entry(
    db: DuckDBClient, user_id: str, pool_id: str, expected: str | None = None,
) -> list[dict[str, Any]]:
    with get_user_quota_lock(user_id), db.oltp_transaction() as tx:
        lock_member(tx,user_id)
        remove_manual(tx,user_id,pool_id,expected)
    write_audit_log(
        db,
        category="user_action",
        action="research_pool_update",
        actor_user_id=user_id,
        resource_type="research_pool",
        resource_id=pool_id,
        detail={"op": "delete"},
    )
    return list_research_pool(db, user_id)


__all__ = [
    "advance_user_research_pool_lifecycle",
    "audit_research_pool",
    "reanalyze_research_pool",
    "remove_research_pool_entry",
    "transition_research_pool_item",
]
