"""Personal Watchlist domain service & repository."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.domains.audit.logger import write_audit_log
from app.domains.market.auction_strength import compute_auction_strength
from app.domains.market.radar_service import get_market_auction_map
from app.domains.membership.entitlement import enforce_asset_cap, get_user_quota_lock
from app.services.market_data_service import ensure_starter_directory, normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change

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


def _ensure_default_watchlist(db: DuckDBClient, user_id: str) -> None:
    cnt = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM user_watchlists WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'",
            [user_id],
        )
        or 0
    )
    if cnt > 0:
        return
    now = datetime.now(UTC).replace(tzinfo=None)
    rows = [(user_id, "CN_A", "EQUITY", sym, grp, idx, now) for idx, (sym, grp) in enumerate(DEFAULT_WATCHLIST_ITEMS)]
    db.executemany(
        """
        INSERT OR IGNORE INTO user_watchlists (user_id, market, asset_class, symbol, group_name, sort_order, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def fetch_enriched_watchlist(db: DuckDBClient, user_id: str) -> dict[str, Any]:
    ensure_starter_directory(db)
    _ensure_default_watchlist(db, user_id)
    try:
        from app.domains.trading_agent.sync_service import lazy_sync_user_if_stale

        lazy_sync_user_if_stale(db, user_id)
    except Exception:
        pass

    snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if snap_td is not None:
        snap_str = str(snap_td)
        rows = db.fetchall_dicts(
            """
            WITH ranked AS (
                SELECT symbol, trade_date, vol,
                       ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS rn
                FROM screener_daily_snapshot
                WHERE UPPER(symbol) IN (
                    SELECT UPPER(symbol) FROM user_watchlists
                    WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'
                )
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
                   s.open, s.prev_close, s.close, s.pct_chg,
                   CASE WHEN av.avg_vol5 > 0 THEN ROUND(s.vol / av.avg_vol5, 2) ELSE NULL END AS vol_mult_5d,
                   s.amount_yi AS turnover_yi,
                   CASE WHEN lp.limit_type = 'u' AND lp.is_break = FALSE THEN COALESCE(lp.limit_times, 0) ELSE 0 END AS consec_boards
            FROM user_watchlists w
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(w.symbol)
            LEFT JOIN screener_daily_snapshot s ON UPPER(s.symbol) = UPPER(w.symbol) AND s.trade_date = ?
            LEFT JOIN avg_v av ON UPPER(av.symbol) = UPPER(w.symbol)
            LEFT JOIN limit_pool_history lp ON UPPER(lp.symbol) = UPPER(w.symbol) AND lp.trade_date = ? AND lp.limit_type = 'u'
            WHERE w.user_id = ? AND COALESCE(w.market, 'CN_A') = 'CN_A'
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
                   q.open, q.prev_close, q.close, q.pct_chg, q.vol_mult_5d, q.turnover_yi, q.consec_boards
            FROM user_watchlists w
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(w.symbol)
            LEFT JOIN daily_quotes q ON UPPER(q.symbol) = UPPER(w.symbol) AND q.trade_date = ?
            WHERE w.user_id = ? AND COALESCE(w.market, 'CN_A') = 'CN_A'
            ORDER BY w.sort_order ASC, w.created_at DESC
            """,
            [latest_td, user_id],
        )

    watch_syms = [str(r["symbol"]).upper() for r in rows]
    auc_map = get_market_auction_map(db, symbols=watch_syms) if watch_syms else {}

    items = []
    groups = ["全部"]
    for r in rows:
        grp = str(r.get("group_name") or "默认自选")
        if grp not in groups:
            groups.append(grp)
        sym_upper = str(r["symbol"]).upper()
        auc = auc_map.get(sym_upper)
        if auc is None and r.get("open") is not None and r.get("prev_close") is not None:
            open_px = safe_float(r.get("open"), 0.0)
            pre_px = safe_float(r.get("prev_close"), 0.0)
            if open_px > 0 and pre_px > 0:
                gap = round(safe_pct_change(open_px, pre_px, 0.0), 2)
                est_amt = round(max(0.0, safe_float(r.get("turnover_yi"), 0.0)) * 0.06, 2)
                est_vr = round(max(0.1, safe_float(r.get("vol_mult_5d"), 1.0)), 2)
                res = compute_auction_strength(auc_pct=gap, auc_amt_yi=est_amt, auc_vol_ratio=est_vr)
                auc = {
                    "aucPct": gap,
                    "aucStrength": res.score,
                    "signal": res.signal,
                    "aucAmtYi": est_amt,
                    "aucVolRatio": est_vr,
                }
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
                "aucPct": auc["aucPct"] if auc else None,
                "aucStrength": int(auc["aucStrength"]) if auc else None,
                "aucSignal": str(auc["signal"]) if auc else None,
                "aucAmtYi": auc["aucAmtYi"] if auc else None,
                "aucVolRatio": auc["aucVolRatio"] if auc else None,
            }
        )
    return {"groups": groups, "items": items}


def upsert_watchlist_symbol(
    db: DuckDBClient,
    user_id: str,
    symbol: str,
    group_name: str,
    *,
    role: str | None = None,
) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    if not sym:
        raise HTTPException(status_code=400, detail="股票代码格式无效")
    with get_user_quota_lock(user_id):
        existing = db.fetchone_dict(
            "SELECT symbol FROM user_watchlists WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' AND UPPER(symbol) = ?",
            [user_id, sym.upper()],
        )
        if existing is None:
            current_cnt = int(
                db.fetch_scalar(
                    "SELECT COUNT(*) FROM user_watchlists "
                    "WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' "
                    "AND COALESCE(origin_type, 'MANUAL') <> 'AGENT_AUTO'",
                    [user_id],
                )
                or 0
            )
            enforce_asset_cap(
                db,
                user_id,
                current_count=current_cnt,
                quota_key="max_watchlist",
                role=role,
                item_label="自选股",
            )
        now = datetime.now(UTC).replace(tzinfo=None)
        grp = group_name.strip() or "默认自选"
        db.execute(
            """
            INSERT OR REPLACE INTO user_watchlists (user_id, market, asset_class, symbol, group_name, sort_order, created_at)
            VALUES (?, 'CN_A', 'EQUITY', ?, ?, 0, ?)
            """,
            [user_id, sym, grp, now],
        )
        write_audit_log(
            db,
            category="user_action",
            action="watchlist_add",
            actor_user_id=user_id,
            resource_type="watchlist",
            resource_id=sym,
            detail={"group_name": grp},
        )
    return fetch_enriched_watchlist(db, user_id)


def delete_watchlist_symbol(db: DuckDBClient, user_id: str, symbol: str) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    db.execute(
        "DELETE FROM user_watchlists WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' AND UPPER(symbol) = ?",
        [user_id, sym],
    )
    write_audit_log(
        db,
        category="user_action",
        action="watchlist_remove",
        actor_user_id=user_id,
        resource_type="watchlist",
        resource_id=sym,
    )
    return fetch_enriched_watchlist(db, user_id)
