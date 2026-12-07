"""Personal Watchlist CRUD routes with group support and latest quote enrichment."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, get_optional_user
from app.domains.watchlist.service import (
    delete_watchlist_symbol,
    fetch_enriched_watchlist,
    upsert_watchlist_symbol,
)
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/watchlist", tags=["watchlist"])


class WatchlistAddRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    group_name: str = Field(default="默认自选", min_length=1, max_length=32)


class WatchlistItemResponse(BaseModel):
    symbol: str
    code: str
    name: str
    group_name: str
    industry: str = ""
    price: float | None = None
    chg: float | None = None
    volMult: float | None = None
    boards: int = 0
    aucPct: float | None = None
    aucStrength: int | None = None
    aucSignal: str | None = None
    aucAmtYi: float | None = None
    aucVolRatio: float | None = None


class WatchlistPayloadResponse(BaseModel):
    groups: list[str]
    items: list[WatchlistItemResponse]


@router.get("", response_model=WatchlistPayloadResponse)
def get_watchlist(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    if user is None:
        return {"groups": ["默认自选"], "items": []}
    return fetch_enriched_watchlist(db, user.user_id)


@router.post("", response_model=WatchlistPayloadResponse)
def add_to_watchlist(
    body: WatchlistAddRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return upsert_watchlist_symbol(db, user.user_id, body.symbol, body.group_name, role=user.role)


@router.delete("/{symbol}", response_model=WatchlistPayloadResponse)
def remove_from_watchlist(
    symbol: str,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return delete_watchlist_symbol(db, user.user_id, symbol)
