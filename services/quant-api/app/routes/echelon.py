"""Board Ladder, 5-Day Promotion Evolution, Capital Flow Sankey & Sector Turnover Heatmap routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.domains.echelon.service import get_board_ladder_payload
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/echelon", tags=["echelon"])


@router.get("/board-ladder")
def get_board_ladder(
    trade_date: str = Query(..., description="ISO date YYYY-MM-DD"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_board_ladder_payload(db, trade_date)
