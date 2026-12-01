"""Thread-safe DuckDB client with automatic schema initialization."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb

from app.config import Settings, get_settings


class DuckDBClient:
    """Singleton-friendly thread-safe DuckDB wrapper for PGC-AI."""

    def __init__(self, db_path: str | Path, schema_sql_path: str | Path) -> None:
        self.db_path = Path(db_path)
        if str(db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.schema_sql_path = Path(schema_sql_path)
        self._lock = threading.RLock()
        self._conn = duckdb.connect(str(db_path))
        self.init_schema()

    def init_schema(self) -> None:
        """Execute sql/schema.sql idempotently."""
        if not self.schema_sql_path.is_file():
            raise FileNotFoundError(f"Schema SQL not found: {self.schema_sql_path}")
        ddl = self.schema_sql_path.read_text(encoding="utf-8")
        with self._lock:
            self._conn.execute(ddl)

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

    def close(self) -> None:
        with self._lock:
            self._conn.close()


_db_instance: DuckDBClient | None = None
_db_lock = threading.Lock()


def get_db() -> DuckDBClient:
    """FastAPI dependency returning the process-wide DuckDBClient (zero query/body args)."""
    global _db_instance
    if _db_instance is None:
        with _db_lock:
            if _db_instance is None:
                cfg = get_settings()
                _db_instance = DuckDBClient(
                    db_path=cfg.resolved_duckdb_path(),
                    schema_sql_path=cfg.schema_sql_path,
                )
    return _db_instance


def init_db_for_settings(settings: Settings) -> DuckDBClient:
    global _db_instance
    if _db_instance is None:
        with _db_lock:
            if _db_instance is None:
                _db_instance = DuckDBClient(
                    db_path=settings.resolved_duckdb_path(),
                    schema_sql_path=settings.schema_sql_path,
                )
    return _db_instance


def reset_db_singleton(new_db: DuckDBClient | None = None) -> None:
    """Replace or reset global DB singleton (used in tests)."""
    global _db_instance
    with _db_lock:
        if _db_instance is not None and _db_instance is not new_db:
            try:
                _db_instance.close()
            except Exception:
                pass
        _db_instance = new_db
