"""Thread-safe DuckDB OLAP client + optional PostgreSQL OLTP Dual-Layer Storage Router."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb

from app.config import Settings, get_settings
from app.infra.oltp_store import DualLayerStorageClient, PostgresOLTPStore


class DuckDBClient:
    """Singleton-friendly thread-safe DuckDB wrapper for PGC-AI (supports read-only OLAP replicas)."""

    def __init__(
        self,
        db_path: str | Path,
        schema_sql_path: str | Path,
        *,
        read_only: bool = False,
    ) -> None:
        self.db_path = Path(db_path)
        self.read_only = read_only
        if str(db_path) != ":memory:" and not read_only:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.schema_sql_path = Path(schema_sql_path)
        self._lock = threading.RLock()
        self._conn = duckdb.connect(str(db_path), read_only=read_only)
        if not read_only:
            self.init_schema()

    def init_schema(self) -> None:
        """Execute sql/schema.sql idempotently."""
        if self.read_only:
            return
        if not self.schema_sql_path.is_file():
            raise FileNotFoundError(f"Schema SQL not found: {self.schema_sql_path}")
        ddl = self.schema_sql_path.read_text(encoding="utf-8")
        with self._lock:
            self._conn.execute(ddl)
            self._migrate_legacy_user_watchlists_pk()

    def _migrate_legacy_user_watchlists_pk(self) -> None:
        """Migrate legacy 0001 DuckDB user_watchlists PK (user_id, symbol) -> (user_id, market, symbol)."""
        if self.read_only:
            return
        row = self._conn.execute(
            "SELECT constraint_column_names FROM duckdb_constraints() "
            "WHERE table_name = 'user_watchlists' AND constraint_type = 'PRIMARY KEY'"
        ).fetchone()
        if row is None:
            return
        pk_cols = [str(col) for col in (row[0] or ())]
        if "market" in pk_cols and pk_cols == ["user_id", "market", "symbol"]:
            return

        self._conn.execute("BEGIN TRANSACTION")
        try:
            self._conn.execute("DROP TABLE IF EXISTS user_watchlists__migrating")
            self._conn.execute(
                """
                CREATE TABLE user_watchlists__migrating (
                    user_id VARCHAR(36) NOT NULL,
                    market VARCHAR(8) NOT NULL DEFAULT 'CN_A',
                    asset_class VARCHAR(16) NOT NULL DEFAULT 'EQUITY',
                    symbol VARCHAR(32) NOT NULL,
                    group_name VARCHAR(32) DEFAULT '默认自选',
                    sort_order INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, market, symbol)
                )
                """
            )
            self._conn.execute(
                """
                INSERT INTO user_watchlists__migrating (
                    user_id, market, asset_class, symbol, group_name, sort_order, created_at
                )
                SELECT
                    user_id,
                    COALESCE(NULLIF(TRIM(market), ''), 'CN_A'),
                    COALESCE(NULLIF(TRIM(asset_class), ''), 'EQUITY'),
                    symbol,
                    COALESCE(group_name, '默认自选'),
                    COALESCE(sort_order, 0),
                    COALESCE(created_at, CURRENT_TIMESTAMP)
                FROM user_watchlists
                """
            )
            self._conn.execute("DROP TABLE user_watchlists")
            self._conn.execute("ALTER TABLE user_watchlists__migrating RENAME TO user_watchlists")
            self._conn.execute("COMMIT")
        except Exception:
            self._conn.execute("ROLLBACK")
            raise

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> None:
        with self._lock:
            if params is not None:
                self._conn.execute(sql, list(params))
            else:
                self._conn.execute(sql)

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        if not rows:
            return
        with self._lock:
            self._conn.executemany(sql, [list(r) for r in rows])

    def fetchall_dicts(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        with self._lock:
            cursor = self._conn.execute(sql, list(params)) if params is not None else self._conn.execute(sql)
            cols = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchall()
            return [dict(zip(cols, row, strict=False)) for row in rows]

    def fetchone_dict(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        rows = self.fetchall_dicts(sql, params)
        return rows[0] if rows else None

    def fetch_scalar(self, sql: str, params: Sequence[Any] | None = None) -> Any:
        with self._lock:
            cursor = self._conn.execute(sql, list(params)) if params is not None else self._conn.execute(sql)
            row = cursor.fetchone()
            return row[0] if row else None

    def execute_returning_dicts(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        with self._lock:
            cursor = self._conn.execute(sql, list(params)) if params is not None else self._conn.execute(sql)
            cols = [desc[0] for desc in cursor.description] if cursor.description else []
            rows = cursor.fetchall()
            return [dict(zip(cols, row, strict=False)) for row in rows]

    def execute_returning_one(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        rows = self.execute_returning_dicts(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        with self._lock:
            self._conn.close()


_db_instance: Any = None
_db_lock = threading.Lock()


def _build_storage_client(settings: Settings) -> Any:
    olap = DuckDBClient(
        db_path=settings.resolved_duckdb_path(),
        schema_sql_path=settings.schema_sql_path,
        read_only=settings.duckdb_read_only,
    )
    if settings.database_url.strip():
        oltp = PostgresOLTPStore(settings.database_url.strip())
        return DualLayerStorageClient(olap_db=olap, oltp_store=oltp)
    return olap


def get_db() -> DuckDBClient:
    """FastAPI dependency returning the process-wide storage client (DuckDB or PG+DuckDB DualLayer)."""
    global _db_instance
    if _db_instance is None:
        with _db_lock:
            if _db_instance is None:
                _db_instance = _build_storage_client(get_settings())
    return _db_instance


def init_db_for_settings(settings: Settings) -> DuckDBClient:
    global _db_instance
    if _db_instance is None:
        with _db_lock:
            if _db_instance is None:
                _db_instance = _build_storage_client(settings)
    return _db_instance


def reset_db_singleton(new_db: Any = None) -> None:
    """Replace or reset global DB singleton (used in tests)."""
    global _db_instance
    with _db_lock:
        if _db_instance is not None and _db_instance is not new_db:
            try:
                _db_instance.close()
            except Exception:
                pass
        _db_instance = new_db
