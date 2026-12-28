"""Thread-safe DuckDB OLAP client + optional PostgreSQL OLTP Dual-Layer Storage Router."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import duckdb

from app.config import Settings, get_settings
from app.infra.oltp_store import DualLayerStorageClient, PostgresOLTPStore
from app.storage.snapshot_generation import PublicationState, PublicationTracking

logger = logging.getLogger("pgc_ai.duckdb_client")
_RO_STAT_POLL_SECONDS = 1.0
_DUCKDB_MEM_LIMIT_RE = re.compile(r"^\d+(?:\.\d+)?\s*(?:B|KB|MB|GB|TB|KiB|MiB|GiB|TiB)$", re.IGNORECASE)


def _normalize_memory_limit(raw: str | None) -> str:
    val = (raw or os.getenv("DUCKDB_MEMORY_LIMIT") or "512MB").strip()
    if _DUCKDB_MEM_LIMIT_RE.match(val):
        return val
    return "512MB"


def _normalize_threads(raw: int | None) -> int:
    if raw is not None:
        return max(1, min(16, int(raw)))
    try:
        return max(1, min(16, int(os.getenv("DUCKDB_THREADS") or "2")))
    except ValueError:
        return 2


def configure_duckdb_connection(
    conn: duckdb.DuckDBPyConnection,
    *,
    memory_limit: str | None = None,
    threads: int | None = None,
) -> duckdb.DuckDBPyConnection:
    """Apply explicit DuckDB memory_limit and thread caps so Docker containers never OOM."""
    lim = _normalize_memory_limit(memory_limit)
    th = _normalize_threads(threads)
    try:
        conn.execute(f"SET memory_limit = '{lim}'")
        conn.execute(f"SET threads = {th}")
    except Exception as exc:
        logger.debug("DuckDB resource limit setup skipped: %s", exc)
    return conn


class DuckDBClient(PublicationTracking):
    """Singleton-friendly thread-safe DuckDB wrapper for PGC-AI (supports auto-reloading read-only snapshots)."""

    def __init__(
        self,
        db_path: str | Path,
        schema_sql_path: str | Path,
        *,
        read_only: bool = False,
        memory_limit: str | None = None,
        threads: int | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.read_only = read_only
        self._memory_limit = _normalize_memory_limit(memory_limit)
        self._threads = _normalize_threads(threads)
        self._is_memory = str(db_path) == ":memory:"
        if not self._is_memory and not read_only:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.schema_sql_path = Path(schema_sql_path)
        self._lock = threading.RLock()
        self._snapshot_sig: tuple[int, int, int] | None = None
        self._last_stat_check: float = 0.0
        self._write_gen = 0
        self._publication = PublicationState(self._lock)
        self._closed = False
        self._active_readers: dict[duckdb.DuckDBPyConnection, int] = {}
        self._slots: dict[duckdb.DuckDBPyConnection, int] = {}
        self.on_snapshot_reload: Callable[[], None] | None = None
        self._is_memory_placeholder = False

        if self._is_memory:
            self._conn = configure_duckdb_connection(
                duckdb.connect(":memory:"),
                memory_limit=self._memory_limit,
                threads=self._threads,
            )
            if not read_only:
                self.init_schema()
        elif read_only:
            self._conn = self._open_ro_or_placeholder()
        else:
            self._conn = configure_duckdb_connection(
                duckdb.connect(str(self.db_path), read_only=False),
                memory_limit=self._memory_limit,
                threads=self._threads,
            )
            self.init_schema()

    def _current_snapshot_sig(self) -> tuple[int, int, int] | None:
        if self._is_memory or not self.db_path.is_file():
            return None
        try:
            st = self.db_path.stat()
            return (st.st_ino, st.st_mtime_ns, st.st_size) if st.st_size > 0 else None
        except OSError:
            return None

    def _build_memory_placeholder(self) -> duckdb.DuckDBPyConnection:
        mem = duckdb.connect(":memory:")
        if self.schema_sql_path.is_file():
            mem.execute(self.schema_sql_path.read_text(encoding="utf-8"))
        self._is_memory_placeholder = True
        self._snapshot_sig = None
        return mem

    def _open_ro_or_placeholder(self) -> duckdb.DuckDBPyConnection:
        sig = self._current_snapshot_sig()
        wal_path = Path(f"{self.db_path}.wal")
        if sig is not None and not (wal_path.exists() and wal_path.stat().st_size > 0):
            try:
                conn = configure_duckdb_connection(
                    duckdb.connect(str(self.db_path), read_only=True),
                    memory_limit=self._memory_limit,
                    threads=self._threads,
                )
                self._snapshot_sig = sig
                self._is_memory_placeholder = False
                return conn
            except (duckdb.Error, OSError) as exc:
                logger.warning("Read-only DuckDB open failed for %s (%s); using empty placeholder.", self.db_path, exc)
        return self._build_memory_placeholder()

    @property
    def snapshot_version(self) -> str:
        with self._lock:
            if not self.read_only or self._is_memory:
                return f"rw:{id(self)}:{self._write_gen}"
            self._reload_locked()
            return f"ro:{self._snapshot_sig}"

    def check_published_snapshot(self, *, force: bool = False) -> None:
        with self._lock:
            self._reload_locked(force=force)

    _maybe_reload_ro = check_published_snapshot

    def _reload_locked(self, *, force: bool = False) -> None:
        if self._closed or not self.read_only or self._is_memory:
            return
        now = time.monotonic()
        if not force and (now - self._last_stat_check) < _RO_STAT_POLL_SECONDS:
            return
        self._last_stat_check = now
        sig = self._current_snapshot_sig()
        if sig is None:
            return
        if not self._is_memory_placeholder and sig == self._snapshot_sig:
            return
        wal_path = Path(f"{self.db_path}.wal")
        try:
            if wal_path.exists() and wal_path.stat().st_size > 0:
                return
        except OSError:
            return
        # DuckDB caches database instances by path, even after os.replace.
        # Give each still-open generation a distinct native URI. Recycle its
        # spelling only after the last reader closes, without linking/copying files.
        slot = next(i for i in range(len(self._slots) + 1) if i not in self._slots.values())
        path = self.db_path.absolute()
        uri = f"duckdb:{path.parent}/{'./' * slot}{path.name}"
        try:
            new = configure_duckdb_connection(
                duckdb.connect(uri, read_only=True), memory_limit=self._memory_limit, threads=self._threads,
            )
        except (duckdb.Error, OSError):
            logger.warning("Cannot open published DuckDB snapshot, keeping the previous generation")
            return
        if self._current_snapshot_sig() != sig:
            new.close()
            return
        old, self._conn = self._conn, new
        self._slots[new] = slot
        self._snapshot_sig, self._is_memory_placeholder = sig, False
        self._retire(old)
        if self.on_snapshot_reload:
            try:
                self.on_snapshot_reload()
            except Exception:
                logger.warning("Snapshot warmup unavailable")

    def _retire(self, conn: duckdb.DuckDBPyConnection) -> None:
        if conn not in self._active_readers:
            self._slots.pop(conn, None)
            conn.close()

    @contextmanager
    def _reader(self) -> Iterator[duckdb.DuckDBPyConnection]:
        with self._lock:
            if self._closed:
                raise duckdb.ConnectionException("Connection already closed")
            if not self.read_only or self._is_memory:
                yield self._conn
                return
            self._reload_locked()
            conn = self._conn
            cursor = conn.cursor()
            self._active_readers[conn] = self._active_readers.get(conn, 0) + 1
        try:
            yield cursor
        finally:
            try:
                cursor.close()
            finally:
                with self._lock:
                    self._active_readers[conn] -= 1
                    if not self._active_readers[conn]:
                        del self._active_readers[conn]
                        if conn is not self._conn or self._closed:
                            self._retire(conn)

    def init_schema(self) -> None:
        """Execute sql/schema.sql idempotently."""
        if self.read_only:
            return
        if not self.schema_sql_path.is_file():
            raise FileNotFoundError(f"Schema SQL not found: {self.schema_sql_path}")
        ddl = self.schema_sql_path.read_text(encoding="utf-8")
        with self._lock:
            self._publication.record(["schema:initialize"])
            self._conn.execute(ddl)
            self._migrate_legacy_user_watchlists_pk()
            self._migrate_ai_usage_events_metering_cols()
            self._migrate_research_pool_lifecycle_cols()
            self._migrate_adr007_dual_engine_cols()

    def _migrate_adr007_dual_engine_cols(self) -> None:
        """Idempotently add ADR-007 QFQ, complete valuation, horizon & dual-track columns on existing DuckDB files."""
        if self.read_only:
            return
        stmts = (
            "ALTER TABLE screener_daily_snapshot ADD COLUMN IF NOT EXISTS adj_factor DOUBLE DEFAULT 1.0",
            "ALTER TABLE daily_valuation ADD COLUMN IF NOT EXISTS total_mv_yi DOUBLE DEFAULT 0.0",
            "ALTER TABLE daily_valuation ADD COLUMN IF NOT EXISTS pe_ttm DOUBLE DEFAULT 0.0",
            "ALTER TABLE daily_valuation ADD COLUMN IF NOT EXISTS pb DOUBLE DEFAULT 0.0",
            "ALTER TABLE daily_valuation ADD COLUMN IF NOT EXISTS ps_ttm DOUBLE DEFAULT 0.0",
            "ALTER TABLE daily_valuation ADD COLUMN IF NOT EXISTS dv_ratio DOUBLE DEFAULT 0.0",
            "ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS t10_max_pct DOUBLE",
            "ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS t10_close_pct DOUBLE",
            "ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS t20_max_pct DOUBLE",
            "ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS t20_close_pct DOUBLE",
            "ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS max_dd_20d_pct DOUBLE",
            "ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS split_trail_ret_pct DOUBLE",
            "ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS exit_reason VARCHAR(32) DEFAULT ''",
            "ALTER TABLE strategy_versions ADD COLUMN IF NOT EXISTS strategy_track VARCHAR(16) DEFAULT 'SHORT_TERM'",
            "ALTER TABLE strategy_evolution_proposals ADD COLUMN IF NOT EXISTS strategy_track VARCHAR(16) DEFAULT 'SHORT_TERM'",
            "ALTER TABLE strategy_evolution_proposals ADD COLUMN IF NOT EXISTS eval_horizon VARCHAR(16) DEFAULT 'T1_T3'",
        )
        for stmt in stmts:
            try:
                self._conn.execute(stmt)
            except Exception as exc:
                logger.warning("DuckDB ADR-007 column migration skipped (%s): %s", stmt, exc)

    def _migrate_ai_usage_events_metering_cols(self) -> None:
        """Idempotently add token, credits & cost metering columns to existing DuckDB databases."""
        if self.read_only:
            return
        stmts = (
            "ALTER TABLE ai_usage_events ADD COLUMN IF NOT EXISTS prompt_tokens INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE ai_usage_events ADD COLUMN IF NOT EXISTS completion_tokens INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE ai_usage_events ADD COLUMN IF NOT EXISTS total_tokens INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE ai_usage_events ADD COLUMN IF NOT EXISTS credits_charged INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE ai_usage_events ADD COLUMN IF NOT EXISTS est_cost_cny DOUBLE PRECISION NOT NULL DEFAULT 0.0",
        )
        for stmt in stmts:
            try:
                self._conn.execute(stmt)
            except Exception:
                pass

    def _migrate_research_pool_lifecycle_cols(self) -> None:
        """Idempotently add V3 buy-point & defense lifecycle columns to existing DuckDB databases."""
        if self.read_only:
            return
        # DuckDB rejects NOT NULL on ALTER TABLE ADD COLUMN; use DEFAULT without NOT NULL
        stmts = (
            "ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS lifecycle_stage VARCHAR(16) DEFAULT 'WATCHING'",
            "ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS entry_mode VARCHAR(24) DEFAULT 'RIGHT_DIP'",
            "ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS entry_price DOUBLE PRECISION",
            "ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS entry_date DATE",
            "ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS tp1_price DOUBLE PRECISION DEFAULT 0.0",
            "ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS trailing_stop DOUBLE PRECISION DEFAULT 0.0",
            "ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS watch_days INTEGER DEFAULT 0",
            "ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS exit_reason VARCHAR(128) DEFAULT ''",
            "ALTER TABLE user_research_pool ADD COLUMN IF NOT EXISTS stage_updated_at TIMESTAMP",
        )
        for stmt in stmts:
            try:
                self._conn.execute(stmt)
            except Exception as exc:
                logger.warning("DuckDB user_research_pool column migration skipped (%s): %s", stmt, exc)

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

        existing_cols = {
            str(r[1]).lower()
            for r in self._conn.execute("PRAGMA table_info('user_watchlists')").fetchall()
        }
        origin_expr = "COALESCE(origin_type, 'MANUAL')" if "origin_type" in existing_cols else "'MANUAL'"
        pick_expr = "agent_pick_id" if "agent_pick_id" in existing_cols else "NULL"
        date_expr = "added_trade_date" if "added_trade_date" in existing_cols else "NULL"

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
                    origin_type VARCHAR(16) DEFAULT 'MANUAL',
                    agent_pick_id VARCHAR(36),
                    added_trade_date DATE,
                    PRIMARY KEY (user_id, market, symbol)
                )
                """
            )
            self._conn.execute(
                f"""
                INSERT INTO user_watchlists__migrating (
                    user_id, market, asset_class, symbol, group_name, sort_order, created_at,
                    origin_type, agent_pick_id, added_trade_date
                )
                SELECT
                    user_id,
                    COALESCE(NULLIF(TRIM(market), ''), 'CN_A'),
                    COALESCE(NULLIF(TRIM(asset_class), ''), 'EQUITY'),
                    symbol,
                    COALESCE(group_name, '默认自选'),
                    COALESCE(sort_order, 0),
                    COALESCE(created_at, CURRENT_TIMESTAMP),
                    {origin_expr},
                    {pick_expr},
                    {date_expr}
                FROM user_watchlists
                """
            )
            self._conn.execute("DROP TABLE user_watchlists")
            self._conn.execute("ALTER TABLE user_watchlists__migrating RENAME TO user_watchlists")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_user_watchlists_origin "
                "ON user_watchlists (user_id, origin_type, group_name)"
            )
            self._conn.execute("COMMIT")
        except Exception:
            self._conn.execute("ROLLBACK")
            raise

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> None:
        with self._lock:
            self._reload_locked()
            self._publication.run(self._conn, sql, list(params) if params is not None else None)
            self._write_gen += 1

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        if not rows:
            return
        with self._lock:
            self._reload_locked()
            try:
                self._publication.run(self._conn, sql, [list(r) for r in rows], many=True)
            finally:
                self._write_gen += 1

    def fetchall_dicts(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        with self._reader() as conn:
            cursor = self._query(conn, sql, params)
            cols = [desc[0] for desc in cursor.description or ()]
            return [dict(zip(cols, row, strict=False)) for row in cursor.fetchall()]

    def fetch_legacy_rows(self, version, missing_table, sql, params):
        """Confirm absence and read legacy rows on the same borrowed file generation."""
        with self._reader() as conn:
            if self.snapshot_version != version or conn.execute(
                "SELECT 1 FROM information_schema.tables WHERE lower(table_name)=?", [missing_table]
            ).fetchone():
                return []
            cursor = self._query(conn, sql, params)
            cols, rows = [d[0] for d in cursor.description], cursor.fetchall()
            return [dict(zip(cols, row, strict=True)) for row in rows] if self.snapshot_version == version else []

    def fetchall_tuples(self, sql: str, params: Sequence[Any] | None = None) -> list[tuple[Any, ...]]:
        with self._reader() as conn:
            cursor = self._query(conn, sql, params)
            return list(cursor.fetchall())

    def fetchone_dict(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        rows = self.fetchall_dicts(sql, params)
        return rows[0] if rows else None

    def fetch_scalar(self, sql: str, params: Sequence[Any] | None = None) -> Any:
        with self._reader() as conn:
            cursor = self._query(conn, sql, params)
            row = cursor.fetchone()
            return row[0] if row else None

    def execute_returning_dicts(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        with self._lock:
            self._reload_locked()
            cursor = self._query(self._conn, sql, params)
            self._write_gen += 1
            cols = [desc[0] for desc in cursor.description or ()]
            return [dict(zip(cols, row, strict=False)) for row in cursor.fetchall()]

    def execute_returning_one(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        rows = self.execute_returning_dicts(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._publication.pending is not None:
                self._publication.record(["rollback"])
            self._retire(self._conn)


_db_instance: Any = None
_db_lock = threading.Lock()


def _build_storage_client(settings: Settings) -> Any:
    olap = DuckDBClient(
        db_path=settings.resolved_duckdb_path(),
        schema_sql_path=settings.schema_sql_path,
        read_only=settings.duckdb_read_only,
        memory_limit=settings.duckdb_memory_limit,
        threads=settings.duckdb_threads,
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
