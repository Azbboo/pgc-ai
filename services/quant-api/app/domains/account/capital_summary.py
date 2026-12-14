"""Per-portfolio cost concentration, valuation coverage and explicitly dated translations."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.config import Settings
from app.domains.account.books import catalog
from app.domains.review.inventory import money as _round
from app.domains.review.ledger_facade import actual_books
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


def _sum(books: list[Row], field: str) -> Decimal:
    return sum((Decimal(str(b[field])) for b in books), Decimal(0))


def summary(db: DuckDBClient, owner: str, cfg: Settings) -> Row:
    conf = catalog(db, owner)
    books = actual_books(db, owner, cfg, conf["books"])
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
