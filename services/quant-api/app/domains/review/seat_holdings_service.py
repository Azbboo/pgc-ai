"""Rank and filter holdings from one simulation shared across stock and trader views."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from app.config import Settings, get_settings
from app.domains.review.seat_registry import (
    ensure_seed_seat_aliases,
    list_seat_aliases,
    normalize_seat_pattern,
)
from app.domains.review.seat_simulation import _STATUS_LABELS, simulate_positions
from app.infra.snapshot_cache import snapshot_cache
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient

Positions = tuple[list[dict[str, Any]], dict[str, Any]]


def _simulate_all_positions(
    db: DuckDBClient,
    *,
    days: int = 20,
    scope: str = "hotmoney",
    mode: str = "calibrated",
    settings: Settings | None = None,
    symbol: str | None = None,
) -> Positions:
    cfg = settings or get_settings()
    rows = list_seat_aliases(db)
    if (not db.read_only or hasattr(db, "oltp")) and ensure_seed_seat_aliases(db, existing_rows=rows):
        rows = list_seat_aliases(db)
    aliases = [row for row in rows if row["is_active"]]

    def project(value: Positions) -> Positions:
        # The stock panel needs a handful of rows, never a mutable reference
        # to the market simulation or a copy of every other trader's ledger.
        positions, meta = value
        if symbol is not None:
            positions = [p for p in positions if p["symbol"] == symbol]
        return deepcopy((positions, meta))

    # Also detect edits made by another API replica.
    signature = tuple(tuple(row.items()) for row in aliases)
    return snapshot_cache(
        db, "seat_positions", (days, scope, mode, signature, cfg.has_meoz_api_key()),
        lambda: simulate_positions(db, days=days, scope=scope, mode=mode, settings=cfg, alias_rows=aliases),
        swr=True, max_entries=6, copy_result=project,
    )


def _weighted_unrealized_pct(rows: list[dict[str, Any]]) -> float:
    total_w = sum(max(0.0, float(r["est_holding_yi"])) for r in rows)
    if total_w <= 1e-6:
        return 0.0
    return round(
        sum(float(r["est_holding_yi"]) * float(r["unrealized_pct"]) for r in rows) / total_w,
        2,
    )


def get_stock_hotmoney_holdings_ranking(
    db: DuckDBClient,
    *,
    days: int = 20,
    scope: str = "hotmoney",
    mode: str = "calibrated",
    include_suspected_exit: bool = False,
    search: str = "",
    limit: int = 60,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Rank stocks by total estimated active hot-money holding amount."""
    all_positions, meta = _simulate_all_positions(
        db, days=days, scope=scope, mode=mode, settings=settings
    )
    by_sym: dict[str, list[dict[str, Any]]] = {}
    for pos in all_positions:
        by_sym.setdefault(pos["symbol"], []).append(pos)

    q = search.strip().lower()
    items: list[dict[str, Any]] = []
    for sym, pos_list in by_sym.items():
        pos_list.sort(key=lambda x: x["est_holding_yi"], reverse=True)
        visible_pos = (
            pos_list
            if include_suspected_exit
            else [p for p in pos_list if p["status"] != "SUSPECTED_EXIT"]
        )
        if not visible_pos:
            continue

        sample = pos_list[0]
        if q and not (
            q in sym.lower()
            or q in sample["stock_name"].lower()
            or q in sample["industry"].lower()
            or any(q in p["holder_name"].lower() for p in visible_pos)
        ):
            continue

        active_cnt = sum(1 for p in pos_list if p["status"] == "ACTIVE")
        watch_cnt = sum(1 for p in pos_list if p["status"] == "WATCH")
        exit_cnt = sum(1 for p in pos_list if p["status"] == "SUSPECTED_EXIT")
        overall_status = (
            "ACTIVE"
            if active_cnt > 0
            else ("WATCH" if watch_cnt > 0 else "SUSPECTED_EXIT")
        )
        total_holding_yi = round(sum(p["est_holding_yi"] for p in visible_pos), 4)
        active_holding_yi = round(
            sum(p["est_holding_yi"] for p in pos_list if p["status"] != "SUSPECTED_EXIT"), 4
        )
        items.append(
            {
                "symbol": sym,
                "stock_name": sample["stock_name"],
                "industry": sample["industry"],
                "latest_close": sample["latest_close"],
                "latest_pct_chg": sample["latest_pct_chg"],
                "est_holding_yi": total_holding_yi,
                "est_holding_wan": round(total_holding_yi * 10000.0, 1),
                "active_holding_yi": active_holding_yi,
                "total_buy_yi": round(sum(p["total_buy_yi"] for p in visible_pos), 4),
                "total_sell_yi": round(sum(p["total_sell_yi"] for p in visible_pos), 4),
                "holder_count": len(visible_pos),
                "active_holder_count": active_cnt,
                "watch_holder_count": watch_cnt,
                "suspected_exit_count": exit_cnt,
                "weighted_unrealized_pct": _weighted_unrealized_pct(visible_pos),
                "latest_buy_date": max(p["last_buy_date"] for p in visible_pos),
                "overall_status": overall_status,
                "overall_status_label": _STATUS_LABELS[overall_status],
                "holders": visible_pos,
            }
        )

    items.sort(
        key=lambda x: (x["active_holding_yi"], x["est_holding_yi"], x["holder_count"]),
        reverse=True,
    )
    return {
        **meta,
        "include_suspected_exit": include_suspected_exit,
        "items": items[: max(1, min(120, limit))],
        "total": len(items),
    }


