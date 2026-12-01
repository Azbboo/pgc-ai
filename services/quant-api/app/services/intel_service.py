"""Compatibility facade re-exporting app.domains.intel services."""

from __future__ import annotations

from app.domains.intel.baseline_seed import _latest_db_trade_date, ensure_intel_baseline_if_empty
from app.domains.intel.boards_service import (
    _load_quote_lookup,
    get_catalyst_news_feed,
    get_daily_lhb_board,
    get_hot_rank_board,
    get_theme_catalysts,
)
from app.domains.intel.dossier_service import get_stock_intel_dossier
from app.domains.intel.sync_service import (
    IntelBackgroundScheduler,
    sync_intraday_intel,
    sync_postmarket_intel,
)

__all__ = [
    "IntelBackgroundScheduler",
    "_latest_db_trade_date",
    "_load_quote_lookup",
    "ensure_intel_baseline_if_empty",
    "get_catalyst_news_feed",
    "get_daily_lhb_board",
    "get_hot_rank_board",
    "get_stock_intel_dossier",
    "get_theme_catalysts",
    "sync_intraday_intel",
    "sync_postmarket_intel",
]
