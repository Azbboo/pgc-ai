"""PostgreSQL OLTP Store & Dual-Layer OLTP/OLAP Storage Router.

Commercial Layered Storage Architecture (ADR-001):
- Multi-user transactional tables (OLTP_TABLES) route to PostgreSQL via SQLAlchemy 2.0 pool
  whenever `DATABASE_URL` is configured, eliminating DuckDB file-lock contention across workers.
- Analytical full-market snapshot/K-line/backtest tables (OLAP) remain on DuckDB/Parquet.
- Local dev & offline pytest continue working zero-config on DuckDB when `DATABASE_URL` is unset.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, nullcontext
from copy import copy
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

OLTP_TABLES: frozenset[str] = frozenset(
    {
        "users",
        "refresh_tokens",
        "user_risk_book",
        "user_trade_journal",
        "user_plan_versions",
        "user_alert_history",
        "user_alert_actions",
        "user_alert_preferences",
        "admin_research_assessments",
        "admin_metric_exclusions",
        "user_plan_measures",
        "admin_quality_runs",
        "admin_quality_cases",
        "user_research_access",
        "user_market_studies",
        "user_capital_events",
        "user_us_journal",
        "user_us_position_receipts",
        "user_research_jobs",
        "user_research_actions",
        "user_research_reports",
        "user_research_billing",
        "user_research_materials",
        "user_method_versions",
        "user_research_memories",
        "user_issued_memory_keys",
        "user_thesis_versions",
        "user_research_preferences",
        "user_strategy_experiments",
        "user_screen_preferences",
        "user_sector_reviews",
        "intel_release_times",
        "user_discovery_decisions",
        "user_workspace_profiles",
        "user_research_notes",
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
        "us_universe_symbols",
        "us_option_strategies",
        "us_option_positions",
        "login_events",
        "audit_logs",
        "membership_plans",
        "user_memberships",
        "membership_ledger",
        "redemption_codes",
        "user_quota_overrides",
        "announcements",
        "announcement_reads",
        "barrage_messages",
        "barrage_reactions",
        "barrage_mutes",
        "platform_settings",
        "ai_usage_events",
        "intel_raw_items",
        "intel_agent_catalysts",
        "intel_agent_picks",
        "user_trading_profiles",
        "user_advisor_profile_versions",
        "user_agent_sync_log",
        "agent_daily_briefs",
        "daily_focus_ai_runs", "daily_focus_ai_verdicts",
        "agent_sessions",
        "agent_runs",
        "agent_proposals",
        "agent_decision_ledger",
        "agent_episodic_memories",
        "kol_authors",
        "stock_kol_reviews",
        "kol_scorecards",
        "lhb_seat_aliases",
        "user_intel_follows",
        "auction_candidates_daily",
        "auction_ai_score_traces",
        "auction_ai_outcomes",
        "auction_calibration_bands",
    }
)

# Only writes to shared/public OLTP metadata may alter process-local public market caches.
# Per-user/auth/audit/preference writes must never evict warm public market snapshots.
PUBLIC_CACHE_OLTP_TABLES: frozenset[str] = frozenset(
    {
        "lhb_seat_aliases",
        "strategy_versions",
        "strategy_evolution_proposals",
        "admin_metric_exclusions",
        "platform_settings",
        "sync_job_runs",
        "intel_raw_items",
        "intel_release_times",
        "intel_agent_catalysts",
        "intel_agent_picks",
        "agent_daily_briefs",
        "daily_focus_ai_runs", "daily_focus_ai_verdicts",
        "agent_episodic_memories",
        "kol_authors",
        "stock_kol_reviews",
        "kol_scorecards",
        "auction_candidates_daily",
        "auction_ai_score_traces",
        "auction_ai_outcomes",
        "auction_calibration_bands",
    }
)

_TABLE_REF_RE = re.compile(
    r"\b(?:FROM|JOIN|INTO|UPDATE)\s+([a-zA-Z_][a-zA-Z0-9_]*)",
    re.IGNORECASE,
)

# Primary keys used to rewrite DuckDB `INSERT OR REPLACE INTO tbl (...) VALUES (...)` for PostgreSQL
_OLTP_CONFLICT_KEYS: dict[str, tuple[str, ...]] = {
    "daily_focus_ai_runs": ("run_id",),
    "daily_focus_ai_verdicts": ("run_id", "symbol"),
    "users": ("user_id",),
    "refresh_tokens": ("token_id",),
    "user_risk_book": ("user_id",),
    "user_trade_journal": ("user_id", "account", "seq"),
    "user_research_notes": ("note_id",),
    "user_plan_versions": ("user_id", "plan_id", "revision"),
    "user_alert_preferences": ("user_id", "market", "revision"),
    "user_alert_history": ("user_id", "market", "event_id"),
    "intel_release_times": ("item_id", "content_hash"),
    "user_discovery_decisions": ("user_id", "market", "event_id", "revision"),
    "user_workspace_profiles": ("user_id", "market", "profile_id", "revision"),
    "user_sector_reviews": ("user_id", "trade_date", "level", "sector_code", "revision"),
    "user_strategy_experiments": ("user_id", "experiment_id", "revision"),
    "user_screen_preferences": ("user_id", "revision"),
    "user_thesis_versions": ("user_id", "note_id", "revision"),
    "user_research_preferences": ("user_id", "revision"),
    "user_research_materials": ("user_id", "material_id", "revision"),
    "user_method_versions": ("user_id", "method_id", "revision"),
    "user_research_memories": ("user_id", "memory_id"),
    "user_research_jobs": ("user_id", "job_id"),
    "user_research_actions": ("user_id", "job_id", "revision"),
    "user_research_reports": ("user_id", "job_id", "revision"),
    "user_research_billing": ("user_id", "job_id", "attempt_id"),
    "user_capital_events": ("user_id", "revision"),
    "user_us_journal": ("user_id", "book_id", "seq"),
    "user_market_studies": ("user_id", "study_id", "revision"),
    "user_research_access": ("user_id", "revision"),
    "admin_quality_runs": ("run_id",),
    "admin_quality_cases": ("case_id",),
    "admin_metric_exclusions": ("user_id",),
    "user_plan_measures": ("user_id", "plan_id", "revision"),
    "admin_research_assessments": ("run_id",),
    "user_advisor_profile_versions": ("user_id", "revision"),
    "user_issued_memory_keys": ("user_id", "memory_id"),
    "user_alert_actions": ("user_id", "market", "action_id"),
    "user_us_position_receipts": ("user_id", "request_id"),
    "user_watchlists": ("user_id", "market", "symbol"),
    "monitor_rules": ("rule_id",),
    "agent_messages": ("msg_id",),
    "user_research_pool": ("pool_id",),
    "user_battle_plan_meta": ("user_id", "symbol"),
    "intel_clips": ("clip_id",),
    "intel_clip_mentions": ("mention_id",),
    "strategy_versions": ("version_id",),
    "strategy_evolution_proposals": ("proposal_id",),
    "sync_job_runs": ("job_id",),
    "us_universe_symbols": ("symbol",),
    "us_option_strategies": ("strategy_id",),
    "us_option_positions": ("position_id",),
    "login_events": ("event_id",),
    "audit_logs": ("log_id",),
    "membership_plans": ("plan_code",),
    "user_memberships": ("user_id",),
    "membership_ledger": ("ledger_id",),
    "redemption_codes": ("code_id",),
    "user_quota_overrides": ("override_id",),
    "announcements": ("announcement_id",),
    "announcement_reads": ("user_id", "announcement_id"),
    "barrage_messages": ("message_id",),
    "barrage_reactions": ("message_id", "user_id"),
    "barrage_mutes": ("user_id",),
    "platform_settings": ("setting_key",),
    "ai_usage_events": ("usage_id",),
    "intel_raw_items": ("item_id",),
    "intel_agent_catalysts": ("catalyst_id",),
    "intel_agent_picks": ("pick_id",),
    "user_trading_profiles": ("user_id",),
    "user_agent_sync_log": ("sync_id",),
    "agent_daily_briefs": ("brief_id",),
    "agent_sessions": ("session_id",),
    "agent_runs": ("run_id",),
    "agent_proposals": ("proposal_id",),
    "agent_decision_ledger": ("decision_id",),
    "agent_episodic_memories": ("memory_id",),
    "kol_authors": ("author_id",),
    "stock_kol_reviews": ("review_id",),
    "kol_scorecards": ("author_id",),
    "lhb_seat_aliases": ("alias_id",),
    "user_intel_follows": ("follow_id",),
    "auction_candidates_daily": ("candidate_id",),
    "auction_ai_score_traces": ("trace_id",),
    "auction_ai_outcomes": ("outcome_id",),
    "auction_calibration_bands": ("calib_id",),
}

_SQL_TOKEN_RE = re.compile(r"""'(?:''|[^'])*'|"(?:""|[^"])*"|--[^\n]*|/\*.*?\*/|\?""", re.S)
_INSERT_OR_REPLACE_RE = re.compile(
    r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(([^)]+)\)\s*VALUES\s*\((.+)\)\s*;?\s*$",
    re.IGNORECASE | re.DOTALL,
)
_INSERT_OR_IGNORE_RE = re.compile(
    r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+(.+?)\s*;?\s*$",
    re.IGNORECASE | re.DOTALL,
)


