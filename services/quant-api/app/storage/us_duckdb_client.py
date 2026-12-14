"""Independent US Market & Options DuckDB + Monthly Parquet Storage Client.

Physically isolated from A-share `pgc_ai_20d.duckdb` (ADR-002 Decision 5) to eliminate
file-lock contention across `quant-worker-us` and `quant-api`.
"""

from __future__ import annotations

import os
import re
import threading
import time
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from app.config import Settings, get_settings
from app.storage.duckdb_client import configure_duckdb_connection

US_OLAP_TABLES: frozenset[str] = frozenset(
    {
        "us_underlying_daily",
        "us_underlying_intraday",
        "us_option_chain_eod",
        "us_iv_history_daily",
        "us_gex_history_daily",
    }
)

_MONTH_YM_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_SQL_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_LOCK_RETRY_DELAYS: tuple[float, ...] = (
    0.02,
    0.04,
    0.08,
    0.12,
    0.16,
    0.22,
    0.28,
    0.35,
    0.40,
    0.45,
    0.45,
    0.45,
)
_ALLOWED_READONLY_STMT_TYPES: frozenset[Any] = frozenset(
    {
        duckdb.StatementType.SELECT,
        duckdb.StatementType.PRAGMA,
        duckdb.StatementType.EXPLAIN,
    }
)
_LEADING_SQL_WS_COMMENT_RE = re.compile(r"^(?:\s|--[^\n]*(?:\n|$)|/\*[\s\S]*?\*/)*")
_EXPLAIN_PREFIX_RE = re.compile(r"^EXPLAIN\s+(?:ANALYZE\s+)?", re.IGNORECASE)
_DOLLAR_QUOTE_OPEN_RE = re.compile(r"\$(?:(?:[A-Za-z_]|[^\x00-\x7f])(?:[A-Za-z0-9_]|[^\x00-\x7f])*)?\$")
_READONLY_FORBIDDEN_KEYWORDS_RE = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|MERGE|CREATE|DROP|ALTER|TRUNCATE|COPY|ATTACH|DETACH|VACUUM|CALL)\b",
    re.IGNORECASE,
)

