"""Compatibility facade re-exporting app.domains.market services."""

from __future__ import annotations

from app.domains.market.directory_service import (
    STARTER_ASHARE_DIRECTORY,
    ensure_starter_directory,
    fmt_hhmm,
    fmt_iso_date,
    get_latest_real_trade_date,
    get_recent_real_trade_dates,
    normalize_symbol,
    search_full_market,
    sync_full_ashare_directory,
)
from app.domains.market.kline_service import get_universal_kline
from app.domains.market.radar_service import (
    get_auction_scan,
    get_limit_radar,
    get_real_index_history,
)

__all__ = [
    "STARTER_ASHARE_DIRECTORY",
    "ensure_starter_directory",
    "fmt_hhmm",
    "fmt_iso_date",
    "get_auction_scan",
    "get_latest_real_trade_date",
    "get_limit_radar",
    "get_real_index_history",
    "get_recent_real_trade_dates",
    "get_universal_kline",
    "normalize_symbol",
    "search_full_market",
    "sync_full_ashare_directory",
]
