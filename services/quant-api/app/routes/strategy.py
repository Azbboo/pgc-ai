"""PGC-AI v7.0 Strategy Arena, Multi-Horizon Verification & Self-Evolving Agent Routes."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, require_admin
from app.domains.strategy.service import polish_top_pending_proposal_with_llm
from app.services.strategy_evolution_service import (
    act_on_proposal,
    get_strategy_arena_payload,
    get_strategy_evolution_payload,
    get_strategy_history_payload,
    get_strategy_performance_payload,
    rollback_strategy_version,
    sync_and_verify_strategy_arena,
)
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/strategy", tags=["strategy"])


class StrategyEvolutionRunRequest(BaseModel):
    days: int = Field(default=45, ge=10, le=65)
    force_rescan: bool = Field(default=False)
    hydrate_remote: bool = Field(default=True)
    polish_with_llm: bool = Field(default=True)


class ProposalActionRequest(BaseModel):
    action: Literal["adopt", "shadow", "dismiss"]


@router.get("/arena")
def strategy_arena(
    strategy_id: str = Query(default="first_board_pullback", max_length=32),
    trade_date: str | None = Query(default=None, max_length=12),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_strategy_arena_payload(db, strategy_id=strategy_id, trade_date=trade_date)


@router.get("/performance")
def strategy_performance(
    window_days: int = Query(default=45, ge=10, le=65),
    strategy_id: str | None = Query(default=None, max_length=32),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_strategy_performance_payload(db, window_days=window_days, strategy_id=strategy_id)


@router.get("/history")
def strategy_history(
    strategy_id: str | None = Query(default="ALL", max_length=32),
    stage_key: str | None = Query(default="ALL", max_length=16),
    outcome_filter: str = Query(default="ALL", max_length=16),
    days: int = Query(default=25, ge=5, le=65),
    limit: int = Query(default=120, ge=10, le=300),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_strategy_history_payload(
        db,
        strategy_id=strategy_id,
        stage_key=stage_key,
        outcome_filter=outcome_filter,
        days=days,
        limit=limit,
    )


@router.get("/evolution")
def strategy_evolution(db: DuckDBClient = Depends(get_db)) -> dict[str, Any]:
    return get_strategy_evolution_payload(db)


@router.post("/evolution/run")
async def run_strategy_evolution(
    body: StrategyEvolutionRunRequest,
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    res = sync_and_verify_strategy_arena(
        db,
        days=body.days,
        run_evolution=True,
        force_rescan=body.force_rescan,
        hydrate_remote=body.hydrate_remote,
    )
    # Optional Dual-Engine LLM polish on the top pending proposal diagnosis (zero failure if LLM_API_KEY unset)
    if body.polish_with_llm and res.get("ok"):
        await polish_top_pending_proposal_with_llm(db)
    return {**res, "evolution": get_strategy_evolution_payload(db)}


@router.post("/evolution/proposals/{proposal_id}/action")
def proposal_action(
    proposal_id: str,
    body: ProposalActionRequest,
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    try:
        res = act_on_proposal(db, proposal_id, body.action)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**res, "evolution": get_strategy_evolution_payload(db)}


@router.post("/versions/{version_id}/rollback")
def version_rollback(
    version_id: str,
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    try:
        res = rollback_strategy_version(db, version_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {**res, "evolution": get_strategy_evolution_payload(db)}
