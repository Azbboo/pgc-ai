"""One point-in-time eligibility predicate for a daily snapshot (SQL alias q)."""

from datetime import UTC, date, datetime, time

from app.domains.market import sessions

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

# An undated or later directory revision cannot veto an observed historical quote.
CANDIDATE_SQL = TRADABLE_SQL + """
    AND NOT EXISTS (
        SELECT 1 FROM stock_directory d WHERE d.symbol=q.symbol AND d.updated_at<=?
          AND (upper(d.name) LIKE '%ST%' OR d.name LIKE '%退%' OR d.list_status='D')
    )
"""


def directory_cutoff(day, at=None):
    end = datetime.combine(date.fromisoformat(str(day)), time.max, sessions.CN)
    now = sessions.now_cn()
    at = at or now
    if at.tzinfo is None:
        at = at.replace(tzinfo=sessions.CN)
    return min(now, at, end).astimezone(UTC).replace(tzinfo=None)
