"""PGC-AI v7.0 Strategy Arena, Multi-Horizon Verification & Self-Evolving Agent Routes."""

from __future__ import annotations

import time
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, require_admin
from app.config import Settings, get_settings
from app.domains.admin.command_results import finish_manual
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.domains.strategy import impact
from app.domains.strategy.intraday_timeline_query import get_strategy_timeline_payload
from app.domains.strategy.intraday_timeline_schemas import (
    StrategyArenaResponse,
    StrategyTimelineResponse,
    TimelineFilter,
    TimelineSort,
)
from app.domains.strategy.lifecycle_service import get_proposal_snapshot, get_version_snapshot
from app.domains.strategy.portfolio_schemas import StrategyHistoryResponse, StrategyPerformanceResponse
from app.domains.strategy.service import polish_top_pending_proposal_with_llm
from app.infra.redis_client import get_redis_runtime
from app.infra.worker_commands import dispatch
from app.routes import strategy_lab
from app.services.strategy_evolution_service import (
    act_on_proposal,
    get_strategy_arena_payload,
    get_strategy_evolution_payload,
    get_strategy_history_payload,
    get_strategy_performance_payload,
    retire_strategy_version,
    rollback_strategy_version,
    sync_and_verify_strategy_arena,
)
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/strategy", tags=["strategy"])
router.include_router(strategy_lab.router)


class StrategyEvolutionRunRequest(BaseModel):
    days: int = Field(default=45, ge=10, le=65)
    force_rescan: bool = Field(default=False)
    hydrate_remote: bool = Field(default=True)
    polish_with_llm: bool = Field(default=False)


class VersionActionRequest(BaseModel):
    review_key: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class ProposalActionRequest(VersionActionRequest):
    action: Literal["adopt", "shadow", "dismiss"]


@router.get("/impact")
def strategy_impact(
    action: impact.Action,
    ref: str = Query(min_length=1, max_length=96),
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> impact.StrategyImpact:
    try:
        return impact.preview(db, ref, action)
    except impact.RetiredStrategyError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, detail="找不到可核对的策略版本或提案") from exc


