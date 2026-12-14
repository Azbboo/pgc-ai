"""Comparable returns at the review date. Missing days never shift the sample back."""

from __future__ import annotations

from app.domains.market.pulse_fields import observed
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_pct_change

Metrics = dict[str, dict[str, float | None]]


def load_stock_windows(
    db: DuckDBClient, quote_td: str, symbols: list[str] | None = None, *, daily: bool = False
) -> Metrics:
    if not quote_td or symbols == []:
        return {}
    table = "daily_quotes" if daily else "screener_daily_snapshot"
    vol = "NULL::DOUBLE" if daily else "vol"
    restriction = f"AND sym IN ({','.join('?' for _ in symbols)})" if symbols else ""
    # The first previous close is the base for price returns. The volume
    # denominator, by contrast, needs a sixth observation (today excluded).
    rows = db.fetchall_dicts(
        f"""
        WITH days AS (
            SELECT DISTINCT trade_date FROM {table}
            WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT {20 if symbols else 6}
        ), recent AS (
            SELECT UPPER(symbol) AS sym, trade_date, close, prev_close, {vol} AS v,
                   dense_rank() OVER (ORDER BY trade_date DESC) AS rn
            FROM {table} JOIN days USING (trade_date)
        )
        SELECT sym, MAX(close) FILTER(WHERE rn=1) AS latest,
               COUNT(DISTINCT trade_date) FILTER(WHERE rn<=5 AND close>0 AND isfinite(close)) AS n5,
               MAX(prev_close) FILTER(WHERE rn=5) AS prev5,
               AVG(close) FILTER(WHERE rn<=5) AS ma5,
               COUNT(DISTINCT trade_date) FILTER(WHERE close>0 AND isfinite(close)) AS n20,
               MAX(prev_close) FILTER(WHERE rn=20) AS prev20,
               MAX(v) FILTER(WHERE rn=1) AS today,
               MAX(v) FILTER(WHERE rn=2) AS yesterday,
               COUNT(DISTINCT trade_date) FILTER(WHERE rn BETWEEN 2 AND 6 AND v>0 AND isfinite(v)) AS nv,
               AVG(v) FILTER(WHERE rn BETWEEN 2 AND 6) AS avg5
        FROM recent
        WHERE TRUE {restriction}
        GROUP BY sym HAVING MAX(trade_date)=? AND COUNT(*)=COUNT(DISTINCT trade_date)
        """,
        [quote_td, *(symbols or []), quote_td],
    )
    result: Metrics = {}
    for row in rows:
        price = observed(row["latest"], positive=True)
        if not price:
            continue
        prev5 = observed(row["prev5"], positive=True) if row["n5"] == 5 else None
        ma5 = observed(row["ma5"], positive=True) if row["n5"] == 5 else None
        prev20 = observed(row["prev20"], positive=True) if row["n20"] == 20 else None
        today = observed(row["today"], positive=True)
        yesterday = observed(row["yesterday"], positive=True)
        mean = observed(row["avg5"], positive=True) if row["nv"] == 5 else None
        result[row["sym"]] = {
            "cum_5d_pct": safe_pct_change(price, prev5) if prev5 else None,
            "cum_20d_pct": safe_pct_change(price, prev20) if prev20 else None,
            "ma5_dev_pct": safe_pct_change(price, ma5) if ma5 else None,
            "vol_mult_5d": round(today / mean, 2) if today and mean else None,
            "vol_mult_1d": round(today / yesterday, 2) if today and yesterday else None,
        }
    return result
