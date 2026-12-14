"""Quote, volume and limit evidence for one trading date, shared across intelligence views."""

from __future__ import annotations

import math
from typing import Any

from app.domains.market import completed
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _value(value: object, *, positive: bool = False) -> float | None:
    n = safe_float(value, math.nan)
    return round(n, 2) if math.isfinite(n) and (not positive or n > 0) else None


def load_quote_lookup(
    db: DuckDBClient, day: str | None = None
) -> tuple[str, dict[str, dict[str, Any]], dict[str, int]]:
    if not day:
        last,_ = completed.quote_source(db)
        if last is None:
            return "", {}, {}
        day = str(last)[:10]
    quotes: dict[str, dict[str, Any]] = {}
    boards: dict[str, int] = {}
    # The daily file may have a measured volume ratio or board count that cannot be
    # reconstructed from the snapshot alone. Never carry them across dates or price conflicts.
    for r in db.fetchall_dicts(
        """SELECT symbol,name,close,pct_chg,turnover_yi,vol_mult_5d,consec_boards
                                     FROM daily_quotes WHERE trade_date=?""",
        [day],
    ):
        price = _value(r["close"], positive=True)
        if price is None:
            continue
        sym = str(r["symbol"]).upper()
        quotes[sym] = {
            "name": str(r["name"]),
            "price": price,
            "pct_chg": _value(r["pct_chg"]),
            "amount_yi": _value(r.get("turnover_yi")),
            "vol_mult": _value(r["vol_mult_5d"], positive=True),
        }
        if r.get("consec_boards"):
            boards[sym] = int(r["consec_boards"])

    for r in db.fetchall_dicts(
        """
        WITH days AS (
            SELECT DISTINCT trade_date FROM screener_daily_snapshot
             WHERE trade_date<=? ORDER BY trade_date DESC LIMIT 6
        ), recent AS (
            SELECT symbol,name,close,pct_chg,amount_yi,vol,trade_date,
                   AVG(vol) OVER w AS avg5, COUNT(*) OVER w AS n, MIN(vol) OVER w AS low_vol,
                   COUNT(vol) OVER w AS observed
              FROM screener_daily_snapshot WHERE trade_date IN (SELECT trade_date FROM days)
            WINDOW w AS (PARTITION BY symbol ORDER BY trade_date ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING)
        )
        SELECT symbol,name,close,pct_chg,amount_yi,
               CASE WHEN observed=5 AND n=5 AND low_vol>0 AND avg5>0 AND vol>0 THEN vol/NULLIF(avg5,0) END AS mult
          FROM recent WHERE trade_date=?
        """,
        [day, day],
    ):
        sym = str(r["symbol"]).upper()
        price = _value(r["close"], positive=True)
        if price is None:
            continue
        prior = quotes.get(sym, {})
        if prior.get("price") != price:
            prior = {}
            boards.pop(sym, None)
        quotes[sym] = {
            "name": str(r["name"]),
            "price": price,
            "pct_chg": _value(r["pct_chg"]),
            "amount_yi": _value(r["amount_yi"]),
            "vol_mult": _value(r["mult"], positive=True) or prior.get("vol_mult"),
        }

    for r in db.fetchall_dicts(
        """SELECT symbol,limit_type,is_break,limit_times FROM limit_pool_history
                                   WHERE trade_date=?""",
        [day],
    ):
        sym = str(r["symbol"]).upper()
        if r["limit_type"] == "u" and r["is_break"] is False and safe_float(r["limit_times"]) > 0:
            boards[sym] = int(r["limit_times"])
        else:
            boards.pop(sym, None)
    return day, quotes, boards
