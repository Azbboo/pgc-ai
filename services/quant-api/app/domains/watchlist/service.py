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
    # Do NOT resurrect starter stocks if the user has already customized/emptied their watchlist
    prior_history = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM audit_logs WHERE actor_user_id = ? AND resource_type = 'watchlist'",
            [user_id],
        )
        or 0
    )
    if prior_history > 0:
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

    watch_rows = db.fetchall_dicts(
        """
        SELECT symbol, group_name, sort_order, created_at,
               COALESCE(origin_type, 'MANUAL') AS origin_type,
               agent_pick_id, added_trade_date
        FROM user_watchlists
        WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'
        ORDER BY sort_order ASC, created_at DESC
        """,
        [user_id],
    )
    if not watch_rows:
        return {"groups": ["全部"], "items": []}

    sym_list = list(dict.fromkeys(str(r["symbol"]).upper() for r in watch_rows if r.get("symbol")))
    ph = ",".join(["?"] * len(sym_list))

    dir_rows = db.fetchall_dicts(
        f"SELECT UPPER(symbol) AS sym, name, industry FROM stock_directory WHERE UPPER(symbol) IN ({ph})",
        sym_list,
    )
    dir_map = {str(r["sym"]): r for r in dir_rows}

    snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    snap_map: dict[str, dict[str, Any]] = {}
    avg_vol_map: dict[str, float] = {}
    limit_map: dict[str, dict[str, Any]] = {}
    if snap_td is not None:
        snap_str = str(snap_td)
        snap_rows = db.fetchall_dicts(
            f"""
            SELECT UPPER(symbol) AS sym, name, open, prev_close, close, pct_chg, vol, amount_yi
            FROM screener_daily_snapshot
            WHERE trade_date = ? AND UPPER(symbol) IN ({ph})
            """,
            [snap_str, *sym_list],
        )
        snap_map = {str(r["sym"]): r for r in snap_rows}
        avg_rows = db.fetchall_dicts(
            f"""
            WITH ranked AS (
                SELECT UPPER(symbol) AS sym, vol,
                       ROW_NUMBER() OVER (PARTITION BY UPPER(symbol) ORDER BY trade_date DESC) AS rn
                FROM screener_daily_snapshot
                WHERE UPPER(symbol) IN ({ph})
            )
            SELECT sym, AVG(vol) AS avg_vol5
            FROM ranked
            WHERE rn BETWEEN 2 AND 6
            GROUP BY sym
            HAVING AVG(vol) > 0
            """,
            sym_list,
        )
        avg_vol_map = {str(r["sym"]): safe_float(r.get("avg_vol5"), 0.0) for r in avg_rows}
        lp_rows = db.fetchall_dicts(
            f"""
            SELECT UPPER(symbol) AS sym, limit_type, is_break, limit_times
            FROM limit_pool_history
            WHERE trade_date = ? AND limit_type = 'u' AND UPPER(symbol) IN ({ph})
            """,
            [snap_str, *sym_list],
        )
        limit_map = {str(r["sym"]): r for r in lp_rows}
    else:
        latest_td = str(db.fetch_scalar("SELECT MAX(trade_date) FROM daily_quotes") or "2026-11-27")
        dq_rows = db.fetchall_dicts(
            f"""
            SELECT UPPER(symbol) AS sym, name, open, prev_close, close, pct_chg,
                   vol_mult_5d, turnover_yi AS amount_yi, consec_boards
            FROM daily_quotes
            WHERE trade_date = ? AND UPPER(symbol) IN ({ph})
            """,
            [latest_td, *sym_list],
        )
        snap_map = {str(r["sym"]): r for r in dq_rows}

    rows: list[dict[str, Any]] = []
    for w in watch_rows:
        sym_upper = str(w["symbol"]).upper()
        d = dir_map.get(sym_upper) or {}
        s = snap_map.get(sym_upper) or {}
        lp = limit_map.get(sym_upper) or {}
        avg_v5 = avg_vol_map.get(sym_upper, 0.0)
        vol_mult = s.get("vol_mult_5d")
        if vol_mult is None and avg_v5 > 0 and s.get("vol") is not None:
            vol_mult = round(safe_float(s.get("vol"), 0.0) / avg_v5, 2)
        consec = s.get("consec_boards")
        if consec is None:
            consec = int(lp.get("limit_times") or 0) if (lp.get("limit_type") == "u" and not lp.get("is_break")) else 0
        rows.append(
            {
                "symbol": str(w["symbol"]),
                "group_name": w.get("group_name"),
                "sort_order": w.get("sort_order"),
                "name": d.get("name") or s.get("name") or str(w["symbol"]),
                "industry": d.get("industry") or "",
                "open": s.get("open"),
                "prev_close": s.get("prev_close"),
                "close": s.get("close"),
                "pct_chg": s.get("pct_chg"),
                "vol_mult_5d": vol_mult,
                "turnover_yi": s.get("amount_yi"),
                "consec_boards": consec,
            }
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
