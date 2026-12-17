"""Shared lobby HTTP endpoints. Guest reads follow the workspace policy in the registry."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.auth.security import AuthUser, get_current_user, get_optional_user, require_admin
from app.domains.admin.settings_store import barrage_enabled, barrage_strategy_signals_enabled
from app.domains.barrage import admin, service
from app.domains.barrage.schemas import (
    BarrageActionResponse,
    BarrageFeedResponse,
    BarrageMessageItem,
    BarrageMuteItem,
    BarrageMuteRequest,
    BarragePostRequest,
    BarrageReactResponse,
    BarrageSettingsRequest,
    BarrageSettingsResponse,
    Channel,
    SourceFilter,
)
from app.domains.barrage.strategy_signals import publish_admin_test_strategy_signal
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/barrage", tags=["barrage"])
Database = Annotated[DuckDBClient, Depends(get_db)]
Member = Annotated[AuthUser, Depends(get_current_user)]
Administrator = Annotated[AuthUser, Depends(require_admin)]


@router.get("/recent", response_model=BarrageFeedResponse)
def get_barrage_recent(
    db: Database,
    user: Annotated[AuthUser | None, Depends(get_optional_user)],
    channel: Channel = "CN_A",
    symbol: str | None = Query(None, max_length=32),
    limit: int = Query(50, ge=1, le=100),
    source: SourceFilter = "ALL",
) -> BarrageFeedResponse:
    """最新弹幕在前。热议仅统计所选频道近 30 分钟的股民发言，不受来源、标的和条数限制。"""
    return service.recent_barrage(db, get_redis_runtime(), user, channel, symbol, limit, source=source)


@router.post("/messages", response_model=BarrageMessageItem)
def post_barrage_message(body: BarragePostRequest, db: Database, user: Member) -> BarrageMessageItem:
    return service.post_barrage_message(db, get_redis_runtime(), body, user)


@router.post("/messages/{message_id}/react", response_model=BarrageReactResponse)
def toggle_barrage_reaction(message_id: str, db: Database, user: Member) -> BarrageReactResponse:
    return service.toggle_barrage_reaction(db, get_redis_runtime(), message_id, user)


@router.delete("/messages/{message_id}", response_model=BarrageActionResponse)
def delete_barrage_message(message_id: str, db: Database, actor: Administrator) -> BarrageActionResponse:
    return admin.delete_barrage_message(db, get_redis_runtime(), message_id, actor)


@router.get("/mutes", response_model=list[BarrageMuteItem])
def list_barrage_mutes(db: Database, actor: Administrator) -> list[BarrageMuteItem]:
    return admin.list_barrage_mutes(db)


@router.post("/mutes", response_model=BarrageMuteItem)
def mute_barrage_user(body: BarrageMuteRequest, db: Database, actor: Administrator) -> BarrageMuteItem:
    return admin.mute_barrage_user(db, get_redis_runtime(), body, actor)


@router.delete("/mutes/{user_id}", response_model=BarrageActionResponse)
def unmute_barrage_user(user_id: str, db: Database, actor: Administrator) -> BarrageActionResponse:
    return admin.unmute_barrage_user(db, user_id, actor)


@router.get("/settings", response_model=BarrageSettingsResponse)
def get_barrage_settings(db: Database, actor: Administrator) -> BarrageSettingsResponse:
    return BarrageSettingsResponse(
        enabled=barrage_enabled(db), strategy_signals_enabled=barrage_strategy_signals_enabled(db)
    )


@router.put("/settings", response_model=BarrageSettingsResponse)
def update_barrage_settings(
    body: BarrageSettingsRequest,
    db: Database,
    actor: Administrator,
) -> BarrageSettingsResponse:
    return admin.update_barrage_settings(
        db,
        get_redis_runtime(),
        enabled=body.enabled,
        strategy_signals_enabled=body.strategy_signals_enabled,
        actor=actor,
    )


@router.post("/admin/test-signal", response_model=BarrageMessageItem)
def test_strategy_signal(db: Database, actor: Administrator) -> BarrageMessageItem:
    return publish_admin_test_strategy_signal(db, get_redis_runtime(), actor)
