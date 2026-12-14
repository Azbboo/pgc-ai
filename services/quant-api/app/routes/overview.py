"""Health and Multi-Day Real Market Pulse (20~120d) routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.config import Settings, get_settings
from app.domains.overview.service import get_health_status, get_rolling_market_pulse
from app.schemas import HealthResponse, RollingDayPulse
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(tags=["overview"])
health_router = APIRouter(tags=["overview"])


@health_router.get("/health", response_model=HealthResponse)
def health(
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    return get_health_status(db, settings)


@router.get("/overview/rolling20d", response_model=list[RollingDayPulse])
def get_rolling_20d(
    days: int = Query(default=20, ge=5, le=120),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[RollingDayPulse]:
    return get_rolling_market_pulse(db, settings, days=days)