@router.get("/timeline", response_model=StrategyTimelineResponse)
def strategy_timeline(
    strategy_id: str = Query(default="opportunities", max_length=32),
    trade_date: str | None = Query(default=None, max_length=12),
    sector_code: str | None = Query(default=None, max_length=64),
    sector_level: Literal["SUPER", "INDUSTRY", "CONCEPT"] = "CONCEPT",
    status: TimelineFilter = "ALL",
    hide_flash: bool = False,
    sort_by: TimelineSort = "latest_first",
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_strategy_timeline_payload(
        db, strategy_id, trade_date, sector_code=sector_code, sector_level=sector_level,
        status=status, hide_flash=hide_flash, sort_by=sort_by, settings=settings,
    )


@router.get("/arena", response_model=StrategyArenaResponse, response_model_exclude_unset=True)
def strategy_arena(
    strategy_id: str = Query(default="r08_weak_to_strong", max_length=32),
    trade_date: str | None = Query(default=None, max_length=12),
    sector_code: str | None = Query(default=None, max_length=64),
    sector_level: str = Query(default="CONCEPT", pattern="^(SUPER|INDUSTRY|CONCEPT)$"),
    refresh: bool = Query(default=False),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_strategy_arena_payload(
        db,
        strategy_id=strategy_id,
        trade_date=trade_date,
        sector_code=sector_code,
        sector_level=sector_level,
        refresh=refresh,
        settings=settings,
    )


def _as_of(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise HTTPException(422, "截止日须为有效的年、月、日，以短横线分隔")


@router.get("/performance", response_model=StrategyPerformanceResponse, response_model_exclude_unset=True)
def strategy_performance(
    as_of: str | None = None,
    window_days: int = Query(default=45, ge=10, le=65),
    strategy_id: str | None = Query(default=None, max_length=32),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_strategy_performance_payload(db, window_days=window_days, strategy_id=strategy_id, as_of=_as_of(as_of))


@router.get("/history", response_model=StrategyHistoryResponse, response_model_exclude_unset=True)
def strategy_history(
    as_of: str | None = None,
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
        as_of=_as_of(as_of),
        days=days,
        limit=limit,
    )


@router.get("/evolution")
def strategy_evolution(db: DuckDBClient = Depends(get_db)) -> dict[str, Any]:
    return get_strategy_evolution_payload(db)


@router.post("/evolution/run")
async def run_strategy_evolution(
    body: StrategyEvolutionRunRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    if getattr(db, "read_only", False):
        cmd = dispatch(get_redis_runtime(settings),
            "strategy_evolution",
            {
                "days": body.days,
                "force_rescan": body.force_rescan,
                "hydrate_remote": body.hydrate_remote,
                "polish_with_llm": body.polish_with_llm,
            },
        )
        evo = get_strategy_evolution_payload(db)
        res: dict[str, Any] = {
            "ok": True,
            "queued": True,
            "action": "strategy_evolution",
            "command": cmd,
            "message": "已通知后台服务执行策略验真与进化",
        }
    else:
        res = sync_and_verify_strategy_arena(
            db,
            days=body.days,
            run_evolution=True,
            force_rescan=body.force_rescan,
            hydrate_remote=body.hydrate_remote,
        )
        # Optional Dual-Engine LLM polish on the top pending proposal diagnosis (zero failure if LLM_API_KEY unset)
        if body.polish_with_llm and res.get("ok"):
            try:
                reviewed = await polish_top_pending_proposal_with_llm(db, actor_user_id=admin.user_id)
            except Exception:
                reviewed = 0
            res["model_skipped"] = bool(res.get("proposals_generated") and not reviewed)
        res["local_only"] = bool(body.hydrate_remote and not (res.get("sync_info") or {}).get("synced"))
        evo = get_strategy_evolution_payload(db)
    finish_manual(get_redis_runtime(settings), "strategy_evolution", res, t0)
    write_audit_log(
        db,
        category="admin_action",
        action="strategy_evolution_run",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="strategy_evolution",
        resource_id="arena",
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before={"days": body.days, "force_rescan": body.force_rescan, "hydrate_remote": body.hydrate_remote},
        after={"ok": bool(res.get("ok")), "outcome":res["outcome"],"command_id":res.get("command_id"), "pending_count": evo.get("pending_count", 0)},
    )
    return {**res, "evolution": evo}


@router.post("/evolution/proposals/{proposal_id}/action")
def proposal_action(
    proposal_id: str,
    body: ProposalActionRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    before = get_proposal_snapshot(db, proposal_id)
    try:
        res = act_on_proposal(db, proposal_id, body.action, settings=settings, review_key=body.review_key)
    except impact.ReviewChanged as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    after = get_proposal_snapshot(db, proposal_id)
    write_audit_log(
        db,
        category="admin_action",
        action="strategy_proposal_action",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="strategy_proposal",
        resource_id=proposal_id,
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before=before,
        after={**after, "action": body.action, "version_id": res.get("version_id"), "rescan":res.get("rescan_state")},
    )
    return {**res, "evolution": get_strategy_evolution_payload(db)}


@router.post("/versions/{version_id}/rollback")
def version_rollback(
    version_id: str,
    request: Request,
    body: VersionActionRequest | None = None,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    before = get_version_snapshot(db, version_id)
    try:
        res = rollback_strategy_version(
            db, version_id, settings=settings, review_key=body.review_key if body else None
        )
    except impact.ReviewChanged as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except impact.RetiredStrategyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409 if before else 404, detail=str(exc)) from exc
    after = get_version_snapshot(db, version_id)
    write_audit_log(
        db,
        category="admin_action",
        action="strategy_rollback",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="strategy_version",
        resource_id=version_id,
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before=before,
        after={**after, "unchanged": bool(res.get("unchanged")),"rescan":res.get("rescan_state")},
    )
    return {**res, "evolution": get_strategy_evolution_payload(db)}


@router.post("/versions/{version_id}/retire")
def version_retire(
    version_id: str,
    request: Request,
    body: VersionActionRequest | None = None,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Retire and archive a SHADOW strategy version cleanly without mutating ACTIVE."""
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    before = get_version_snapshot(db, version_id)
    try:
        res = retire_strategy_version(db, version_id, review_key=body.review_key if body else None)
    except impact.ReviewChanged as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    after = get_version_snapshot(db, version_id)
    write_audit_log(
        db,
        category="admin_action",
        action="strategy_shadow_retire",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="strategy_version",
        resource_id=version_id,
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before=before,
        after={**after, "unchanged": bool(res.get("unchanged")),"rescan":res.get("rescan_state")},
    )
    return {**res, "evolution": get_strategy_evolution_payload(db)}
