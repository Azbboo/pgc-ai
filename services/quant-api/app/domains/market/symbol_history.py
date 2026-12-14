"""Conservative, auditable repair of two legacy A-share exchange routing errors."""

from typing import Any
from uuid import uuid4

from app.storage.duckdb_client import DuckDBClient

# No changes to member positions, alerts or point-in-time archives.
_TABLES = ("screener_daily_snapshot", "daily_quotes", "limit_pool_history", "kline_cache")


def _correct(tx: Any, table: str, run_id: str) -> int:
    period = "src.period" if table == "kline_cache" else "''"
    same_period = "AND dst.period = src.period" if table == "kline_cache" else ""
    # Keep both sides of a collision untouched, even if the older key is wrong.
    rows = tx.execute_returning_dicts(
        f"""
        INSERT INTO market_symbol_corrections
            (run_id, relation_name, trade_date, period, original_symbol, canonical_symbol, original_row)
        SELECT ?, ?, src.trade_date, {period}, src.symbol, m.canonical, to_json(src)
        FROM (SELECT * FROM {table}
              WHERE symbol LIKE '92____.SH' OR symbol LIKE '20____.BJ') src
        CROSS JOIN LATERAL (
            SELECT CASE
                WHEN regexp_full_match(src.symbol, '92[0-9]{{4}}[.]SH') THEN left(src.symbol, 6) || '.BJ'
                WHEN regexp_full_match(src.symbol, '20[0-9]{{4}}[.]BJ') THEN left(src.symbol, 6) || '.SZ'
            END AS canonical
        ) m
        WHERE m.canonical IS NOT NULL
          AND NOT EXISTS (
            SELECT 1 FROM {table} dst WHERE dst.trade_date = src.trade_date
              AND upper(dst.symbol) = m.canonical {same_period}
          )
          AND NOT EXISTS (
            SELECT 1 FROM stock_directory d WHERE d.code = left(src.symbol, 6)
              AND upper(d.symbol) <> m.canonical
          )
        RETURNING trade_date
        """,
        [run_id, table],
    )
    if rows:
        tx.execute(
            f"""UPDATE {table} AS src SET symbol = log.canonical_symbol
                FROM market_symbol_corrections log
                WHERE log.run_id = ? AND log.relation_name = ?
                  AND src.symbol = log.original_symbol AND src.trade_date = log.trade_date
                  AND {period} = log.period""",
            [run_id, table],
        )
    return len(rows)


def repair_misclassified_bse_symbols(db: DuckDBClient) -> dict[str, int]:
    """Apply only known six-digit patterns, preserving factors and all future columns."""
    if getattr(db, "read_only", False):
        return {"skipped": 1}
    run_id = str(uuid4())
    # Work on DuckDB even when the worker also has a PostgreSQL transaction store.
    history = getattr(db, "olap", db)
    with history.oltp_transaction() as tx:
        return {table: _correct(tx, table, run_id) for table in _TABLES}
