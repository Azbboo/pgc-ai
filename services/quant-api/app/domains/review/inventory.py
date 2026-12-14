"""Replay owner-confirmed statements on the same timeline as actual fills.

Cash postings are never inferred from an ex-date. A change of units carries the
existing total cost and must reconcile exactly with the preceding share count.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import HTTPException

from app.domains.market import sessions
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
Key = tuple[str, str]


def money(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def net_cash(rows: Iterable[Row]) -> Decimal:
    return sum((Decimal(x["amount"]) for x in rows if x["category"] == "cash"), Decimal(0))


def order(row: Row) -> tuple[str, int]:
    return row["at"], row["seq"]


def _lot(item: Row, *, opening: bool = False) -> Row:
    return {
        "symbol": item["symbol"],
        "name": item["name"],
        "quantity": 0,
        "cost": Decimal(0),
        "holding_seq": item["seq"],
        "book_ids": [item.get("book_id", "main")],
        "since": item["at"],
        "brought_forward": opening,
    }


def _posting(item: Row, key: Key, lots: dict[Key, Row], seen: set[Key]) -> None:
    if item["category"] == "cash":
        # A distribution or a deduction may be posted after the user has sold out.
        if key not in seen:
            raise HTTPException(400, "该笔现金入账前没有这只股票的持有记录，请核对所在组合和时间")
        return
    if item["category"] == "opening":
        if key in seen:
            raise HTTPException(400, "期初持仓必须早于该股票的所有成交，已有期初时请先核对原记录")
        lot = lots[key] = _lot(item, opening=True)
        lot["cost"] = Decimal(item["amount"])
        seen.add(key)
    else:
        lot = lots.get(key)
        if not lot or lot["quantity"] != item["previous"]:
            raise HTTPException(400, "调整前股数与当时持仓不符，请先核对送转、拆并股和成交顺序")
    lot["quantity"] = item["quantity"]
    lot["last_fill"] = item["at"]
    item["holding_seq"] = lot["holding_seq"]
    item["cost"] = money(lot["cost"])


def _fill(item: Row, key: Key, lots: dict[Key, Row]) -> Decimal:
    lot = lots.setdefault(key, _lot(item))
    item["holding_seq"] = lot["holding_seq"]
    item["brought_forward"] = lot["brought_forward"]
    lot["last_fill"] = item["at"]
    qty = item["quantity"]
    price = Decimal(str(item["price"]))
    fee = Decimal(str(item["fee"] or 0))
    item["price"] = float(price)
    if item["fee"] is not None:
        item["fee"] = float(fee)
    pnl = Decimal(0)
    if item["side"] == "buy":
        lot["cost"] += price * qty + fee
        lot["quantity"] += qty
    else:
        if qty > lot["quantity"]:
            raise HTTPException(400, "按成交时间回算后，卖出数量超过当时持股，请核对成交时间和数量")
        basis = lot["cost"] if qty == lot["quantity"] else lot["cost"] * qty / lot["quantity"]
        pnl = price * qty - fee - basis
        item["realized"] = money(pnl)
        lot["cost"] -= basis
        lot["quantity"] -= qty
        if not lot["quantity"]:
            del lots[key]
    item["position_after"] = lot["quantity"]
    return pnl


def positions(fills: list[Row], adjustments: Iterable[Row] = ()) -> tuple[dict[str, Row], Decimal]:
    lots: dict[Key, Row] = {}
    seen: set[Key] = set()
    realized = Decimal(0)
    changes = list(adjustments)
    unit_times: set[tuple[Key, str]] = set()
    for item in changes:
        if item["category"] != "cash":
            mark = ((item["symbol"], item["book_id"]), item["at"][:16])
            if mark in unit_times:
                raise HTTPException(400, "同一股票同一分钟已有数量调整，请核对时间")
            unit_times.add(mark)
    for item in sorted([*fills, *changes], key=order):
        key = (item["symbol"], item.get("book_id", "main"))
        if "category" in item:
            _posting(item, key, lots, seen)
        else:
            if (key, item["at"][:16]) in unit_times:
                raise HTTPException(400, "同一分钟有数量调整和成交，无法确认先后顺序")
            realized += _fill(item, key, lots)
            seen.add(key)
    # Costs and inventory are matched per book, then folded for a member-level risk view.
    totals: dict[str, Row] = {}
    for (symbol, _), lot in lots.items():
        if symbol not in totals:
            totals[symbol] = lot
            continue
        total = totals[symbol]
        total["quantity"] += lot["quantity"]
        total["book_ids"].extend(lot["book_ids"])
        total["cost"] += lot["cost"]
        total["last_fill"] = max(lot["last_fill"], total["last_fill"])
        total["since"] = min(lot["since"], total["since"])
        total["brought_forward"] |= lot["brought_forward"]
        total.pop("holding_seq", None)
    return totals, realized


def factor_changes(db: DuckDBClient, holdings: dict[str, Row], close_day: str) -> dict[str, str]:
    """Surface evidence of a changed adjustment factor, never infer an entitlement."""
    starts = {symbol: p["since"][:10] for symbol, p in holdings.items() if p.get("since")}
    if not starts or min(starts.values()) >= close_day:
        return {}
    marks = ",".join("?" for _ in starts)
    rows = db.fetchall_dicts(
        f"""SELECT symbol,trade_date,adj_factor FROM screener_daily_snapshot
            WHERE symbol IN ({marks}) AND trade_date BETWEEN ? AND ?
            AND isfinite(adj_factor) AND adj_factor>0 ORDER BY trade_date""",
        [*starts, min(starts.values()), close_day],
    )
    previous: dict[str, float] = {}
    changed: dict[str, str] = {}
    for row in rows:
        symbol, day = row["symbol"], row["trade_date"]
        if day.isoformat() < starts[symbol] or not sessions.session_day(day):
            continue
        factor = float(row["adj_factor"])
        if symbol in previous and abs(factor / previous[symbol] - 1) > 1e-7:
            changed[symbol] = day.isoformat()
        previous[symbol] = factor
    return changed
