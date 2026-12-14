"""Per-portfolio cost concentration, valuation coverage and explicitly dated translations."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from app.config import Settings
from app.domains.account.books import catalog
from app.domains.review import personal_trades as cn
from app.domains.us_options.execution_replay import replay
from app.domains.us_options.executions import enabled_symbols
from app.domains.us_options.marks import QuoteBook
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def _round(x: Decimal) -> float:
    return cn._money(x)


def _cn(db: DuckDBClient, fills: list[Row], adjustments: list[Row]) -> Row:
    positions, realized = cn._positions(fills, adjustments)
    as_of, unrealized = cn._mark_positions(db, positions)
    parts = [
        {
            "symbol": p["symbol"],
            "name": p["name"],
            "cost": p["cost"],
            "market_value": p["valuation"],
            "as_of": as_of if p["valuation"] is not None else None,
            "industry": p["industry"],
            "factor_day": p.get("factor_day"),
            "gap": "" if p["valuation"] is not None else "缺少成交后的同日收盘价",
        }
        for p in positions.values()
    ]
    return dict(
        realized=_round(realized),
        closing_count=sum(f.get("realized") is not None and f["side"]=="sell" for f in fills),
        unrealized=unrealized,
        items=parts,
        fees_missing=sum(f["fee"] is None for f in fills),
        active=bool(fills or adjustments),
        cash_income=_round(cn.inventory.net_cash(adjustments)),
    )


def _us(data: Row, sectors: dict[str, str]) -> Row:
    parts = []
    for g in data["groups"]:
        for leg in g["legs"]:
            if not leg["remaining"]:
                continue
            mark = leg["mark"] or {}
            parts.append(
                dict(
                    symbol=g["symbol"],
                    name=leg["occ"] or g["strategy"],
                    cost=leg["cost"],
                    market_value=leg["exposure"],
                    as_of=mark.get("stamp") if leg["exposure"] is not None else None,
                    delayed=mark.get("delayed"),
                    industry=sectors.get(g["symbol"]),
                    gap=mark.get("reason"),
                    pending=leg["state"] == "settlement",
                )
            )
    return dict(
        realized=data["realized"],
        closing_count=sum(len(leg["exits"]) for g in data["groups"] for leg in g["legs"]),
        unrealized=data["unrealized"],
        items=parts,
        fees_missing=0,
        active=bool(data["groups"]),
    )


def _exposure(account: Row, details: Row) -> Row:
    equity = Decimal(account["equity"]) if account.get("equity") else None
    items = details["items"]
    cost = sum((Decimal(str(p["cost"])) for p in items), Decimal(0))
    marked = 0
    for p in items:
        p["cost_pct"] = _round(Decimal(str(p["cost"])) * 100 / cost) if cost else None
        p["equity_pct"] = None
        if p["market_value"] is not None:
            marked += 1
            if equity and (p["as_of"] or "")[:10] == account["equity_day"]:
                p["equity_pct"] = _round(Decimal(str(p["market_value"])) * 100 / equity)
    details.update(cost=_round(cost), open_count=len(items), marked_count=marked)
    return {**account, **details}


def _sum(books: list[Row], field: str) -> Decimal:
    return sum((Decimal(str(b[field])) for b in books), Decimal(0))


def summary(db: DuckDBClient, owner: str, cfg: Settings) -> Row:
    conf = catalog(db, owner)
    _, active, _, adjustments = cn.active_records(db, owner, "actual")
    domestic: dict[str, list[Row]] = {}
    for f in active.values():
        domestic.setdefault(f.get("book_id", "main"), []).append(f)
    american: dict[str, dict[int, Row]] = {}
    for row in db.fetchall_dicts(
        "SELECT book_id,seq,payload FROM user_us_journal WHERE user_id=? ORDER BY book_id,seq", [owner]
    ):
        american.setdefault(row["book_id"], {})[row["seq"]] = json.loads(row["payload"])
    quotes = QuoteBook(db, cfg)
    enabled = enabled_symbols(db)
    sectors = {
        r["symbol"]: r["sector"] for r in db.fetchall_dicts("SELECT symbol,sector FROM us_universe_symbols")
    }
    books = []
    for b in conf["books"]:
        bid = b["book_id"]
        if b["market"] == "CN_A":
            details = _cn(db, domestic.get(bid, []), [a for a in adjustments.values() if a["book_id"] == bid])
        else:
            details = _us(replay(american.get(bid, {}), quotes, enabled), sectors)
        books.append(_exposure(b, details))

    currencies = []
    for cc in ("CNY", "USD"):
        group = [b for b in books if b["currency"] == cc and (b["active"] or b.get("equity"))]
        days = {b.get("equity_day") for b in group}
        consistent = len(days) == 1 and all(b.get("equity") for b in group)
        currencies.append(
            dict(
                currency=cc,
                cash_income=_round(_sum(group, "cash_income")) if cc == "CNY" else None,
                cost=_round(_sum(group, "cost")),
                realized=_round(_sum(group, "realized")),
                closing_count=sum(b["closing_count"] for b in group),
                fees_missing=sum(b["fees_missing"] for b in group),
                count=len(group),
                open_count=sum(b["open_count"] for b in group),
                marked_count=sum(b["marked_count"] for b in group),
                equity=_round(_sum(group, "equity")) if consistent else None,
                equity_day=next(iter(days)) if consistent else None,
            )
        )
    fx = conf["exchange"]
    converted = None
    if fx and all(c["count"] for c in currencies):
        rate = Decimal(fx["cny_per_usd"])

        def fold(field: str) -> float:
            return _round(Decimal(str(currencies[0][field])) + rate * Decimal(str(currencies[1][field])))

        matched = all(c["equity_day"] == fx["as_of"] for c in currencies)
        converted = dict(
            cost=fold("cost"), realized=fold("realized"), equity=fold("equity") if matched else None
        )
    return {**conf, "books": books, "currencies": currencies, "converted": converted}
