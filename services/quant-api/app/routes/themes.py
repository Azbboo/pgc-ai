"""Seat 02 (题材) Sector Anomaly Radar, Intraday Seesaw & 20x6 Rotation Matrix routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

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
