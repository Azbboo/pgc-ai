"""Stock AI Agents Routes (Sentinel / Stock Analyst with SSE Streaming / Daily Reviewer / Redacted LLM Config)."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, get_optional_user, require_admin
from app.config import Settings, get_settings
from app.domains.admin.schemas_llm_hub import ChatModelCatalogResponse
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.domains.audit.redaction import REDACTED_VALUE
from app.domains.copilot.service import enforce_copilot_quota, list_user_agent_history
from app.domains.trading_agent.schemas import AdvisorLens
from app.services.agent_service import (
    get_redacted_llm_status,
    run_daily_reviewer,
    run_sentinel_brief,
    run_stock_analyst,
    set_runtime_llm_config,
    stream_stock_analyst,
)
from app.services.llm_config_service import list_public_chat_models
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("/models", response_model=ChatModelCatalogResponse)
def chat_models(_user: AuthUser = Depends(get_current_user), db: DuckDBClient = Depends(get_db),
                settings: Settings = Depends(get_settings)):
    return list_public_chat_models(settings, db=db)


class DiagnoseRequest(BaseModel):
    model_profile_id: str | None = Field(default=None, max_length=64)
    lens: AdvisorLens = "balanced"
    deep_consult: bool = False
    session_id: str | None = Field(default=None, max_length=36)
    symbol: str = Field(..., min_length=1, max_length=32)
    question: str = Field(default="请诊断该股当前量价、均线、筹码与低吸买卖点风险", max_length=400)


class SentinelRequest(BaseModel):
    symbol: str | None = Field(default=None, max_length=32)
    event_text: str = Field(..., min_length=2, max_length=300)


class LlmTierRouteRequest(BaseModel):
    base_url: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=80)
    api_key: str | None = Field(default=None, max_length=256)
    enabled: bool | None = None


class LlmConfigUpdateRequest(BaseModel):
    base_url: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=80)
    api_key: str | None = Field(default=None, max_length=256)
    tier_routes: dict[str, LlmTierRouteRequest | None] | None = None


class AgentConfigResponse(BaseModel):
    llm_configured: bool
    base_url: str
    model: str
    engine_mode: str
    tier_routes: dict[str, dict[str, Any]] = Field(default_factory=dict)


@router.get("/config", response_model=AgentConfigResponse)
def get_agent_config(
    db: DuckDBClient = Depends(get_db), user: AuthUser | None = Depends(get_optional_user)
) -> dict[str, Any]:
    info = get_redacted_llm_status(db=db)
    if user and user.role == "admin":
        return info
    return {"llm_configured": info["llm_configured"], "engine_mode": info["engine_mode"],
            "model": "", "base_url": "", "tier_routes": {}}


@router.put("/config", response_model=AgentConfigResponse)
def update_agent_config(
    body: LlmConfigUpdateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Safely update platform-managed OpenAI-compatible LLM config without ever echoing the raw key."""
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    before_status = get_redacted_llm_status(settings=settings, db=db)
    before_audit = {
        **before_status,
        **({"api_key": REDACTED_VALUE} if before_status.get("llm_configured") else {}),
    }
    eff_key = None if body.api_key == REDACTED_VALUE else body.api_key
    routes_payload = (
        {k: (v.model_dump(exclude_unset=True) if v is not None else None) for k, v in body.tier_routes.items()}
        if body.tier_routes is not None
        else None
    )
    res = set_runtime_llm_config(
        body.base_url,
        body.model,
        eff_key,
        tier_routes=routes_payload,
        db=db,
        updated_by=admin.user_id,
        settings=settings,
    )
    after_audit = dict(res)
    if (isinstance(eff_key, str) and eff_key.strip()) or res.get("llm_configured"):
        after_audit["api_key"] = REDACTED_VALUE
    write_audit_log(
        db,
        category="admin_action",
        action="llm_config_update",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="llm_config",
        resource_id="global",
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before=before_audit,
        after=after_audit,
    )
    return res


@router.post("/diagnose")
async def diagnose_stock(
    body: DiagnoseRequest,
    request: Request,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    enforce_copilot_quota(request, user, settings, db=db, agent_role="analyst", symbol=body.symbol)
    uid = user.user_id if user else ""
    return await run_stock_analyst(db, uid, settings=settings, **body.model_dump())


@router.post("/diagnose/stream")
async def diagnose_stock_stream(
    body: DiagnoseRequest,
    request: Request,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    enforce_copilot_quota(request, user, settings, db=db, agent_role="analyst", symbol=body.symbol)
    uid = user.user_id if user else ""
    return StreamingResponse(
        stream_stock_analyst(db, uid, settings=settings, **body.model_dump()),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/sentinel-brief")
async def sentinel_brief(
    body: SentinelRequest,
    request: Request,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    enforce_copilot_quota(request, user, settings, db=db, agent_role="sentinel", symbol=body.symbol or "")
    uid = user.user_id if user else ""
    return await run_sentinel_brief(db, uid, body.symbol, body.event_text, settings=settings)


@router.post("/daily-review")
async def daily_review(
    request: Request,
    trade_date: str | None = Query(default=None),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    enforce_copilot_quota(request, user, settings, db=db, agent_role="reviewer", symbol="")
    uid = user.user_id if user else ""
    return await run_daily_reviewer(db, uid, trade_date=trade_date, settings=settings)


@router.get("/history")
def agent_history(
    limit: int = Query(default=20, ge=1, le=60),
    market: str = Query(default="CN_A", max_length=8),
    symbol: str | None = Query(default=None, max_length=32),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    if not user:
        return []
    return list_user_agent_history(db, user.user_id, market=market, symbol=symbol, limit=limit)