def get_trader_hotmoney_holdings_ranking(
    db: DuckDBClient,
    *,
    days: int = 20,
    scope: str = "hotmoney",
    mode: str = "calibrated",
    include_suspected_exit: bool = False,
    search: str = "",
    limit: int = 60,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Rank hot-money traders/seats by total estimated active equity portfolio size."""
    all_positions, meta = _simulate_all_positions(
        db, days=days, scope=scope, mode=mode, settings=settings
    )
    by_holder: dict[str, list[dict[str, Any]]] = {}
    for pos in all_positions:
        by_holder.setdefault(pos["holder_key"], []).append(pos)

    q = search.strip().lower()
    items: list[dict[str, Any]] = []
    for hkey, pos_list in by_holder.items():
        pos_list.sort(key=lambda x: x["est_holding_yi"], reverse=True)
        visible_pos = (
            pos_list
            if include_suspected_exit
            else [p for p in pos_list if p["status"] != "SUSPECTED_EXIT"]
        )
        if not visible_pos:
            continue

        sample = pos_list[0]
        if q and not (
            q in sample["holder_name"].lower()
            or q in hkey.lower()
            or any(
                q in p["stock_name"].lower() or q in p["symbol"].lower()
                for p in visible_pos
            )
        ):
            continue

        active_cnt = sum(1 for p in pos_list if p["status"] == "ACTIVE")
        exit_cnt = sum(1 for p in pos_list if p["status"] == "SUSPECTED_EXIT")
        total_holding_yi = round(sum(p["est_holding_yi"] for p in visible_pos), 4)
        active_holding_yi = round(
            sum(p["est_holding_yi"] for p in pos_list if p["status"] != "SUSPECTED_EXIT"), 4
        )
        items.append(
            {
                "holder_key": hkey,
                "holder_name": sample["holder_name"],
                "role_type": sample["role_type"],
                "tier": sample["tier"],
                "est_holding_yi": total_holding_yi,
                "est_holding_wan": round(total_holding_yi * 10000.0, 1),
                "active_holding_yi": active_holding_yi,
                "stock_count": len(visible_pos),
                "active_stock_count": active_cnt,
                "suspected_exit_count": exit_cnt,
                "weighted_unrealized_pct": _weighted_unrealized_pct(visible_pos),
                "latest_buy_date": max(p["last_buy_date"] for p in visible_pos),
                "positions": visible_pos,
            }
        )

    items.sort(
        key=lambda x: (x["active_holding_yi"], x["est_holding_yi"], x["stock_count"]),
        reverse=True,
    )
    return {
        **meta,
        "include_suspected_exit": include_suspected_exit,
        "items": items[: max(1, min(120, limit))],
        "total": len(items),
    }


def get_single_stock_hotmoney_holdings(
    db: DuckDBClient,
    *,
    symbol: str,
    days: int = 20,
    scope: str = "hotmoney",
    mode: str = "calibrated",
    include_suspected_exit: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return estimated hot-money/seat holdings breakdown for a single stock."""
    clean_sym = normalize_symbol(symbol).upper()
    pos_list, meta = _simulate_all_positions(
        db, days=days, scope=scope, mode=mode, settings=settings, symbol=clean_sym,
    )
    pos_list.sort(key=lambda x: x["est_holding_yi"], reverse=True)
    visible = (
        pos_list
        if include_suspected_exit
        else [p for p in pos_list if p["status"] != "SUSPECTED_EXIT"]
    )
    active_cnt = sum(1 for p in visible if p["status"] != "SUSPECTED_EXIT")
    total_yi = round(sum(p["est_holding_yi"] for p in visible), 4)
    active_yi = round(
        sum(p["est_holding_yi"] for p in visible if p["status"] != "SUSPECTED_EXIT"), 4
    )
    return {
        "symbol": clean_sym,
        "days": meta["days"],
        "actual_days": meta["actual_days"],
        "latest_trade_date": meta["latest_trade_date"],
        "scope": meta["scope"],
        "mode": meta["mode"],
        "est_holding_yi": total_yi,
        "active_holding_yi": active_yi,
        "holder_count": len(visible),
        "active_holder_count": active_cnt,
        "weighted_unrealized_pct": _weighted_unrealized_pct(visible),
        "positions": visible,
    }


def get_single_trader_hotmoney_holdings(
    db: DuckDBClient,
    *,
    trader_name: str,
    days: int = 20,
    mode: str = "calibrated",
    include_suspected_exit: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return estimated current held stocks for a named hot-money trader or branch seat."""
    target = str(trader_name or "").strip()
    norm_target = normalize_seat_pattern(target)
    all_positions, meta = _simulate_all_positions(
        db, days=days, scope="all_active", mode=mode, settings=settings
    )
    matched = [
        p
        for p in all_positions
        if p["holder_key"] == target
        or p["holder_name"] == target
        or (norm_target and normalize_seat_pattern(p["holder_key"]) == norm_target)
    ]
    if not include_suspected_exit:
        matched = [p for p in matched if p["status"] != "SUSPECTED_EXIT"]
    matched.sort(key=lambda x: x["est_holding_yi"], reverse=True)
    active_cnt = sum(1 for p in matched if p["status"] != "SUSPECTED_EXIT")
    total_yi = round(sum(p["est_holding_yi"] for p in matched), 4)
    active_yi = round(
        sum(p["est_holding_yi"] for p in matched if p["status"] != "SUSPECTED_EXIT"), 4
    )
    return {
        **meta,
        "trader_name": target,
        "est_holding_yi": total_yi,
        "active_holding_yi": active_yi,
        "stock_count": len(matched),
        "active_stock_count": active_cnt,
        "weighted_unrealized_pct": _weighted_unrealized_pct(matched),
        "positions": matched,
    }
