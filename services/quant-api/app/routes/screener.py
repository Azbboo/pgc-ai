"""v4.0 Full-Market Real Stock Screener & AI Research Pool Routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_optional_user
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
from app.services.strategy_evolution_service import audit_user_battle_plan
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(tags=["screener"])


class ResearchPoolAddRequest(BaseModel):
    symbols: list[str] = Field(..., min_length=1, max_length=15)
    source_tag: str = Field(default="选股入池", max_length=32)
    source_strategy: str = Field(default="", max_length=48)
    planned_pct: int | None = Field(default=None, ge=0, le=100)


class BattlePlanMetaUpdateRequest(BaseModel):
    plan_status: str | None = Field(default=None, max_length=16)
    planned_pct: int | None = Field(default=None, ge=0, le=100)
    alerts_mounted: bool | None = None


@router.get("/screener/volume")
def screener_volume(
    min_vol_mult: float = Query(default=1.5, ge=0.5, le=20.0),
    max_vol_mult: float = Query(default=3.5, ge=1.0, le=30.0),
    min_pct: float = Query(default=2.0, ge=-10.0, le=20.0),
    max_pct: float = Query(default=20.5, ge=-10.0, le=30.5),
    min_amount_yi: float = Query(default=2.0, ge=0.0, le=200.0),
    bullish_only: bool = Query(default=True),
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
def screener_refresh(db: DuckDBClient = Depends(get_db)) -> dict[str, Any]:
    return ensure_screener_window(db, days=10, force=True)


@router.get("/research-pool")
def get_research_pool(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    uid = user.user_id if user else "user-demo-trader"
    return list_research_pool(db, uid)


@router.post("/research-pool/add")
def post_research_pool_add(
    body: ResearchPoolAddRequest,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    uid = user.user_id if user else "user-demo-trader"
    return add_and_analyze_pool(
        db,
        uid,
        symbols=body.symbols,
        source_tag=body.source_tag,
        source_strategy=body.source_strategy,
        planned_pct=body.planned_pct,
    )


@router.patch("/research-pool/{symbol}/meta")
def patch_research_pool_meta(
    symbol: str,
    body: BattlePlanMetaUpdateRequest,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    uid = user.user_id if user else "user-demo-trader"
    return update_battle_plan_meta(
        db,
        uid,
        symbol,
        plan_status=body.plan_status,
        planned_pct=body.planned_pct,
        alerts_mounted=body.alerts_mounted,
    )


@router.post("/research-pool/audit")
def post_research_pool_audit(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    uid = user.user_id if user else "user-demo-trader"
    updated = audit_user_battle_plan(db)
    return {"audited": updated, "items": list_research_pool(db, uid)}


@router.post("/research-pool/reanalyze")
def post_research_pool_reanalyze(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    uid = user.user_id if user else "user-demo-trader"
    existing = list_research_pool(db, uid)
    if not existing:
        return []
    for item in existing:
        add_and_analyze_pool(db, uid, symbols=[item["symbol"]], source_tag=item["source_tag"])
    return list_research_pool(db, uid)


@router.delete("/research-pool/{pool_id}")
def delete_research_pool_item(
    pool_id: str,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    uid = user.user_id if user else "user-demo-trader"
    db.execute(
        "DELETE FROM user_research_pool WHERE pool_id = ? AND user_id = ?",
        [pool_id, uid],
    )
    return list_research_pool(db, uid)