US_OLAP_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS us_underlying_daily (
    trade_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    open DOUBLE,
    high DOUBLE,
    low DOUBLE,
    close DOUBLE NOT NULL,
    prev_close DOUBLE,
    pct_chg DOUBLE,
    volume BIGINT DEFAULT 0,
    vwap DOUBLE DEFAULT 0.0,
    transactions INTEGER DEFAULT 0,
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS us_underlying_intraday (
    trade_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    bar_ts TIMESTAMP NOT NULL,
    open DOUBLE NOT NULL,
    high DOUBLE NOT NULL,
    low DOUBLE NOT NULL,
    close DOUBLE NOT NULL,
    volume BIGINT DEFAULT 0,
    vwap DOUBLE DEFAULT 0.0,
    PRIMARY KEY (trade_date, symbol, bar_ts)
);

CREATE TABLE IF NOT EXISTS us_option_chain_eod (
    trade_date DATE NOT NULL,
    underlying VARCHAR(16) NOT NULL,
    expiration DATE NOT NULL,
    occ_symbol VARCHAR(32) NOT NULL,
    contract_type VARCHAR(8) NOT NULL,
    strike DOUBLE NOT NULL,
    bid DOUBLE DEFAULT 0.0,
    ask DOUBLE DEFAULT 0.0,
    mid DOUBLE DEFAULT 0.0,
    last DOUBLE DEFAULT 0.0,
    volume INTEGER DEFAULT 0,
    open_interest INTEGER DEFAULT 0,
    implied_volatility DOUBLE,
    delta DOUBLE,
    gamma DOUBLE,
    theta DOUBLE,
    vega DOUBLE,
    spot_price DOUBLE DEFAULT 0.0,
    is_delayed BOOLEAN DEFAULT TRUE,
    PRIMARY KEY (trade_date, occ_symbol)
);

CREATE TABLE IF NOT EXISTS us_iv_history_daily (
    trade_date DATE NOT NULL,
    underlying VARCHAR(16) NOT NULL,
    atm_iv_30d DOUBLE,
    iv_rank_252d DOUBLE,
    iv_percentile_252d DOUBLE,
    hv_20d DOUBLE,
    spot_close DOUBLE DEFAULT 0.0,
    PRIMARY KEY (trade_date, underlying)
);

CREATE TABLE IF NOT EXISTS us_gex_history_daily (
    trade_date DATE NOT NULL,
    underlying VARCHAR(16) NOT NULL,
    spot_close DOUBLE NOT NULL,
    total_net_gex DOUBLE NOT NULL,
    zero_gamma_flip DOUBLE,
    call_wall DOUBLE,
    put_wall DOUBLE,
    max_pain DOUBLE,
    total_call_oi BIGINT DEFAULT 0,
    total_put_oi BIGINT DEFAULT 0,
    PRIMARY KEY (trade_date, underlying)
);
"""


def _validate_us_olap_table(table: str) -> str:
    clean = table.strip().lower()
    if clean not in US_OLAP_TABLES:
        raise ValueError(f"Unsupported US OLAP table: {table!r}")
    return clean


def _validate_month_ym(month_ym: str) -> str:
    clean = month_ym.strip()
    if not _MONTH_YM_RE.match(clean):
        raise ValueError(f"Invalid YYYY-MM partition key: {month_ym!r}")
    return clean


def _is_lock_conflict(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return "conflicting lock" in msg or "could not set lock" in msg


def _connect_with_retry(db_path: Path | str, *, read_only: bool) -> duckdb.DuckDBPyConnection:
    if str(db_path) == ":memory:":
        return configure_duckdb_connection(duckdb.connect(":memory:"))
    for idx, delay in enumerate((*_LOCK_RETRY_DELAYS, 0.0)):
        try:
            return configure_duckdb_connection(duckdb.connect(str(db_path), read_only=read_only))
        except duckdb.IOException as exc:
            if _is_lock_conflict(exc) and idx < len(_LOCK_RETRY_DELAYS):
                time.sleep(delay)
                continue
            raise
    raise duckdb.IOException(f"Failed to open DuckDB file: {db_path}")


def _strip_sql_comments_and_quotes(sql: str) -> str:
    """Replace SQL comments (--, /* */) and quoted literals/identifiers ('...', \"...\", $$...$$, $tag$...$tag$) with spaces."""
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            out.append(" ")
            i += 2
            while i < n and sql[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            out.append(" ")
            i += 2
            depth = 1
            while i < n and depth > 0:
                if sql[i] == "/" and i + 1 < n and sql[i + 1] == "*":
                    depth += 1
                    i += 2
                elif sql[i] == "*" and i + 1 < n and sql[i + 1] == "/":
                    depth -= 1
                    i += 2
                else:
                    i += 1
            continue
        if (
            ch in ("e", "E")
            and i + 1 < n
            and sql[i + 1] == "'"
            and (i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] == "_"))
        ):
            out.append(" ")
            i += 2
            while i < n:
                if sql[i] == "\\" and i + 1 < n:
                    i += 2
                elif sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        i += 2
                    else:
                        i += 1
                        break
                else:
                    i += 1
            continue
        if ch == "$" and (i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] in ("_", "$") or ord(sql[i - 1]) >= 128)):
            dollar_match = _DOLLAR_QUOTE_OPEN_RE.match(sql, i)
            if dollar_match is not None:
                delim = dollar_match.group(0)
                out.append(" ")
                close_idx = sql.find(delim, dollar_match.end())
                if close_idx == -1:
                    i = n
                else:
                    i = close_idx + len(delim)
                continue
        if ch in ("'", '"'):
            quote = ch
            out.append(" ")
            i += 1
            while i < n:
                if sql[i] == quote:
                    if i + 1 < n and sql[i + 1] == quote:
                        i += 2
                    else:
                        i += 1
                        break
                else:
                    i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _validate_readonly_sql(sql: str) -> None:
    """Validate that `sql` is a single strictly read-only DuckDB statement."""
    if not sql or not sql.strip():
        raise RuntimeError("UsDuckDBClient is open in read-only mode")
    extract_fn = getattr(duckdb, "extract_statements", None)
    if callable(extract_fn):
        stmts = extract_fn(sql)
        if len(stmts) != 1:
            raise RuntimeError("UsDuckDBClient is open in read-only mode")
        stmt = stmts[0]
        if stmt.type not in _ALLOWED_READONLY_STMT_TYPES:
            raise RuntimeError("UsDuckDBClient is open in read-only mode")
        if stmt.type == duckdb.StatementType.EXPLAIN:
            stripped = _LEADING_SQL_WS_COMMENT_RE.sub("", stmt.query)
            inner_sql = _EXPLAIN_PREFIX_RE.sub("", stripped, count=1)
            if not inner_sql or inner_sql == stripped:
                raise RuntimeError("UsDuckDBClient is open in read-only mode")
            _validate_readonly_sql(inner_sql)
            return
        if stmt.type == duckdb.StatementType.SELECT:
            sanitized = _strip_sql_comments_and_quotes(stmt.query)
            if _READONLY_FORBIDDEN_KEYWORDS_RE.search(sanitized):
                raise RuntimeError("UsDuckDBClient is open in read-only mode")
        return

    first_kw = sql.lstrip().split(None, 1)[0].upper()
    if first_kw not in ("SELECT", "WITH", "PRAGMA", "EXPLAIN"):
        raise RuntimeError("UsDuckDBClient is open in read-only mode")
    if first_kw in ("SELECT", "WITH"):
        sanitized = _strip_sql_comments_and_quotes(sql)
        if _READONLY_FORBIDDEN_KEYWORDS_RE.search(sanitized):
            raise RuntimeError("UsDuckDBClient is open in read-only mode")


