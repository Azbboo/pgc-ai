"""Personal Watchlist domain service & repository."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.domains.audit.logger import write_audit_log
from app.domains.market.completed import close_fields
from app.domains.market.marks import closing_marks
from app.domains.market.radar_service import get_market_auction_map
from app.domains.membership.entitlement import enforce_asset_cap, get_user_quota_lock
from app.services.market_data_service import ensure_starter_directory, normalize_symbol
from app.storage.duckdb_client import DuckDBClient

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
    rows = [
        (user_id, "CN_A", "EQUITY", sym, grp, idx, now)
        for idx, (sym, grp) in enumerate(DEFAULT_WATCHLIST_ITEMS)
    ]
    db.executemany(
        """
        INSERT OR IGNORE INTO user_watchlists (user_id, market, asset_class, symbol, group_name, sort_order, created_at, origin_type)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'STARTER')
        """,
        rows,
    )


def fetch_enriched_watchlist(db: DuckDBClient, user_id: str) -> dict[str, Any]:
    if not user_id or user_id == "user-demo-trader":
        return {"groups": ["默认自选"], "items": []}
    ensure_starter_directory(db)
    _ensure_default_watchlist(db, user_id)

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

    marks = closing_marks(db, sym_list)
    auctions = get_market_auction_map(db, symbols=sym_list)
    items = []
    groups = ["全部"]
    for row in watch_rows:
        sym = str(row["symbol"]).upper()
        directory = dir_map.get(sym) or {}
        mark = marks.get(sym, {"boards": 0, **close_fields({}, None)})
        auc = auctions.get(sym) or {}
        grp = str(row.get("group_name") or "默认自选")
        if grp not in groups:
            groups.append(grp)
        items.append(
            {
                **mark,
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": directory.get("name") or mark.get("name") or sym,
                "group_name": grp,
                "starter": row.get("origin_type") == "STARTER",
                "industry": str(directory.get("industry") or ""),
                "auc_day": auc.get("tradeDate"),
                "aucPct": auc.get("aucPct"),
                "aucStrength": auc.get("aucStrength"),
                "aucSignal": auc.get("signal"),
                "aucAmtYi": auc.get("aucAmtYi"),
                "aucVolRatio": auc.get("aucVolRatio"),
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
    refresh: bool = True,
) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    if not sym:
        raise HTTPException(status_code=400, detail="股票代码格式无效")
    with get_user_quota_lock(user_id):
        existing = db.fetchone_dict(
            "SELECT symbol,origin_type FROM user_watchlists WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' AND UPPER(symbol) = ?",
            [user_id, sym.upper()],
        )
        if existing is None or existing.get("origin_type") == "AGENT_AUTO":
            current_cnt = int(
                db.fetch_scalar(
                    "SELECT COUNT(*) FROM user_watchlists "
                    "WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' "
                    "AND COALESCE(origin_type, 'MANUAL') NOT IN ('AGENT_AUTO','STARTER')",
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
            INSERT OR REPLACE INTO user_watchlists (user_id, market, asset_class, symbol, group_name, sort_order, created_at, origin_type)
            VALUES (?, 'CN_A', 'EQUITY', ?, ?, 0, ?, ?)
            """,
            [
                user_id,
                sym,
                grp,
                now,
                "STARTER" if existing and existing.get("origin_type") == "STARTER" else "MANUAL",
            ],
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
    return fetch_enriched_watchlist(db, user_id) if refresh else {}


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
