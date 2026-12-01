"""PostgreSQL OLTP Store & Dual-Layer OLTP/OLAP Storage Router.

Commercial Layered Storage Architecture (ADR-001):
- Multi-user transactional tables (OLTP_TABLES) route to PostgreSQL via SQLAlchemy 2.0 pool
  whenever `DATABASE_URL` is configured, eliminating DuckDB file-lock contention across workers.
- Analytical full-market snapshot/K-line/backtest tables (OLAP) remain on DuckDB/Parquet.
- Local dev & offline pytest continue working zero-config on DuckDB when `DATABASE_URL` is unset.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

OLTP_TABLES: frozenset[str] = frozenset(
    {
        "users",
        "refresh_tokens",
        "user_risk_book",
        "user_watchlists",
        "monitor_rules",
        "agent_messages",
        "user_research_pool",
        "user_battle_plan_meta",
        "intel_clips",
        "intel_clip_mentions",
        "strategy_versions",
        "strategy_evolution_proposals",
        "sync_job_runs",
    }
)

_TABLE_REF_RE = re.compile(
    r"\b(?:FROM|JOIN|INTO|UPDATE)\s+([a-zA-Z_][a-zA-Z0-9_]*)",
    re.IGNORECASE,
)

# Primary keys used to rewrite DuckDB `INSERT OR REPLACE INTO tbl (...) VALUES (...)` for PostgreSQL
_OLTP_CONFLICT_KEYS: dict[str, tuple[str, ...]] = {
    "users": ("user_id",),
    "refresh_tokens": ("token_id",),
    "user_risk_book": ("user_id",),
    "user_watchlists": ("user_id", "symbol"),
    "monitor_rules": ("rule_id",),
    "agent_messages": ("msg_id",),
    "user_research_pool": ("pool_id",),
    "user_battle_plan_meta": ("user_id", "symbol"),
    "intel_clips": ("clip_id",),
    "intel_clip_mentions": ("mention_id",),
    "strategy_versions": ("version_id",),
    "strategy_evolution_proposals": ("proposal_id",),
    "sync_job_runs": ("job_id",),
}

_INSERT_OR_REPLACE_RE = re.compile(
    r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(([^)]+)\)\s*VALUES\s*\((.+)\)\s*;?\s*$",
    re.IGNORECASE | re.DOTALL,
)
_INSERT_OR_IGNORE_RE = re.compile(
    r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+(.+?)\s*;?\s*$",
    re.IGNORECASE | re.DOTALL,
)


def extract_referenced_tables(sql: str) -> set[str]:
    return {m.group(1).lower() for m in _TABLE_REF_RE.finditer(sql)}


def classify_sql_layer(sql: str) -> str:
    """Classify a SQL statement as 'oltp', 'olap', or 'hybrid' based on referenced tables."""
    tables = extract_referenced_tables(sql)
    if not tables:
        return "olap"
    oltp_hits = tables & OLTP_TABLES
    olap_hits = tables - OLTP_TABLES
    if oltp_hits and not olap_hits:
        return "oltp"
    if olap_hits and not oltp_hits:
        return "olap"
    return "hybrid"


def translate_duckdb_sql_to_postgres(
    sql: str,
    params: Sequence[Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Translate positional `?` placeholders and DuckDB upsert idioms into PostgreSQL SQL."""
    rewritten = sql.strip()

    m_rep = _INSERT_OR_REPLACE_RE.match(rewritten)
    if m_rep:
        tbl = m_rep.group(1).lower()
        cols = [c.strip() for c in m_rep.group(2).split(",")]
        vals = m_rep.group(3).strip()
        pk_cols = _OLTP_CONFLICT_KEYS.get(tbl)
        if pk_cols:
            update_cols = [c for c in cols if c.lower() not in pk_cols]
            conflict_target = ", ".join(pk_cols)
            if update_cols:
                set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in update_cols)
                rewritten = (
                    f"INSERT INTO {tbl} ({', '.join(cols)}) VALUES ({vals}) "
                    f"ON CONFLICT ({conflict_target}) DO UPDATE SET {set_clause}"
                )
            else:
                rewritten = (
                    f"INSERT INTO {tbl} ({', '.join(cols)}) VALUES ({vals}) "
                    f"ON CONFLICT ({conflict_target}) DO NOTHING"
                )
    else:
        m_ign = _INSERT_OR_IGNORE_RE.match(rewritten)
        if m_ign:
            rewritten = f"INSERT INTO {m_ign.group(1)} ON CONFLICT DO NOTHING"

    if not params:
        return rewritten, {}

    out_parts: list[str] = []
    bind_map: dict[str, Any] = {}
    p_idx = 0
    in_single = False
    for ch in rewritten:
        if ch == "'":
            in_single = not in_single
            out_parts.append(ch)
        elif ch == "?" and not in_single and p_idx < len(params):
            key = f"p{p_idx}"
            out_parts.append(f":{key}")
            bind_map[key] = params[p_idx]
            p_idx += 1
        else:
            out_parts.append(ch)
    return "".join(out_parts), bind_map


class PostgresOLTPStore:
    """Thread-safe SQLAlchemy 2.0 PostgreSQL pool for commercial multi-user OLTP tables."""

    def __init__(self, database_url: str, *, engine: Engine | None = None) -> None:
        self.database_url = database_url
        self._engine = engine or create_engine(
            database_url,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=20,
            future=True,
        )

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> None:
        pg_sql, binds = translate_duckdb_sql_to_postgres(sql, params)
        with self._engine.begin() as conn:
            conn.execute(text(pg_sql), binds)

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        if not rows:
            return
        with self._engine.begin() as conn:
            for row in rows:
                pg_sql, binds = translate_duckdb_sql_to_postgres(sql, row)
                conn.execute(text(pg_sql), binds)

    def fetchall_dicts(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        pg_sql, binds = translate_duckdb_sql_to_postgres(sql, params)
        with self._engine.connect() as conn:
            result = conn.execute(text(pg_sql), binds)
            return [dict(r._mapping) for r in result.fetchall()]

    def fetchone_dict(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        rows = self.fetchall_dicts(sql, params)
        return rows[0] if rows else None

    def fetch_scalar(self, sql: str, params: Sequence[Any] | None = None) -> Any:
        pg_sql, binds = translate_duckdb_sql_to_postgres(sql, params)
        with self._engine.connect() as conn:
            result = conn.execute(text(pg_sql), binds)
            return result.scalar()

    def close(self) -> None:
        self._engine.dispose()


class DualLayerStorageClient:
    """Drop-in DuckDBClient-compatible facade routing OLTP -> PostgreSQL and OLAP -> DuckDB."""

    def __init__(self, olap_db: Any, oltp_store: PostgresOLTPStore) -> None:
        self.olap = olap_db
        self.oltp = oltp_store
        self.db_path = getattr(olap_db, "db_path", None)

    def _target(self, sql: str) -> Any:
        return self.oltp if classify_sql_layer(sql) == "oltp" else self.olap

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> None:
        self._target(sql).execute(sql, params)

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        self._target(sql).executemany(sql, rows)

    def fetchall_dicts(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        return self._target(sql).fetchall_dicts(sql, params)

    def fetchone_dict(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        return self._target(sql).fetchone_dict(sql, params)

    def fetch_scalar(self, sql: str, params: Sequence[Any] | None = None) -> Any:
        return self._target(sql).fetch_scalar(sql, params)

    def close(self) -> None:
        try:
            self.oltp.close()
        finally:
            self.olap.close()
