"""One point-in-time eligibility predicate for a daily snapshot (SQL alias q)."""

TRADABLE_SQL = """
    q.close > 0 AND isfinite(q.close)
    AND q.vol IS NOT NULL AND isfinite(q.vol) AND q.vol > 0
    AND upper(q.name) NOT LIKE '%ST%' AND q.name NOT LIKE '%退%'
    AND NOT EXISTS (
        SELECT 1 FROM stock_fundamental_risk f
        WHERE f.symbol=q.symbol AND f.as_of_date=q.trade_date
          AND (f.is_suspended OR f.is_st_official)
    )
"""
