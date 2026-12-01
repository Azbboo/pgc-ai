"""v4.0 Real 3-Pane Theme Wind-Mouth & Intraday Anomaly Radar Routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.services.theme_radar_service import get_theme_detail, get_theme_radar_board
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/theme-radar", tags=["theme-radar"])


@router.get("/board")
def theme_radar_board(
    sort_by: str = Query(default="strength", pattern="^(strength|pct_chg|chg_speed|main_net)$"),
    q: str = Query(default="", max_length=48),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_theme_radar_board(db, sort_by=sort_by, q=q)


@router.get("/{theme_symbol}/detail")
def theme_radar_detail(
    theme_symbol: str,
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_theme_detail(db, theme_symbol=theme_symbol)