class UsDuckDBClient:
    """Thread-safe DuckDB + Parquet wrapper dedicated exclusively to US market & options OLAP."""

    def __init__(
        self,
        db_path: str | Path,
        parquet_dir: str | Path | None = None,
        *,
        read_only: bool = False,
    ) -> None:
        self.db_path = Path(db_path)
        self.read_only = read_only
        self._is_memory = str(db_path) == ":memory:"
        if not self._is_memory and not read_only:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if parquet_dir is not None:
            self.parquet_dir = Path(parquet_dir)
        elif self._is_memory:
            self.parquet_dir = Path("./data/us_parquet")
        else:
            self.parquet_dir = self.db_path.parent / "us_parquet"
        if not read_only:
            self.parquet_dir.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        if self._is_memory or read_only:
            # Never hold a persistent disk lock across idle time in read_only=True mode.
            # Keep only an empty :memory: schema placeholder for missing/uninitialized DB fallback.
            self._conn = duckdb.connect(":memory:")
            self._conn.execute(US_OLAP_SCHEMA_SQL)
            self._is_memory_placeholder = bool(read_only and not self._is_memory)
        else:
            self._conn = _connect_with_retry(self.db_path, read_only=False)
            self._is_memory_placeholder = False
            self.init_schema()

    def _open_ephemeral_ro_conn(self) -> duckdb.DuckDBPyConnection | None:
        """Open a short-lived read-only disk connection if DB file exists and has US OLAP schema."""
        if not self.read_only or self._is_memory:
            return None
        if not self.db_path.is_file():
            return None
        try:
            if self.db_path.stat().st_size <= 0:
                return None
        except OSError:
            return None

        try:
            disk_conn = _connect_with_retry(self.db_path, read_only=True)
        except duckdb.ConnectionException:
            raise
        except duckdb.IOException as exc:
            if _is_lock_conflict(exc):
                raise
            return None
        except (duckdb.Error, OSError):
            return None

        try:
            has_schema = disk_conn.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_name = 'us_underlying_daily'"
            ).fetchone()
        except duckdb.Error:
            has_schema = None

        if has_schema is None:
            try:
                disk_conn.close()
            except Exception:
                pass
            return None
        return disk_conn

    def init_schema(self) -> None:
        """Execute US OLAP DDL idempotently."""
        if self.read_only:
            return
        with self._lock:
            self._conn.execute(US_OLAP_SCHEMA_SQL)
            # Older archives forced a made-up candle for a close-only observation.
            columns = self._conn.execute("PRAGMA table_info('us_underlying_daily')").fetchall()
            for name in ("open", "high", "low", "prev_close", "pct_chg"):
                if any(r[1] == name and r[3] for r in columns):
                    self._conn.execute(f"ALTER TABLE us_underlying_daily ALTER COLUMN {name} DROP NOT NULL")

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> None:
        if self.read_only:
            _validate_readonly_sql(sql)
        with self._lock:
            if self.read_only and not self._is_memory:
                disk_conn = self._open_ephemeral_ro_conn()
                if disk_conn is not None:
                    try:
                        if params is not None:
                            disk_conn.execute(sql, list(params))
                        else:
                            disk_conn.execute(sql)
                    finally:
                        disk_conn.close()
                    return
            if params is not None:
                self._conn.execute(sql, list(params))
            else:
                self._conn.execute(sql)

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        if self.read_only:
            raise RuntimeError("UsDuckDBClient is open in read-only mode")
        if not rows:
            return
        with self._lock:
            self._conn.execute("BEGIN TRANSACTION")
            try:
                self._conn.executemany(sql, [list(r) for r in rows])
                self._conn.execute("COMMIT")
            except Exception:
                try:
                    self._conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise

    def bulk_upsert_rows(
        self,
        table: str,
        columns: Sequence[str],
        rows: Sequence[Sequence[Any]],
    ) -> int:
        """Bulk upsert rows into `table` via registered DataFrame inside an explicit transaction."""
        if self.read_only:
            raise RuntimeError("UsDuckDBClient is open in read-only mode")
        tbl = _validate_us_olap_table(table)
        col_list = [c.strip() for c in columns]
        if not col_list or any(not _SQL_IDENTIFIER_RE.match(c) for c in col_list):
            raise ValueError(f"Invalid column list for bulk_upsert_rows: {columns!r}")
        if not rows:
            return 0

        df = pd.DataFrame([list(r) for r in rows], columns=col_list)
        cols_sql = ", ".join(col_list)
        view_name = f"_bulk_upsert_{uuid.uuid4().hex[:12]}"

        with self._lock:
            self._conn.execute("BEGIN TRANSACTION")
            registered = False
            try:
                self._conn.register(view_name, df)
                registered = True
                self._conn.execute(
                    f"INSERT OR REPLACE INTO {tbl} ({cols_sql}) SELECT {cols_sql} FROM {view_name}"
                )
                self._conn.execute("COMMIT")
            except Exception:
                try:
                    self._conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
            finally:
                if registered:
                    try:
                        self._conn.unregister(view_name)
                    except Exception:
                        pass
        return len(rows)

    def fetchall_dicts(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        if self.read_only:
            _validate_readonly_sql(sql)
        with self._lock:
            if self.read_only and not self._is_memory:
                disk_conn = self._open_ephemeral_ro_conn()
                if disk_conn is not None:
                    try:
                        cursor = (
                            disk_conn.execute(sql, list(params))
                            if params is not None
                            else disk_conn.execute(sql)
                        )
                        cols = [desc[0] for desc in cursor.description] if cursor.description else []
                        rows = cursor.fetchall()
                        return [dict(zip(cols, row, strict=False)) for row in rows]
                    finally:
                        disk_conn.close()
            cursor = self._conn.execute(sql, list(params)) if params is not None else self._conn.execute(sql)
            cols = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchall()
            return [dict(zip(cols, row, strict=False)) for row in rows]

    def fetchone_dict(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        rows = self.fetchall_dicts(sql, params)
        return rows[0] if rows else None

    def fetch_scalar(self, sql: str, params: Sequence[Any] | None = None) -> Any:
        if self.read_only:
            _validate_readonly_sql(sql)
        with self._lock:
            if self.read_only and not self._is_memory:
                disk_conn = self._open_ephemeral_ro_conn()
                if disk_conn is not None:
                    try:
                        cursor = (
                            disk_conn.execute(sql, list(params))
                            if params is not None
                            else disk_conn.execute(sql)
                        )
                        row = cursor.fetchone()
                        return row[0] if row else None
                    finally:
                        disk_conn.close()
            cursor = self._conn.execute(sql, list(params)) if params is not None else self._conn.execute(sql)
            row = cursor.fetchone()
            return row[0] if row else None

    def export_month_parquet(self, table: str, month_ym: str) -> Path | None:
        """Atomically export one YYYY-MM partition of `table` to `parquet_dir/{table}/{YYYY-MM}.parquet`."""
        if self.read_only:
            raise RuntimeError("UsDuckDBClient is open in read-only mode")
        tbl = _validate_us_olap_table(table)
        ym = _validate_month_ym(month_ym)

        with self._lock:
            row_count = int(
                self.fetch_scalar(
                    f"SELECT COUNT(*) FROM {tbl} WHERE strftime(trade_date, '%Y-%m') = ?",
                    [ym],
                )
                or 0
            )
            if row_count == 0:
                return None

            table_dir = self.parquet_dir / tbl
            table_dir.mkdir(parents=True, exist_ok=True)
            target = table_dir / f"{ym}.parquet"
            tmp_path = table_dir / f".{ym}.{uuid.uuid4().hex[:8]}.parquet.tmp"
            escaped_tmp = tmp_path.as_posix().replace("'", "''")
            try:
                self._conn.execute(
                    f"COPY (SELECT * FROM {tbl} WHERE strftime(trade_date, '%Y-%m') = '{ym}') "
                    f"TO '{escaped_tmp}' (FORMAT PARQUET, COMPRESSION ZSTD)"
                )
                os.replace(tmp_path, target)
            except Exception:
                if tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
                raise
            return target

    def read_parquet_table(
        self,
        table: str,
        *,
        month_ym: str | None = None,
        where_sql: str = "",
        params: Sequence[Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Read rows from monthly Parquet partitions for `table` via DuckDB native Parquet reader."""
        tbl = _validate_us_olap_table(table)
        table_dir = self.parquet_dir / tbl
        if not table_dir.is_dir():
            return []

        if month_ym is not None:
            ym = _validate_month_ym(month_ym)
            target = table_dir / f"{ym}.parquet"
            if not target.is_file():
                return []
            source_arg = str(target)
        else:
            if not any(table_dir.glob("*.parquet")):
                return []
            source_arg = str(table_dir / "*.parquet")

        sql = "SELECT * FROM read_parquet(?)"
        bind_params: list[Any] = [source_arg]
        if where_sql.strip():
            sql += f" WHERE {where_sql}"
            if params:
                bind_params.extend(params)

        _validate_readonly_sql(sql)
        mem_conn = duckdb.connect(":memory:")
        try:
            cursor = mem_conn.execute(sql, bind_params)
            cols = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchall()
            return [dict(zip(cols, row, strict=False)) for row in rows]
        finally:
            mem_conn.close()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


_us_db_instance: UsDuckDBClient | None = None
_us_db_lock = threading.Lock()


def _build_us_duckdb_client(settings: Settings) -> UsDuckDBClient:
    return UsDuckDBClient(
        db_path=settings.resolved_us_duckdb_path(),
        parquet_dir=settings.resolved_us_parquet_dir(),
        read_only=settings.us_duckdb_read_only,
    )


def get_us_duckdb(settings: Settings | None = None) -> UsDuckDBClient:
    """Return the process-wide US DuckDB/Parquet client singleton."""
    global _us_db_instance
    if _us_db_instance is None:
        with _us_db_lock:
            if _us_db_instance is None:
                _us_db_instance = _build_us_duckdb_client(settings or get_settings())
    return _us_db_instance


def init_us_duckdb_for_settings(settings: Settings) -> UsDuckDBClient:
    global _us_db_instance
    if _us_db_instance is None:
        with _us_db_lock:
            if _us_db_instance is None:
                _us_db_instance = _build_us_duckdb_client(settings)
    return _us_db_instance


def reset_us_duckdb_singleton(new_db: UsDuckDBClient | None = None) -> None:
    """Replace or close global US DuckDB singleton (used in lifespan shutdown and tests)."""
    global _us_db_instance
    with _us_db_lock:
        if _us_db_instance is not None and _us_db_instance is not new_db:
            try:
                _us_db_instance.close()
            except Exception:
                pass
        _us_db_instance = new_db
