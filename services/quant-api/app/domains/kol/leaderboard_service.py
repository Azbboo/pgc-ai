"""KOL Leaderboard detail & batch screener badge service (Phase 2)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.config import Settings
from app.domains.intel.baseline_seed import _latest_db_trade_date
from app.domains.kol.accounts import is_automated_kol_account
from app.domains.kol.repository import (
    get_author,
    get_batch_stock_kol_counts,
    get_scorecards_map,
    list_author_reviews,
    list_recent_reviews,
)
from app.domains.kol.seed_authors import ensure_seed_kol_authors
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

CN_TZ = ZoneInfo("Asia/Shanghai")


def _normalize_scorecard(card: dict[str, Any] | None) -> dict[str, Any] | None:
    if not card:
        return None
    return {
        **card,
        "t1_win_rate": safe_float(card.get("t1_win_rate"), 0.0),
        "t1_avg_pct": safe_float(card.get("t1_avg_pct"), 0.0),
        "t3_avg_pct": safe_float(card.get("t3_avg_pct"), 0.0),
        "noodle_rate": safe_float(card.get("noodle_rate"), 0.0),
    }


def get_kol_author_detail(
    db: DuckDBClient,
    author_id: str,
    *,
    limit: int = 30,
) -> dict[str, Any] | None:
    """Return full profile, rolling 30d scorecard, and recent stock calls for one KOL."""
    ensure_seed_kol_authors(db)
    author = get_author(db, author_id)
    if not author or is_automated_kol_account(author["display_name"], author_id=author_id):
        return None
    scorecard = _normalize_scorecard(get_scorecards_map(db).get(author_id))
    reviews = list_author_reviews(db, author_id, limit=limit)
    return {
        "author": author,
        "scorecard": scorecard,
        "recent_reviews": reviews,
    }


def get_batch_kol_badges(
    db: DuckDBClient,
    symbols: list[str],
    *,
    days: int = 7,
    settings: Settings | None = None,
) -> dict[str, dict[str, Any]]:
    """Return lightweight per-stock KOL review count & stance badges for screener rows."""
    norm_syms = [normalize_symbol(s) for s in symbols if str(s or "").strip()]
    anchor_td = _latest_db_trade_date(db, settings) or datetime.now(CN_TZ).date().isoformat()
    return get_batch_stock_kol_counts(db, norm_syms, days=days, anchor_date=anchor_td)


def get_recent_kol_reviews(
    db: DuckDBClient,
    *,
    limit: int = 60,
    include_ai: bool = False,
) -> dict[str, Any]:
    """Return most recent persisted KOL/essence reviews with author scorecards & system-hot flag."""
    ensure_seed_kol_authors(db)
    rows = list_recent_reviews(db, limit=limit, include_ai=include_ai)
    cards = get_scorecards_map(db)
    for r in rows:
        aid = str(r.get("author_id") or "").strip()
        r["scorecard"] = _normalize_scorecard(cards.get(aid)) if aid else None
        r["is_system_hot"] = is_automated_kol_account(str(r.get("author_name") or ""))
    return {"reviews": rows, "total": len(rows)}
