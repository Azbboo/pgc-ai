"""Equal-weight, fixed-membership sector minutes. Never use the demo rotation curves."""

from __future__ import annotations

from collections.abc import Collection
from datetime import date, datetime
from typing import Any

from app.config import get_settings
from app.domains.market.minute_quotes import minute_key
from app.domains.market.sessions import CN, now_cn, session_day
from app.storage.duckdb_client import DuckDBClient

Book = dict[str, dict[str, float]]
Row = dict[str, Any]


def imported_returns(
    db: DuckDBClient, td: str, symbols: set[str] | None = None, *, now: datetime | None = None,
) -> Book:
    """One read for all stocks. Only unadjusted quotes and the same day's official reference price."""
    clock = (now or now_cn()).astimezone(CN)
    if (td > clock.date().isoformat() or not session_day(date.fromisoformat(td))
            or get_settings().allow_market_demo_seed() or symbols == set()):
        return {}
    if not db.fetch_scalar(
        """SELECT count(*) FROM information_schema.columns WHERE table_schema='main'
           AND table_name='intraday_vwap_bars' AND column_name='import_batch'"""
    ):
        return {}
    until = clock.strftime("%H:%M") if td == clock.date().isoformat() else "15:00"
    where = "AND m.symbol IN (SELECT unnest(?))" if symbols else ""
    params = [td, until] + ([sorted(symbols)] if symbols else [])
    rows = db.fetchall_tuples(
        f"""WITH quotes AS (
            SELECT upper(m.symbol) AS symbol, m.minute_label AS stamp,
                   round((m.price/s.prev_close-1)*100, 6) AS gain
            FROM intraday_vwap_bars m
            JOIN screener_daily_snapshot s USING(trade_date,symbol)
            WHERE m.trade_date=? AND m.minute_label<=? AND trim(m.import_batch)<>''
              AND isfinite(m.price) AND isfinite(m.vwap_price) AND isfinite(s.prev_close)
              AND m.price>0 AND m.vwap_price>0 AND s.prev_close>0 {where}
        )
        SELECT symbol,list(stamp),list(gain) FROM quotes
        WHERE isfinite(gain) GROUP BY symbol""", params,
    )
    book: Book = {}
    valid: dict[str, bool] = {}
    for symbol, labels, changes in rows:
        prices = {}
        for label, gain in zip(labels, changes, strict=True):
            if label not in valid:
                valid[label] = minute_key(label) == label
            if valid[label]:
                prices[label] = gain
        if prices:
            book[symbol] = prices
    return book


def sector_curves(
    db: DuckDBClient, td: str, groups: dict[str, Collection[str]], *, archived: bool,
) -> dict[str, list[Row]]:
    if archived:
        from app.domains.sector.archive import read_minutes

        book = read_minutes(db, td)
    else:
        pool = {s for members in groups.values() for s in members}
        book = imported_returns(db, td, pool)
    return {code: aggregate(book, members) for code, members in groups.items()}


def aggregate(book: Book, members: Collection[str]) -> list[Row]:
    """A missing member is not flat. A point with incomplete coverage has no return or breadth."""
    expected = set(members)
    values: dict[str, list[float]] = {}
    for symbol in sorted(expected):
        for stamp, change in book.get(symbol, {}).items():
            values.setdefault(stamp, []).append(change)
    curve = []
    for stamp, gains in sorted(values.items()):
        count = len(gains)
        complete = count == len(expected)
        curve.append({
            "time": stamp, "observed": count, "total": len(expected),
            "pct_chg": round(sum(gains)/count, 2) if complete else None,
            "breadth": round(sum(g > 0 for g in gains)*100/count, 1) if complete else None,
        })
    return curve
