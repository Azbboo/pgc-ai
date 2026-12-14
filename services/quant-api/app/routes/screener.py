"""v4.0 Full-Market Real Stock Screener & AI Research Pool Routes."""

from __future__ import annotations

import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, get_optional_user, require_admin
from app.config import Settings, get_settings
from app.domains.admin.command_results import finish_manual
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.domains.screener.selection import SelectionRef
from app.domains.screener.service import (
    audit_research_pool,
    reanalyze_research_pool,
    remove_research_pool_entry,
    transition_research_pool_item,
)
from app.infra.redis_client import get_redis_runtime
from app.infra.worker_commands import dispatch
from app.services.research_pool_service import (
    add_and_analyze_pool,
    list_research_pool,
    update_battle_plan_meta,
)
from app.services.screener_service import (
    ensure_screener_window,
    scan_first_board_pullback,
    scan_first_boards,
    scan_volume_breakout,
)
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(tags=["screener"])


class ResearchPoolAddRequest(BaseModel):
    selection: SelectionRef | None = None
    symbols: list[str] = Field(..., min_length=1, max_length=15)
    source_tag: str = Field(default="选股入池", max_length=32)
    source_strategy: str = Field(default="", max_length=48)
    planned_pct: int | None = Field(default=None, ge=0, le=100)


class BattlePlanMetaUpdateRequest(BaseModel):
    version: str | None = Field(default=None,pattern=r"^[a-f0-9]{24}$")
    plan_status: Literal["WATCH", "READY", "EXECUTED", "CANCELLED", "ARCHIVED"] | None = None
    planned_pct: int | None = Field(default=None, ge=0, le=100)
    alerts_mounted: bool | None = None


class ResearchPoolTransitionRequest(BaseModel):
    version: str | None = Field(default=None,pattern=r"^[a-f0-9]{24}$")
    action: Literal[
        "CONFIRM_ENTRY",
        "MARK_EXITED",
        "ELIMINATE",
        "RESET_WATCH",
        "SET_ENTRY_MODE",
        "EVALUATE_V3",
    ]
    entry_price: float | None = Field(default=None, ge=0.01, le=999999, multiple_of=0.01, allow_inf_nan=False)
    entry_mode: Literal["RIGHT_DIP", "BREAKOUT_RETEST", "AUC_CONFIRM"] | None = None
    exit_reason: str = Field(default="", max_length=120)
    mount_defense_alert: bool = False


@router.get("/screener/volume")
def screener_volume(
    min_vol_mult: float = Query(default=1.5, ge=0.5, le=20.0),
    max_vol_mult: float = Query(default=3.5, ge=1.0, le=30.0),
    min_pct: float = Query(default=2.0, ge=-10.0, le=20.0),
    max_pct: float = Query(default=20.5, ge=-10.0, le=30.5),
    min_amount_yi: float = Query(default=2.0, ge=0.0, le=200.0),
    bullish_only: bool = Query(default=True),
    sector_code: str = Query(default="", max_length=64),
    sector_level: str = Query(default="SUPER", pattern="^(SUPER|INDUSTRY|CONCEPT)$"),
    limit: int = Query(default=60, ge=5, le=120),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return scan_volume_breakout(
        db,
        min_vol_mult=min_vol_mult,
        max_vol_mult=max_vol_mult,
        min_pct=min_pct,
        max_pct=max_pct,
        min_amount_yi=min_amount_yi,
        bullish_only=bullish_only,
        sector_code=sector_code,
        sector_level=sector_level,
        limit=limit,
    )


@router.get("/screener/first-boards")
def screener_first_boards(
    before_time: str = Query(default="15:00", max_length=8),
    zero_break_only: bool = Query(default=False),
    min_fd_yi: float = Query(default=0.0, ge=0.0, le=50.0),
    min_amount_yi: float = Query(default=1.0, ge=0.0, le=200.0),
    limit: int = Query(default=80, ge=5, le=150),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return scan_first_boards(
        db,
        before_time=before_time,
        zero_break_only=zero_break_only,
        min_fd_yi=min_fd_yi,
        min_amount_yi=min_amount_yi,
        limit=limit,
    )


@router.get("/screener/first-board-pullback")
def screener_first_board_pullback(
    lookback_days: int = Query(default=8, ge=2, le=12),
    max_shrink_ratio: float = Query(default=0.85, ge=0.2, le=1.5),
    above_ma10_only: bool = Query(default=True),
    limit: int = Query(default=60, ge=5, le=120),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return scan_first_board_pullback(
        db,
        lookback_days=lookback_days,
        max_shrink_ratio=max_shrink_ratio,
        above_ma10_only=above_ma10_only,
        limit=limit,
    )


@router.post("/screener/refresh")
def screener_refresh(
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    if getattr(db, "read_only", False):
        cmd = dispatch(get_redis_runtime(settings), "screener_refresh", {"days": 10})
        res: dict[str, Any] = {
            "synced": False,
            "queued": True,
            "action": "screener_refresh",
            "command": cmd,
            "message": "已通知后台服务立即刷新全市场行情快照",
        }
    else:
        res = ensure_screener_window(db, days=10, force=True)
    finish_manual(get_redis_runtime(settings), "screener_refresh", res, t0)
    write_audit_log(
        db,
        category="admin_action",
        action="screener_refresh",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="screener_snapshot",
        resource_id="rolling_10d",
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before={},
        after=res,
    )
    return res


@router.get("/research-pool")
def get_research_pool(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    if user is None:
        return []
    return list_research_pool(db, user.user_id)


@router.post("/research-pool/add")
def post_research_pool_add(
    body: ResearchPoolAddRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return add_and_analyze_pool(
        db,
        user.user_id,
        symbols=body.symbols,
        selection=body.selection,
        source_tag=body.source_tag,
        source_strategy=body.source_strategy,
        planned_pct=body.planned_pct,
    )


@router.patch("/research-pool/{symbol}/meta")
def patch_research_pool_meta(
    symbol: str,
    body: BattlePlanMetaUpdateRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return update_battle_plan_meta(
        db,
        user.user_id,
        symbol,
        plan_status=body.plan_status,
        planned_pct=body.planned_pct,
        alerts_mounted=body.alerts_mounted,
        expected=body.version,
    )


@router.post("/research-pool/audit")
def post_research_pool_audit(
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return audit_research_pool(db, user.user_id)


@router.post("/research-pool/reanalyze")
def post_research_pool_reanalyze(
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return reanalyze_research_pool(db, user.user_id)


@router.post("/research-pool/{pool_id}/transition")
def post_research_pool_transition(
    pool_id: str,
    body: ResearchPoolTransitionRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return transition_research_pool_item(
        db,
        user.user_id,
        pool_id,
        body.action,
        entry_price=body.entry_price,
        entry_mode=body.entry_mode,
        exit_reason=body.exit_reason,
        mount_defense_alert=body.mount_defense_alert,
        expected=body.version,
        role=user.role,
    )


@router.delete("/research-pool/{pool_id}")
def delete_research_pool_item(
    pool_id: str,
    version: str | None = Query(default=None, pattern=r"^[a-f0-9]{24}$"),
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return remove_research_pool_entry(db, user.user_id, pool_id, version)
