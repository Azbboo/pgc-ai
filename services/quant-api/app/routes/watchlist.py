"""Personal Watchlist CRUD routes with group support and latest quote enrichment."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.auth.owner import Owner
from app.auth.security import AuthUser, get_optional_user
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
    quote_day: str | None = None
    auc_day: str | None = None
    price: float | None = None
    chg: float | None = None
    volMult: float | None = None
    starter: bool = False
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
    response: Response,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"
    if user is None:
        return {"groups": ["默认自选"], "items": []}
    return fetch_enriched_watchlist(db, user.user_id)


@router.post("", response_model=WatchlistPayloadResponse)
def add_to_watchlist(
    body: WatchlistAddRequest,
    owner: Owner,
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return upsert_watchlist_symbol(db, owner, body.symbol, body.group_name)


@router.delete("/{symbol}", response_model=WatchlistPayloadResponse)
def remove_from_watchlist(
    symbol: str,
    owner: Owner,
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return delete_watchlist_symbol(db, owner, symbol)
