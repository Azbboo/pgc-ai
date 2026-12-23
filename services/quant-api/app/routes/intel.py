"""PGC-AI v5.0 Intelligence, LHB, Hot Popularity, Catalyst News & Forum Clip Routes (/api/v1/intel)."""

from __future__ import annotations

import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, get_optional_user, require_admin
from app.config import Settings, get_settings
from app.domains.admin.command_results import finish_manual
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.domains.copilot.service import enforce_copilot_quota
from app.domains.intel.follow_service import (
    delete_follow,
    get_follows_feed,
    list_follows,
    mark_follows_read,
    upsert_follow,
)
from app.domains.membership.entitlement import (
    enforce_monthly_quota,
    get_monthly_clips_count,
    get_user_async_quota_lock,
)
from app.infra.redis_client import get_redis_runtime
from app.infra.worker_commands import dispatch
from app.services.clip_service import (
    delete_clip,
    get_author_scorecard,
    list_clips,
    parse_and_save_clip,
)
from app.services.intel_service import (
    get_catalyst_news_feed,
    get_daily_lhb_board,
    get_hot_rank_board,
    get_stock_intel_dossier,
    sync_intraday_intel,
    sync_postmarket_intel,
)
from app.services.llm_config_service import is_llm_configured
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/intel", tags=["intel"])


class ClipParseRequest(BaseModel):
    use_model: bool = False
    source_platform: str = Field(default="淘股吧", max_length=32)
    author_name: str = Field(default="未署名博主", max_length=64)
    title: str = Field(default="", max_length=160)
    raw_text: str = Field(default="", max_length=12000)
    image_base64: str | None = Field(default=None)
    trade_date: str | None = Field(default=None, max_length=12)


class IntelRefreshRequest(BaseModel):
    mode: Literal["intraday", "postmarket", "all"] = "all"
    trade_date: str | None = Field(default=None, max_length=12)


class FollowCreateRequest(BaseModel):
    target_type: Literal["STOCK", "SEAT", "KOL"]
    target_key: str = Field(..., min_length=1, max_length=128)
    target_name: str = Field(default="", max_length=128)
    note: str = Field(default="", max_length=240)


class FollowMarkReadRequest(BaseModel):
    follow_id: str | None = Field(default=None, max_length=36)


@router.get("/hot-ranks")
def intel_hot_ranks(
    source: str = Query(default="ALL", max_length=24),
    limit: int = Query(default=30, ge=5, le=80),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_hot_rank_board(db, source=source, limit=limit, user_id=user.user_id if user else "")


@router.get("/stock/{symbol}")
def intel_stock_dossier(
    symbol: str,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    uid = user.user_id if user else ""
    return get_stock_intel_dossier(db, symbol, user_id=uid)


@router.get("/lhb/daily")
def intel_lhb_daily(
    trade_date: str | None = Query(default=None, max_length=12),
    limit: int = Query(default=25, ge=5, le=60),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_daily_lhb_board(db, trade_date=trade_date, limit=limit)


@router.get("/news")
def intel_catalyst_news(
    q: str = Query(default="", max_length=64),
    limit: int = Query(default=30, ge=5, le=80),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return get_catalyst_news_feed(db, q=q, limit=limit)


@router.post("/refresh")
def intel_manual_refresh(
    body: IntelRefreshRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    if getattr(db, "read_only", False):
        cmd = dispatch(get_redis_runtime(settings),
            "intel_refresh",
            {"mode": body.mode, "trade_date": body.trade_date},
        )
        res: dict[str, Any] = {
            "synced": False,
            "queued": True,
            "action": "intel_refresh",
            "mode": body.mode,
            "command": cmd,
            "message": "已通知后台服务立即刷新情报缓存",
        }
    elif body.mode == "intraday":
        res = sync_intraday_intel(db, settings=settings, force=True, trade_date=body.trade_date)
    else:
        res = sync_postmarket_intel(db, settings=settings, trade_date=body.trade_date, force=True)
    finish_manual(get_redis_runtime(settings), "intel_refresh", res, t0)
    write_audit_log(
        db,
        category="admin_action",
        action="intel_refresh",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="intel",
        resource_id=body.mode,
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before={"mode": body.mode, "trade_date": body.trade_date},
        after=res,
    )
    return res


@router.post("/clips/parse")
async def intel_parse_clip(
    body: ClipParseRequest,
    request: Request = None,  # type: ignore[assignment]
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    async with get_user_async_quota_lock(user.user_id):
        enforce_monthly_quota(
            db,
            user.user_id,
            used_count=get_monthly_clips_count(db, user.user_id),
            requested_units=1,
            quota_key="clips_monthly",
            role=user.role,
            item_label="复盘剪报",
        )
        if body.use_model and (is_llm_configured(settings, db=db) or body.image_base64):
            enforce_copilot_quota(request, user, settings, db=db, agent_role="clip_parser")
        try:
            return await parse_and_save_clip(
                db,
                user_id=user.user_id,
                source_platform=body.source_platform,
                author_name=body.author_name,
                title=body.title,
                raw_text=body.raw_text,
                image_base64=body.image_base64,
                use_model=body.use_model,
                trade_date=body.trade_date,
                settings=settings,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/clips")
def intel_list_clips(
    trade_date: str | None = Query(default=None, max_length=12),
    author: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=25, ge=1, le=60),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    if user is None:
        return []
    return list_clips(db, user_id=user.user_id, trade_date=trade_date, author=author, limit=limit)


@router.delete("/clips/{clip_id}")
def intel_delete_clip(
    clip_id: str,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    ok = delete_clip(db, user_id=user.user_id, clip_id=clip_id)
    if not ok:
        raise HTTPException(status_code=404, detail="未找到该复盘剪藏记录")
    return {"deleted": True, "clip_id": clip_id}


@router.get("/authors/scorecard")
def intel_author_scorecard(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    if user is None:
        return []
    return get_author_scorecard(db, user_id=user.user_id)


@router.get("/follows")
def intel_list_follows(
    target_type: Literal["STOCK", "SEAT", "KOL"] | None = Query(default=None),
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return list_follows(db, user_id=user.user_id, target_type=target_type)


@router.post("/follows")
def intel_create_follow(
    body: FollowCreateRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        return upsert_follow(
            db,
            user_id=user.user_id,
            target_type=body.target_type,
            target_key=body.target_key,
            target_name=body.target_name,
            note=body.note,
            settings=settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/follows/{follow_id}")
def intel_delete_follow(
    follow_id: str,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    ok = delete_follow(db, user_id=user.user_id, follow_id=follow_id)
    if not ok:
        raise HTTPException(status_code=404, detail="未找到该关注记录")
    return {"deleted": True, "follow_id": follow_id}


@router.get("/follows/feed")
def intel_follows_feed(
    days: int = Query(default=7, ge=1, le=30),
    limit: int = Query(default=60, ge=5, le=150),
    target_type: Literal["STOCK", "SEAT", "KOL"] | None = Query(default=None),
    unread_only: bool = Query(default=False),
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_follows_feed(
        db,
        user_id=user.user_id,
        days=days,
        limit=limit,
        target_type=target_type,
        unread_only=unread_only,
        settings=settings,
    )


@router.post("/follows/mark-read")
def intel_mark_follows_read(
    body: FollowMarkReadRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    res = mark_follows_read(
        db,
        user_id=user.user_id,
        follow_id=body.follow_id,
        settings=settings,
    )
    if body.follow_id and not res.get("updated"):
        raise HTTPException(status_code=404, detail="未找到该关注记录")
    return res
