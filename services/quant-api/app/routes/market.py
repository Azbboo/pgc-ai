"""Full-Market 5,000+ A-Share Search, Universal Multi-Period & Multi-Range K-Line, Index History, Auction & Limit-Up Radar routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.auth.security import AuthUser, get_current_user
from app.services.creative_analytics_service import (
    get_drill_pack,
    get_stock_kline_markers,
)
from app.services.market_data_service import (
    get_auction_scan,
    get_limit_radar,
    get_real_index_history,
    get_universal_kline,
    search_full_market,
    sync_full_ashare_directory,
)
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/market", tags=["market"])


@router.get("/search")
def market_search(
    q: str = Query(default="", max_length=64),
    limit: int = Query(default=20, ge=1, le=50),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    """Search across all 5,660+ listed A-shares by code, Chinese name, or pinyin initials (cnspell)."""
    return search_full_market(db, q=q, limit=limit)


@router.post("/sync-directory")
def market_sync_directory(
    _user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return sync_full_ashare_directory(db)


@router.get("/kline/{symbol}")
def market_kline(
    symbol: str,
    period: str = Query(default="day", pattern="^(intraday|day|week|month)$"),
    range: str = Query(default="1y", pattern="^(6m|1y|3y|all)$"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Return multi-year intraday / daily / weekly / monthly K-line + MA5/10/20/60 + MACD + Chip Distribution for ANY stock."""
    return get_universal_kline(db, symbol=symbol, period=period, range_key=range)


@router.get("/index-history")
def market_index_history(
    days: int = Query(default=60, ge=10, le=250),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    """Return 20 / 60 / 120+ trading days of real A-share major index history (上证 / 创业板 / 科创50)."""
    return get_real_index_history(db, days=days)


@router.get("/auction-scan")
def market_auction_scan(db: DuckDBClient = Depends(get_db)) -> list[dict[str, Any]]:
    return get_auction_scan(db)


@router.get("/limit-radar")
def market_limit_radar(db: DuckDBClient = Depends(get_db)) -> list[dict[str, Any]]:
    return get_limit_radar(db)


@router.get("/kline-markers/{symbol}")
def market_kline_markers(
    symbol: str,
    range: str = Query(default="1y", pattern="^(6m|1y|3y|all)$"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Return real K-line DNA markers (涨停/炸板/真席买/游资出) aligned to candle dates."""
    return get_stock_kline_markers(db, symbol=symbol, range_key=range)


@router.get("/drill-pack")
def market_drill_pack(
    symbol: str | None = Query(default=None),
    mode: str = Query(default="random", pattern="^(random|target)$"),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Return real historical K-line window for A-share T+1 blind trading drill."""
    return get_drill_pack(db, symbol=symbol, mode=mode)
