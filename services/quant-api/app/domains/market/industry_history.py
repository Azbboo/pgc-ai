"""Point-in-time fallback for dates without a sector membership delivery."""
from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, time, timedelta

from app.storage.duckdb_client import DuckDBClient

# Stock directory stamps are UTC. Make a post-close change visible on the next
# observable session only. The query consumer has the actual session list.
CLOSE = time(7)


def record_industries(db: DuckDBClient) -> None:
    """Called by the existing writable directory sync before and after replacement."""
    db.execute(
        """INSERT INTO stock_industry_history (symbol, observed_at, industry)
           WITH last_seen AS (
               SELECT symbol, observed_at, industry FROM stock_industry_history
               QUALIFY row_number() OVER (PARTITION BY symbol ORDER BY observed_at DESC)=1
           )
           SELECT upper(d.symbol), d.updated_at, trim(coalesce(d.industry, ''))
           FROM stock_directory d LEFT JOIN last_seen h ON h.symbol=upper(d.symbol)
           WHERE isfinite(d.updated_at) AND (h.observed_at IS NULL OR
                 (d.updated_at>h.observed_at AND h.industry<>trim(coalesce(d.industry, ''))))
           ON CONFLICT DO NOTHING"""
    )


def revisions(
    db: DuckDBClient, start: str, until: str, *, projection: bool = False,
) -> Iterator[tuple[str, str, str]]:
    """Iterate by observation time including the last record before the window.
    Blank industries supersede earlier classifications. A static cross-section
    for offline experiments must be explicitly requested.
    """
    if projection:
        for symbol, industry in db.fetchall_tuples("SELECT upper(symbol), industry FROM stock_directory"):
            yield start, symbol, str(industry or "").strip()
        return

    lower = datetime.combine(date.fromisoformat(start), CLOSE)
    upper = datetime.combine(date.fromisoformat(until), CLOSE)
    exists = db.fetch_scalar(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_name='stock_industry_history'"
    )
    prior = "SELECT symbol, industry, observed_at FROM stock_industry_history UNION ALL" if exists else ""
    data = db.fetchall_tuples(
        f"""WITH versions(symbol,industry,observed_at) AS (
                {prior}
                SELECT upper(symbol), coalesce(industry,''), updated_at FROM stock_directory
            )
            SELECT symbol, industry, observed_at FROM versions
            WHERE isfinite(observed_at) AND observed_at<=?
            QUALIFY row_number() OVER (PARTITION BY symbol, greatest(observed_at, ?::TIMESTAMP)
                                        ORDER BY observed_at DESC, industry) = 1
            ORDER BY observed_at, symbol""",
        [upper, lower],
    )
    for symbol, industry, at in data:
        effective = at.date() + timedelta(days=int(at.time() > CLOSE))
        yield max(start, effective.isoformat()), symbol, str(industry or "").strip()


def industries_at(db: DuckDBClient, day: str) -> dict[str, str]:
    return {symbol: label for _, symbol, label in revisions(db, day, day) if label and label != "A股"}