def extract_referenced_tables(sql: str) -> set[str]:
    # Null-safe comparisons and upsert assignments are not extra table references.
    clean = re.sub(r"'(?:''|[^'])*'|--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S)
    clean = re.sub(r"\bDISTINCT\s+FROM\b|\bDO\s+UPDATE\s+SET\b", " ", clean, flags=re.I)
    # Row lock modifiers such as NOWAIT and SKIP LOCKED are not UPDATE targets.
    clean = re.sub(r"\bFOR\s+(?:NO\s+KEY\s+)?UPDATE\b", " ", clean, flags=re.I)
    aliases = {
        m.group(1).lower()
        for m in re.finditer(
            r"(?:\bWITH\s+(?:RECURSIVE\s+)?|,\s*)([a-z_]\w*)\s+AS\s*\(", clean, re.I
        )
    }
    return {m.group(1).lower() for m in _TABLE_REF_RE.finditer(clean)} - aliases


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

    # SQLAlchemy text() recognizes :names even inside quoted JSON (e.g. '"trig":10').
    # Leave literal question marks alone and escape bind-like colons only in SQL text.
    binds: dict[str, Any] = {}

    def token(match: re.Match[str]) -> str:
        value = match.group()
        if value != "?":
            return re.sub(r"(?<![:\w\\]):(?=\w)", r"\\:", value)
        index = len(binds)
        if not params or index >= len(params):
            return value
        key = f"p{index}"
        binds[key] = params[index]
        # Adjacent PostgreSQL casts otherwise hide the parameter from text().
        return f"(:{key})" if rewritten.startswith("::", match.end()) else f":{key}"

    return _SQL_TOKEN_RE.sub(token, rewritten), binds


class PostgresOLTPStore:
    """Thread-safe SQLAlchemy 2.0 PostgreSQL pool for commercial multi-user OLTP tables."""

    def __init__(self, database_url: str, *, engine: Engine | None = None) -> None:
        self._bound: Connection | None = None
        self.database_url = database_url
        self._engine = engine or create_engine(
            database_url,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=20,
            future=True,
            hide_parameters=True,
        )

    def _connection(self, *, write: bool = False):
        if self._bound is not None:
            return nullcontext(self._bound)
        return self._engine.begin() if write else self._engine.connect()

    @contextmanager
    def oltp_transaction(self) -> Iterator[PostgresOLTPStore]:
        """Yield a scoped view. Never pin a request's transaction on the shared pool."""
        transaction = self._bound.begin_nested() if self._bound is not None else self._engine.begin()
        with transaction as connection:
            view = copy(self)
            view._bound = self._bound if self._bound is not None else connection
            yield view

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> None:
        pg_sql, binds = translate_duckdb_sql_to_postgres(sql, params)
        with self._connection(write=True) as conn:
            conn.execute(text(pg_sql), binds)

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        if not rows:
            return
        with self._connection(write=True) as conn:
            for row in rows:
                pg_sql, binds = translate_duckdb_sql_to_postgres(sql, row)
                conn.execute(text(pg_sql), binds)

    def fetchall_dicts(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        pg_sql, binds = translate_duckdb_sql_to_postgres(sql, params)
        with self._connection() as conn:
            result = conn.execute(text(pg_sql), binds)
            return [dict(r._mapping) for r in result.fetchall()]

    def fetchall_tuples(self, sql: str, params: Sequence[Any] | None = None) -> list[tuple[Any, ...]]:
        pg_sql, binds = translate_duckdb_sql_to_postgres(sql, params)
        with self._connection() as conn:
            result = conn.execute(text(pg_sql), binds)
            return [tuple(r) for r in result.fetchall()]

    def fetchone_dict(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        rows = self.fetchall_dicts(sql, params)
        return rows[0] if rows else None

    def fetch_scalar(self, sql: str, params: Sequence[Any] | None = None) -> Any:
        pg_sql, binds = translate_duckdb_sql_to_postgres(sql, params)
        with self._connection() as conn:
            result = conn.execute(text(pg_sql), binds)
            return result.scalar()

    def execute_returning_dicts(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        pg_sql, binds = translate_duckdb_sql_to_postgres(sql, params)
        with self._connection(write=True) as conn:
            result = conn.execute(text(pg_sql), binds)
            if not result.returns_rows:
                return []
            return [dict(r._mapping) for r in result.fetchall()]

    def execute_returning_one(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        rows = self.execute_returning_dicts(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        self._engine.dispose()


class DualLayerStorageClient:
    """Drop-in DuckDBClient-compatible facade routing OLTP -> PostgreSQL and OLAP -> DuckDB."""

    def __init__(self, olap_db: Any, oltp_store: PostgresOLTPStore) -> None:
        self.olap = olap_db
        self.oltp = oltp_store
        self.db_path = getattr(olap_db, "db_path", None)
        self._generation_lock = threading.Lock()
        self._oltp_write_gen = 0

    @property
    def oltp_write_gen(self) -> int:
        with self._generation_lock:
            return self._oltp_write_gen

    @property
    def snapshot_version(self) -> str:
        return f"{self.olap.snapshot_version}:oltp:{id(self)}:{self.oltp_write_gen}"

    def _written(self, target: Any, sql: str | None = None) -> None:
        if target is not self.oltp:
            return
        if sql is not None and not (extract_referenced_tables(sql) & PUBLIC_CACHE_OLTP_TABLES):
            return
        with self._generation_lock:
            self._oltp_write_gen += 1

    @property
    def read_only(self) -> bool:
        return bool(getattr(self.olap, "read_only", False))

    @contextmanager
    def oltp_transaction(self) -> Iterator[DualLayerStorageClient]:
        """Atomic only for transactional tables. Market history remains read-only in a request."""
        with self.oltp.oltp_transaction() as view:
            scoped = DualLayerStorageClient(self.olap, view)
            yield scoped
        if scoped.oltp_write_gen:
            self._written(self.oltp)

    def _target(self, sql: str) -> Any:
        layer = classify_sql_layer(sql)
        if layer == "hybrid":
            raise RuntimeError(
                "Hybrid OLTP+OLAP SQL is forbidden in DualLayerStorageClient; split into explicit PG and DuckDB queries."
            )
        return self.oltp if layer == "oltp" else self.olap

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> None:
        target = self._target(sql)
        target.execute(sql, params)
        self._written(target, sql)

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        target = self._target(sql)
        target.executemany(sql, rows)
        self._written(target, sql)

    def fetchall_dicts(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        return self._target(sql).fetchall_dicts(sql, params)

    def fetchall_tuples(self, sql: str, params: Sequence[Any] | None = None) -> list[tuple[Any, ...]]:
        return self._target(sql).fetchall_tuples(sql, params)

    def fetchone_dict(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        return self._target(sql).fetchone_dict(sql, params)

    def fetch_scalar(self, sql: str, params: Sequence[Any] | None = None) -> Any:
        return self._target(sql).fetch_scalar(sql, params)

    def execute_returning_dicts(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        target = self._target(sql)
        result = target.execute_returning_dicts(sql, params)
        self._written(target, sql)
        return result

    def execute_returning_one(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        target = self._target(sql)
        result = target.execute_returning_one(sql, params)
        self._written(target, sql)
        return result

    def close(self) -> None:
        try:
            self.oltp.close()
        finally:
            self.olap.close()
