"""Personal Watchlist CRUD routes with group support and 100% real latest quote enrichment."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, get_optional_user
from app.services.market_data_service import ensure_starter_directory, normalize_symbol
from app.storage.duckdb_client import DuckDBClient, get_db
from app.utils.math_safe import safe_float

router = APIRouter(prefix="/watchlist", tags=["watchlist"])

DEFAULT_WATCHLIST_ITEMS: list[tuple[str, str]] = [
    ("600410.SH", "主线核心"),
    ("300502.SZ", "主线核心"),
    ("688256.SH", "主线核心"),
    ("688981.SH", "主线核心"),
    ("603960.SH", "高标连板"),
    ("300033.SZ", "趋势中军"),
    ("002050.SZ", "趋势中军"),
    ("002242.SZ", "关注观察"),
    ("600519.SH", "权重观察"),
    ("300750.SZ", "权重观察"),
]


class WatchlistAddRequest(BaseModel):
    symbol: str = Field(..., min_length=4, max_length=16)
    group_name: str = Field(default="默认自选", min_length=1, max_length=32)


def _ensure_default_watchlist(db: DuckDBClient, user_id: str) -> None:
    cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM user_watchlists WHERE user_id = ?", [user_id]) or 0)
    if cnt > 0:
        return
    now = datetime.now(UTC).replace(tzinfo=None)
    rows = [(user_id, sym, grp, idx, now) for idx, (sym, grp) in enumerate(DEFAULT_WATCHLIST_ITEMS)]
    db.executemany(
        """
        INSERT OR IGNORE INTO user_watchlists (user_id, symbol, group_name, sort_order, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        rows,
    )


def _fetch_enriched_watchlist(db: DuckDBClient, user_id: str) -> dict[str, Any]:
    ensure_starter_directory(db)
    _ensure_default_watchlist(db, user_id)

    snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if snap_td is not None:
        snap_str = str(snap_td)
        rows = db.fetchall_dicts(
            """
            WITH ranked AS (
                SELECT symbol, trade_date, vol,
                       ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS rn
                FROM screener_daily_snapshot
                WHERE UPPER(symbol) IN (SELECT UPPER(symbol) FROM user_watchlists WHERE user_id = ?)
            ),
            avg_v AS (
                SELECT symbol, AVG(vol) AS avg_vol5
                FROM ranked
                WHERE rn BETWEEN 2 AND 6
                GROUP BY symbol
                HAVING AVG(vol) > 0
            )
            SELECT w.symbol, w.group_name, w.sort_order,
                   COALESCE(d.name, s.name, w.symbol) AS name,
                   COALESCE(d.industry, '') AS industry,
                   s.close, s.pct_chg,
                   CASE WHEN av.avg_vol5 > 0 THEN ROUND(s.vol / av.avg_vol5, 2) ELSE NULL END AS vol_mult_5d,
                   s.amount_yi AS turnover_yi,
                   CASE WHEN lp.limit_type = 'u' AND lp.is_break = FALSE THEN COALESCE(lp.limit_times, 0) ELSE 0 END AS consec_boards
            FROM user_watchlists w
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(w.symbol)
            LEFT JOIN screener_daily_snapshot s ON UPPER(s.symbol) = UPPER(w.symbol) AND s.trade_date = ?
            LEFT JOIN avg_v av ON UPPER(av.symbol) = UPPER(w.symbol)
            LEFT JOIN limit_pool_history lp ON UPPER(lp.symbol) = UPPER(w.symbol) AND lp.trade_date = ? AND lp.limit_type = 'u'
            WHERE w.user_id = ?
            ORDER BY w.sort_order ASC, w.created_at DESC
            """,
            [user_id, snap_str, snap_str, user_id],
        )
    else:
        latest_td = str(db.fetch_scalar("SELECT MAX(trade_date) FROM daily_quotes") or "2026-11-27")
        rows = db.fetchall_dicts(
            """
            SELECT w.symbol, w.group_name, w.sort_order,
                   COALESCE(d.name, q.name, w.symbol) AS name,
                   COALESCE(d.industry, '') AS industry,
                   q.close, q.pct_chg, q.vol_mult_5d, q.turnover_yi, q.consec_boards
            FROM user_watchlists w
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(w.symbol)
            LEFT JOIN daily_quotes q ON UPPER(q.symbol) = UPPER(w.symbol) AND q.trade_date = ?
            WHERE w.user_id = ?
            ORDER BY w.sort_order ASC, w.created_at DESC
            """,
            [latest_td, user_id],
        )

    items = []
    groups = ["全部"]
    for r in rows:
        grp = str(r.get("group_name") or "默认自选")
        if grp not in groups:
            groups.append(grp)
        items.append(
            {
                "symbol": str(r["symbol"]),
                "code": str(r["symbol"]).split(".")[0],
                "name": str(r["name"]),
                "group_name": grp,
                "industry": str(r.get("industry") or ""),
                "price": round(safe_float(r.get("close"), 0.0), 2) if r.get("close") is not None else None,
                "chg": round(safe_float(r.get("pct_chg"), 0.0), 2) if r.get("pct_chg") is not None else None,
                "volMult": round(safe_float(r.get("vol_mult_5d"), 1.0), 2) if r.get("vol_mult_5d") is not None else None,
                "boards": int(r.get("consec_boards") or 0),
            }
        )
    return {"groups": groups, "items": items}


@router.get("")
def get_watchlist(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    if user is None:
        return {"groups": ["默认自选"], "items": []}
    return _fetch_enriched_watchlist(db, user.user_id)


@router.post("")
def add_to_watchlist(
    body: WatchlistAddRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    sym = normalize_symbol(body.symbol)
    if not sym:
        raise HTTPException(status_code=400, detail="股票代码格式无效")
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT OR REPLACE INTO user_watchlists (user_id, symbol, group_name, sort_order, created_at)
        VALUES (?, ?, ?, 0, ?)
        """,
        [user.user_id, sym, body.group_name.strip() or "默认自选", now],
    )
    return _fetch_enriched_watchlist(db, user.user_id)


@router.delete("/{symbol}")
def remove_from_watchlist(
    symbol: str,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    db.execute(
        "DELETE FROM user_watchlists WHERE user_id = ? AND UPPER(symbol) = ?",
        [user.user_id, sym],
    )
    return _fetch_enriched_watchlist(db, user.user_id)
