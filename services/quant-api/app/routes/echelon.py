"""Board Ladder, 5-Day Promotion Evolution, Capital Flow Sankey, Sector Heatmap & 10-Day Safety Space routes."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_optional_user
from app.domains.echelon.safety_space_service import (
    build_safety_space_matrix,
    compute_single_stock_safety,
)
from app.domains.echelon.service import get_board_ladder_payload
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/echelon", tags=["echelon"])


class SafetySimulateRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    trade_date: str | None = Field(default=None, max_length=16)
    mode: Literal["EXACT", "SIMPLE"] = "EXACT"
    assumed_index_pct: float = Field(default=0.0, ge=-10.0, le=10.0)
    custom_overrides: dict[Annotated[int, Field(ge=1, le=10)], Annotated[float, Field(ge=-30, le=30)]] = (
        Field(default_factory=dict, max_length=10)
    )


@router.get("/board-ladder")
def get_board_ladder(
    trade_date: str = Query(..., description="ISO date YYYY-MM-DD"),
    sector_sort: Literal["turnover", "resonance"] = Query(default="turnover"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_board_ladder_payload(db, trade_date, sector_sort=sector_sort)


@router.get("/safety-space", summary="全市场异动预警与未来十日安全空间推演")
def get_safety_space(
    response: Response,
    trade_date: str | None = Query(default=None, description="ISO date YYYY-MM-DD"),
    pool: str = Query(
        default="all_danger", description="all_danger（全市场高危异动预警）|limit_10|limit_20|limit_30|ladder_2plus|hot_10d|watchlist"
    ),
    mode: Literal["EXACT", "SIMPLE"] = Query(default="EXACT"),
    assumed_index_pct: float = Query(default=0.0, ge=-10.0, le=10.0),
    sort_by: str = Query(default="danger_first", description="danger_first（异动紧迫度优先）|cum_10d|t1_pct|consec_limit|boards"),
    filter_mode: str = Query(
        default="all", description="all|severe_tomorrow（严重异动预警）|ord_3d_imminent（三日常规异动）|near_redline|t1_limit_up"
    ),
    extra_symbols: str = Query(default="", description="Comma-separated pinned symbols"),
    limit: int = Query(default=30, ge=5, le=65),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"
    return build_safety_space_matrix(
        db,
        trade_date=trade_date,
        pool=pool,
        mode=mode,
        assumed_index_pct=assumed_index_pct,
        sort_by=sort_by,
        filter_mode=filter_mode,
        extra_symbols=extra_symbols,
        limit=limit,
        user_id=user.user_id if user else "",
    )


@router.post("/safety-space/simulate")
def simulate_safety_space(
    body: SafetySimulateRequest,
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return compute_single_stock_safety(
        db,
        body.symbol,
        trade_date=body.trade_date,
        mode=body.mode,
        assumed_index_pct=body.assumed_index_pct,
        custom_overrides=body.custom_overrides,
    )
