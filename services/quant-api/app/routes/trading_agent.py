"""Unified Trading & Intelligence Agent HTTP + SSE Routes (/api/v1/trading-agent & /api/v1/admin/ops/agent-*).

Zero raw SQL in routes; all business logic delegates to `app.domains.trading_agent.*`.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.auth.security import AuthUser, get_current_user, get_optional_user, require_admin
from app.config import Settings, get_settings
from app.connectors.research_sources.web_search import get_redacted_search_config, set_search_config
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.domains.copilot.service import enforce_copilot_quota
from app.domains.trading_agent import response_schemas as responses
from app.domains.trading_agent.collector_service import query_intel_raw_feed
from app.domains.trading_agent.daily_orchestrator import (
    get_agent_policy,
    run_scheduled_slot,
    set_agent_policy,
)
from app.domains.trading_agent.ledger_memory_service import (
    get_ledger_scorecard,
    list_episodic_memories,
    update_episodic_memory_status,
)
from app.domains.trading_agent.member_actions import hidden_picks, observe_stock
from app.domains.trading_agent.profile_service import (
    get_trading_profile,
    profile_history,
    update_trading_profile,
)
from app.domains.trading_agent.proposal_service import list_user_proposals, resolve_proposal
from app.domains.trading_agent.runtime import stream_trading_advisor_chat
from app.domains.trading_agent.schemas import (
    AdminAgentConfigUpdateRequest,
    AdminAgentTriggerRequest,
    AdminAgentTriggerResponse,
    AdvisorChatRequest,
    MemoryStatusRequest,
    MissionRunRequest,
    ObserveStockRequest,
    PickActionRequest,
    ProposalResolveRequest,
    TradingProfileUpdateRequest,
)
from app.domains.trading_agent.service import (
    get_agent_run_detail,
    get_atlas_catalyst_overlays,
    get_latest_briefings_bundle,
    get_review_ai_picks,
    get_stock_agent_verdict,
    handle_pick_user_action,
    list_agent_runs,
    stream_user_research_mission,
)
from app.routes.trading_agent_memories import router as memories_router
from app.services.llm_config_service import get_redacted_llm_status, set_runtime_llm_config
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(tags=["trading-agent"])
router.include_router(memories_router)


def _member(
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthUser:
    if not user.user_id or user.user_id == "user-demo-trader":
        raise HTTPException(403, "请先登录个人账户")
    # Recheck platform authority against the account record before showing or approving shared drafts.
    return require_admin(user, db, settings) if user.role == "admin" else user


@router.get("/trading-agent/feed")
def trading_agent_intel_feed(
    category: str = Query(default="ALL", max_length=24),
    track_key: str = Query(default="", max_length=48),
    q: str = Query(default="", max_length=80),
    limit: int = Query(default=40, ge=5, le=100),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return query_intel_raw_feed(db, category=category, track_key=track_key, q=q, limit=limit)


@router.get("/trading-agent/briefings/latest", response_model=responses.BriefingPicks, response_model_exclude_unset=True)
def trading_agent_latest_briefings(
    market: str = Query(default="CN_A", pattern="^CN_A$"),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    uid = user.user_id if user else ""
    return get_latest_briefings_bundle(db, user_id=uid, market=market)


@router.get("/trading-agent/runs")
def trading_agent_list_runs(
    limit: int = Query(default=20, ge=1, le=50),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return list_agent_runs(db, user_id=user.user_id if user else "", limit=limit)


@router.get("/trading-agent/runs/{run_id}", response_model=responses.BriefingPicks, response_model_exclude_unset=True)
def trading_agent_run_detail(
    run_id: str,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_agent_run_detail(db, run_id, user_id=user.user_id if user else "")


@router.post("/trading-agent/missions/stream")
async def trading_agent_mission_stream(
    body: MissionRunRequest,
    request: Request,
    user: AuthUser = Depends(_member),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    enforce_copilot_quota(request, user, settings, db=db, agent_role="intel_mission", symbol="")
    return StreamingResponse(
        stream_user_research_mission(
            db,
            user_id=user.user_id,
            query=body.query,
            style_mode=body.style_mode,
            include_web_search=body.include_web_search,
            include_personal_clips=body.include_personal_clips,
            max_picks=body.max_picks,
            settings=settings,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/trading-agent/chat/stream")
async def trading_agent_chat_stream(
    body: AdvisorChatRequest,
    request: Request,
    user: AuthUser = Depends(_member),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    enforce_copilot_quota(request, user, settings, db=db, agent_role="trading_advisor", symbol=body.symbol or "")
    return StreamingResponse(
        stream_trading_advisor_chat(
            db,
            user_id=user.user_id,
            message=body.message,
            session_id=body.session_id,
            symbol=body.symbol,
            market=body.market,
            deep_consult=body.deep_consult,
            model_profile_id=body.model_profile_id,
            lens=body.lens,
            settings=settings,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/trading-agent/stock/{symbol}/verdict", response_model=responses.AgentVerdict, response_model_exclude_unset=True)
def trading_agent_stock_verdict(
    symbol: str,
    pick_id: str = Query(default="", max_length=36),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_stock_agent_verdict(db, symbol, user_id=user.user_id if user else "", pick_id=pick_id)


@router.get("/trading-agent/atlas-overlays")
def trading_agent_atlas_overlays(
    trade_date: str | None = Query(default=None, max_length=12),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_atlas_catalyst_overlays(db, trade_date=trade_date)


@router.get("/trading-agent/review-picks", response_model=responses.ReviewPicks, response_model_exclude_unset=True)
def trading_agent_review_picks(
    trade_date: str | None = Query(default=None, max_length=12),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_review_ai_picks(db, user_id=user.user_id if user else "", trade_date=trade_date)


@router.post("/trading-agent/observe", response_model=responses.StockObservation, response_model_exclude_unset=True)
def trading_agent_observe_stock(
    body: ObserveStockRequest,
    user: AuthUser = Depends(_member),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return observe_stock(db, user_id=user.user_id, action=body.action, symbol=body.symbol, role=user.role)


@router.get("/trading-agent/hidden-picks", response_model=list[responses.HiddenPick], response_model_exclude_unset=True)
def trading_agent_hidden_picks(
    offset: int = Query(default=0, ge=0, le=1_000_000),
    user: AuthUser = Depends(_member),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return hidden_picks(db, user.user_id, offset=offset)


@router.post("/trading-agent/picks/{pick_id}/action")
def trading_agent_pick_action(
    pick_id: str,
    body: PickActionRequest,
    user: AuthUser = Depends(_member),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return handle_pick_user_action(
        db,
        user_id=user.user_id,
        pick_id=pick_id,
        action=body.action,
        group_name=body.group_name,
        planned_pct=body.planned_pct,
        role=user.role,
    )


@router.get("/trading-agent/proposals")
def trading_agent_list_proposals(
    status: str | None = Query(default=None, max_length=24),
    offset: int = Query(default=0, ge=0, le=1_000_000),
    user: AuthUser = Depends(_member),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    is_admin = user.role.strip().lower() == "admin"
    return list_user_proposals(db, user.user_id, status=status, include_admin_strategy=is_admin, offset=offset)


@router.post("/trading-agent/proposals/{proposal_id}/resolve")
def trading_agent_resolve_proposal(
    proposal_id: str,
    body: ProposalResolveRequest,
    user: AuthUser = Depends(_member),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return resolve_proposal(
        db,
        proposal_id=proposal_id,
        user_id=user.user_id,
        decision=body.decision,
        payload_override=body.payload_override,
        note=body.note,
        role=user.role,
    )


@router.get("/trading-agent/ledger")
def trading_agent_ledger(
    limit: int = Query(default=30, ge=5, le=100),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_ledger_scorecard(db, user_id=user.user_id if user else "", limit=limit)


@router.get("/trading-agent/memories")
def trading_agent_memories(
    limit: int = Query(default=30, ge=5, le=80),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return list_episodic_memories(db, user_id=user.user_id if user else "", limit=limit)


@router.patch("/trading-agent/memories/{memory_id}")
def trading_agent_update_memory(
    memory_id: str,
    body: MemoryStatusRequest,
    user: AuthUser = Depends(_member),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return update_episodic_memory_status(
        db,
        memory_id=memory_id,
        user_id=user.user_id,
        is_admin=user.role.strip().lower() == "admin",
        is_active=body.is_active,
        weight=body.weight,
    )


@router.get("/trading-agent/profile")
def trading_agent_get_profile(
    user: AuthUser = Depends(_member),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_trading_profile(db, user.user_id)


@router.get("/trading-agent/profile/history", response_model=list[responses.AdvisorProfileRevision], response_model_exclude_unset=True)
def trading_agent_profile_history(
    user: AuthUser = Depends(_member),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return profile_history(db, user.user_id)


@router.put("/trading-agent/profile")
def trading_agent_put_profile(
    body: TradingProfileUpdateRequest,
    user: AuthUser = Depends(_member),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return update_trading_profile(db, user.user_id, body.model_dump(exclude_unset=True))


# --- Admin Ops Endpoints (strict require_admin + redacted keys + audit trail) ---


@router.get("/admin/ops/agent-config")
def admin_get_agent_ops_config(
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return {
        "llm": get_redacted_llm_status(settings=settings, db=db),
        "search": get_redacted_search_config(db=db, settings=settings),
        "policy": get_agent_policy(db),
    }


@router.put("/admin/ops/agent-config")
def admin_put_agent_ops_config(
    body: AdminAgentConfigUpdateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    before = {
        "llm": get_redacted_llm_status(settings=settings, db=db),
        "search": get_redacted_search_config(db=db, settings=settings),
        "policy": get_agent_policy(db),
    }

    if any(
        v is not None
        for v in (body.fast_model, body.reasoning_model, body.pro_model, body.risk_model, body.tier_routes)
    ):
        routes_payload = (
            {k: (v.model_dump(exclude_unset=True) if v is not None else None) for k, v in body.tier_routes.items()}
            if body.tier_routes is not None
            else None
        )
        set_runtime_llm_config(
            None,
            None,
            None,
            fast_model=body.fast_model,
            reasoning_model=body.reasoning_model,
            pro_model=body.pro_model,
            risk_model=body.risk_model,
            tier_routes=routes_payload,
            db=db,
            updated_by=admin.user_id,
            settings=settings,
        )

    if any(
        v is not None
        for v in (body.search_enabled, body.bocha_api_key, body.tavily_api_key, body.preferred_cn, body.preferred_global)
    ):
        set_search_config(
            db,
            enabled=body.search_enabled,
            bocha_api_key=body.bocha_api_key,
            tavily_api_key=body.tavily_api_key,
            preferred_cn=body.preferred_cn,
            preferred_global=body.preferred_global,
            updated_by=admin.user_id,
            settings=settings,
        )

    policy_updates = {
        "max_daily_auto_picks": body.max_daily_auto_picks,
        "intraday_poll_minutes": body.intraday_poll_minutes,
        "enable_premarket": body.enable_premarket,
        "enable_auction": body.enable_auction,
        "enable_intraday": body.enable_intraday,
        "enable_postmarket": body.enable_postmarket,
    }
    if any(v is not None for v in policy_updates.values()):
        set_agent_policy(db, policy_updates, updated_by=admin.user_id)

    after = {
        "llm": get_redacted_llm_status(settings=settings, db=db),
        "search": get_redacted_search_config(db=db, settings=settings),
        "policy": get_agent_policy(db),
    }
    write_audit_log(
        db,
        category="admin_action",
        action="agent_ops_config_update",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="agent_config",
        resource_id="global",
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before=before,
        after=after,
    )
    return after


@router.post("/admin/ops/agent-trigger", response_model=AdminAgentTriggerResponse)
async def admin_trigger_agent_slot(
    body: AdminAgentTriggerRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    if body.slot_kind == "POSTMARKET_1730":
        from uuid import uuid4

        from app.domains.market import sessions
        from app.domains.review.panoramic.focus_ai_store import request_judge

        res = request_judge(
            db, body.trade_date or str(sessions.now_cn().date()), uuid4().hex, whole=True, offline=body.offline_only
        )
    else:
        res = await run_scheduled_slot(
            db,
            slot_kind=body.slot_kind,
            trade_date=body.trade_date,
            style_mode=body.style_mode,
            offline_only=body.offline_only,
            settings=settings,
            bypass_lock=True,
        )
        res.update(asynchronous=False, reused=False, status="SKIPPED" if res.get("skipped") else "COMPLETED",
                   kind="AUTO", offline_only=body.offline_only, published_at=None,
                   note="本时段未触发任务" if res.get("skipped") else "本时段任务已完成")
        res.setdefault("run_id", None)
        res.setdefault("picks_count", None)
    res["slot_kind"] = body.slot_kind
    write_audit_log(
        db,
        category="admin_action",
        action="agent_slot_manual_trigger",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="agent_slot",
        resource_id=body.slot_kind,
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before={"slot_kind": body.slot_kind, "trade_date": body.trade_date},
        after=res,
    )
    return res
