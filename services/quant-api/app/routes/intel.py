"""PGC-AI v5.0 Intelligence, LHB, Hot Popularity, Catalyst News & Forum Clip Routes (/api/v1/intel)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_optional_user
from app.config import Settings, get_settings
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
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/intel", tags=["intel"])


class ClipParseRequest(BaseModel):
    source_platform: str = Field(default="淘股吧", max_length=32)
    author_name: str = Field(default="未署名博主", max_length=64)
    title: str = Field(default="", max_length=160)
    raw_text: str = Field(default="", max_length=12000)
    image_base64: str | None = Field(default=None)
    trade_date: str | None = Field(default=None, max_length=12)


class IntelRefreshRequest(BaseModel):
    mode: Literal["intraday", "postmarket", "all"] = "all"
    trade_date: str | None = Field(default=None, max_length=12)


@router.get("/hot-ranks")
def intel_hot_ranks(
    source: str = Query(default="ALL", max_length=24),
    limit: int = Query(default=30, ge=5, le=80),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_hot_rank_board(db, source=source, limit=limit)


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
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    if body.mode == "intraday":
        return sync_intraday_intel(db, settings=settings, force=True)
    return sync_postmarket_intel(db, settings=settings, trade_date=body.trade_date, force=True)


@router.post("/clips/parse")
async def intel_parse_clip(
    body: ClipParseRequest,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    uid = user.user_id if user else "user-demo-trader"
    try:
        return await parse_and_save_clip(
            db,
            user_id=uid,
            source_platform=body.source_platform,
            author_name=body.author_name,
            title=body.title,
            raw_text=body.raw_text,
            image_base64=body.image_base64,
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
    uid = user.user_id if user else "user-demo-trader"
    return list_clips(db, user_id=uid, trade_date=trade_date, author=author, limit=limit)


@router.delete("/clips/{clip_id}")
def intel_delete_clip(
    clip_id: str,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    uid = user.user_id if user else "user-demo-trader"
    ok = delete_clip(db, user_id=uid, clip_id=clip_id)
    if not ok:
        raise HTTPException(status_code=404, detail="未找到该复盘剪藏记录")
    return {"deleted": True, "clip_id": clip_id}


@router.get("/authors/scorecard")
def intel_author_scorecard(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    uid = user.user_id if user else "user-demo-trader"
    return get_author_scorecard(db, user_id=uid)
