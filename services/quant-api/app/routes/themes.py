"""Seat 02 (题材) Sector Anomaly Radar, Intraday Seesaw & 20x6 Rotation Matrix routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.domains.sector.radar_service import (
    get_dual_engine_sector_board,
    get_sector_constituents,
)
from app.domains.theme.anomalies_service import get_theme_anomalies_payload
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/themes", tags=["themes"])


@router.get("/anomalies")
def get_theme_anomalies(
    trade_date: str | None = Query(default=None, description="ISO date YYYY-MM-DD"),
    kind: str = Query(default="ALL", pattern="^(ALL|IGNITE|BLEED|LAGGARD|ROTATION)$"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_theme_anomalies_payload(db, trade_date=trade_date, kind=kind)


@router.get("/resonance")
def get_theme_resonance_board(
    level: str = Query(default="SUPER", pattern="^(SUPER|INDUSTRY|CONCEPT)$"),
    sort_by: str = Query(default="resonance", pattern="^(resonance|rs_5d|red_ratio|vol_ratio|amount)$"),
    stage: str = Query(default="ALL", pattern="^(ALL|EMERGING|FERMENTING|CROWDED|NEUTRAL)$"),
    q: str = Query(default="", max_length=64),
    trade_date: str | None = Query(default=None, description="ISO date YYYY-MM-DD"),
    limit: int = Query(default=30, ge=5, le=80),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_dual_engine_sector_board(
        db,
        level=level,
        trade_date=trade_date,
        sort_by=sort_by,
        stage_filter=stage,
        q=q,
        limit=limit,
    )


@router.get("/resonance/{sector_code}/members")
def get_theme_resonance_members(
    sector_code: str,
    level: str = Query(default="SUPER", pattern="^(SUPER|INDUSTRY|CONCEPT)$"),
    trade_date: str | None = Query(default=None, description="ISO date YYYY-MM-DD"),
    limit: int = Query(default=40, ge=5, le=100),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_sector_constituents(
        db,
        sector_code,
        level=level,
        trade_date=trade_date,
        limit=limit,
    )
