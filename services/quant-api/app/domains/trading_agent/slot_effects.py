"""Keep historical recomputations out of member lists and the intraday broadcast."""

from datetime import time

from app.domains.market import completed, sessions
from app.storage.duckdb_client import DuckDBClient


def current_close(db: DuckDBClient, trade_date: str) -> bool:
    now = sessions.now_cn()
    expected = completed.expected(now)
    if expected is None or expected.isoformat() != trade_date:
        return False
    actual, _ = completed.quote_source(db, now)
    return actual == expected


def during_session(trade_date: str) -> bool:
    at = sessions.now_cn()
    clock = at.time()
    return (
        at.date().isoformat() == trade_date
        and sessions.session_day(at.date())
        and (time(9, 30) <= clock <= time(11, 30) or time(13) <= clock <= time(15))
    )
