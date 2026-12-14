"""Owner-only layouts and portable personal data."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.auth.owner import private_owner
from app.domains.account import portable_data
from app.domains.account import workspace_profiles as profiles
from app.domains.monitor.preferences import Market
from app.domains.sector.audit import Level
from app.domains.sector.cases import CaseEntry, annotate, cases
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/user/workspace", tags=["workspace"])


@router.get("/layouts")
def read_layouts(
    market: Market,
    profile_id: str | None = Query(default=None, pattern=r"^[0-9a-f]{32}$"),
    owner: str = Depends(private_owner),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return profiles.profiles(db, owner, market, profile_id)


@router.post("/layouts")
def save_layout(
    body: profiles.ProfileChange,
    owner: str = Depends(private_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return profiles.update_profile(db, owner, body)


@router.get("/inventory")
def personal_inventory(owner: str = Depends(private_owner), db: DuckDBClient = Depends(get_db)) -> list[dict]:
    return portable_data.inventory(db, owner)


@router.post("/export")
def personal_export(
    body: portable_data.ExportSelection, owner: str = Depends(private_owner), db: DuckDBClient = Depends(get_db)
) -> dict[str, Any]:
    return portable_data.export_owned(db, owner, body)


@router.get("/sector-cases")
def sector_reviews(
    level: Level | None = None, sector_code: str | None = Query(default=None, max_length=96),
    trade_date: date | None = None, offset: int = Query(default=0, ge=0, le=100000),
    owner: str = Depends(private_owner), db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return cases(db, owner, level, sector_code, trade_date, offset)


@router.post("/sector-cases")
def record_sector_review(
    body: CaseEntry, owner: str = Depends(private_owner), db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return annotate(db, owner, body)
