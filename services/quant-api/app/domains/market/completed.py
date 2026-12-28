"""Choose one closed domestic session for a comparable set of marks."""

from datetime import date, datetime, timedelta
from typing import Literal

from duckdb import CatalogException

from app.domains.market import sessions
from app.domains.market.pulse_fields import observed
from app.storage.duckdb_client import DuckDBClient


def expected(now: datetime) -> date | None:
    last = sessions.closed_through(now)
    iso = sessions.prior_session((last + timedelta(days=1)).isoformat())
    return date.fromisoformat(iso) if iso else None


def latest(db: DuckDBClient, now: datetime | None = None) -> date | None:
    """A newer incomplete day must not allow different instruments to use different dates."""
    return latest_from(db, "screener_daily_snapshot", now)


def latest_from(
    db: DuckDBClient,
    table: Literal[
        "screener_daily_snapshot",
        "daily_quotes",
        "market_pulse_daily",
        "intel_hot_ranks",
        "intel_lhb_summary",
        "theme_daily_flow",
        "theme_rotation_daily",
        "limit_pool_history",
        "daily_auction",
    ],
    now: datetime | None = None,
    *,
    until_day: date | None = None,
) -> date | None:
    if table not in {
        "screener_daily_snapshot",
        "daily_quotes",
        "market_pulse_daily",
        "intel_hot_ranks",
        "intel_lhb_summary",
        "theme_daily_flow",
        "theme_rotation_daily",
        "limit_pool_history",
        "daily_auction",
    }:
        raise ValueError("Unknown close source")
    until = until_day or sessions.closed_through(now or sessions.now_cn())
    first = date(min(sessions.CONFIRMED), 1, 1)
    end = min(until, date(max(sessions.CONFIRMED), 12, 31))
    try:
        rows = db.fetchall_dicts(
            f"""SELECT DISTINCT trade_date FROM {table}
               WHERE trade_date BETWEEN ? AND ? AND isodow(trade_date) BETWEEN 1 AND 5
               ORDER BY trade_date DESC LIMIT 24""",
            [first, end],
        )
    except CatalogException:
        # Standalone read-only snapshots may lack this source altogether.
        return None
    return next((r["trade_date"] for r in rows if sessions.session_day(r["trade_date"])), None)


def latest_intel_day(db: DuckDBClient, at: datetime) -> date | None:
    """Find a local session without substituting a calendar date for absent observations."""
    return (
        latest(db, at)
        or latest_from(db, "intel_hot_ranks", until_day=at.date())
        or latest_from(db, "market_pulse_daily", at)
        or latest_from(db, "daily_quotes", at)
    )


def quote_source(db: DuckDBClient, now: datetime | None = None) -> tuple[date | None, bool]:
    """Prefer a common closing file. Consult the legacy source only for a missing file."""
    at = now or sessions.now_cn()
    day = latest(db, at)
    return (day, True) if day else (latest_from(db, "daily_quotes", at), False)


def close_fields(row: dict, day: date | None) -> dict:
    """A missing quote does not imply a flat day or an average volume."""
    close = observed(row.get("close"), positive=True)
    change = observed(row.get("pct_chg"))
    multiple = observed(row.get("vol_mult_5d"), positive=True)
    if not day or close is None or round(close, 2) <= 0:
        return {"quote_day": None, "price": None, "chg": None, "volMult": None}
    return {
        "quote_day": day.isoformat(),
        "price": round(close, 2),
        "chg": round(change, 2) if change is not None else None,
        "volMult": round(multiple, 2) if multiple is not None and round(multiple, 2) > 0 else None,
    }
