"""Stock AI Agents Routes (Sentinel / Stock Analyst with SSE Streaming / Daily Reviewer / Redacted LLM Config)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_optional_user, require_admin
from app.config import Settings, get_settings
from app.domains.copilot.service import enforce_copilot_quota, list_user_agent_history
from app.services.agent_service import (
    get_redacted_llm_status,
    run_daily_reviewer,
    run_sentinel_brief,
    run_stock_analyst,
    set_runtime_llm_config,
    stream_stock_analyst,
)
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/agents", tags=["agents"])


class DiagnoseRequest(BaseModel):
    symbol: str = Field(..., min_length=4, max_length=16)
    question: str = Field(default="请诊断该股当前量价、均线、筹码与低吸买卖点风险", max_length=400)


class SentinelRequest(BaseModel):
    symbol: str | None = Field(default=None, max_length=16)
    event_text: str = Field(..., min_length=2, max_length=300)


class LlmConfigUpdateRequest(BaseModel):
    base_url: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=80)
    api_key: str | None = Field(default=None, max_length=256)


class AgentConfigResponse(BaseModel):
    llm_configured: bool
    base_url: str
    model: str
    engine_mode: str


@router.get("/config", response_model=AgentConfigResponse)
def get_agent_config() -> dict[str, Any]:
    return get_redacted_llm_status()


@router.put("/config", response_model=AgentConfigResponse)
def update_agent_config(
    body: LlmConfigUpdateRequest,
    _admin: AuthUser = Depends(require_admin),
) -> dict[str, Any]:
    """Safely update platform-managed OpenAI-compatible LLM config without ever echoing the raw key."""
    return set_runtime_llm_config(body.base_url, body.model, body.api_key)


@router.post("/diagnose")
async def diagnose_stock(
    body: DiagnoseRequest,
    request: Request,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    enforce_copilot_quota(request, user, settings)
    uid = user.user_id if user else ""
    return await run_stock_analyst(db, uid, body.symbol, body.question)


@router.post("/diagnose/stream")
async def diagnose_stock_stream(
    body: DiagnoseRequest,
    request: Request,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    enforce_copilot_quota(request, user, settings)
    uid = user.user_id if user else ""
    return StreamingResponse(
        stream_stock_analyst(db, uid, body.symbol, body.question),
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
    enforce_copilot_quota(request, user, settings)
    uid = user.user_id if user else ""
    return await run_sentinel_brief(db, uid, body.symbol, body.event_text)


@router.post("/daily-review")
async def daily_review(
    request: Request,
    trade_date: str | None = Query(default=None),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    enforce_copilot_quota(request, user, settings)
    uid = user.user_id if user else ""
    return await run_daily_reviewer(db, uid, trade_date=trade_date)


@router.get("/history")
def agent_history(
    limit: int = Query(default=20, ge=1, le=60),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    if not user:
        return []
    return list_user_agent_history(db, user.user_id, limit=limit)
