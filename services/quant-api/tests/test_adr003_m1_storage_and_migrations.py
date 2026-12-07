"""ADR-003 M1 Tests: Alembic 0003 offline SQL, 13 OLTP tables, sql/schema.sql idempotency & atomic RETURNING."""

from __future__ import annotations

import asyncio
import importlib.util
import logging
from contextlib import redirect_stdout
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any

import duckdb
from alembic import command
from alembic.config import Config as AlembicConfig

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.audit.logger import logger as audit_logger
from app.infra.oltp_store import (
    OLTP_TABLES,
    DualLayerStorageClient,
    PostgresOLTPStore,
    classify_sql_layer,
    translate_duckdb_sql_to_postgres,
)
from app.storage.duckdb_client import DuckDBClient

QUANT_API_ROOT = Path(__file__).resolve().parents[1]

ADR003_NEW_TABLES = (
    "login_events",
    "audit_logs",
    "membership_plans",
    "user_memberships",
    "membership_ledger",
    "redemption_codes",
    "user_quota_overrides",
    "announcements",
    "announcement_reads",
    "platform_settings",
    "ai_usage_events",
)


def test_alembic_0003_offline_upgrade_and_downgrade_sql(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")

    buf_up = StringIO()
    cfg_up = AlembicConfig(str(QUANT_API_ROOT / "alembic.ini"))
    cfg_up.set_main_option("script_location", str(QUANT_API_ROOT / "migrations"))
    cfg_up.set_main_option("sqlalchemy.url", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    with redirect_stdout(buf_up):
        command.upgrade(cfg_up, "head", sql=True)
    up_sql = buf_up.getvalue()

    assert "ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(128)" in up_sql
    assert "ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 1" in up_sql
    assert "ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT FALSE" in up_sql
    assert "ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS session_id VARCHAR(36)" in up_sql
    assert "ALTER TABLE refresh_tokens ADD COLUMN IF NOT EXISTS revoke_reason VARCHAR(64)" in up_sql
    for tbl in ADR003_NEW_TABLES:
        assert f"CREATE TABLE IF NOT EXISTS {tbl}" in up_sql

    buf_down = StringIO()
    cfg_down = AlembicConfig(str(QUANT_API_ROOT / "alembic.ini"))
    cfg_down.set_main_option("script_location", str(QUANT_API_ROOT / "migrations"))
    cfg_down.set_main_option("sqlalchemy.url", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    with redirect_stdout(buf_down):
        command.downgrade(cfg_down, "0003_user_admin_membership_audit:0002_multi_market_and_us_options", sql=True)
    down_sql = buf_down.getvalue()

    for tbl in ADR003_NEW_TABLES:
        assert f"DROP TABLE IF EXISTS {tbl}" in down_sql
    assert "ALTER TABLE refresh_tokens DROP COLUMN IF EXISTS session_id" in down_sql
    assert "ALTER TABLE users DROP COLUMN IF EXISTS token_version" in down_sql

    mig_path = QUANT_API_ROOT / "migrations" / "versions" / "0003_user_admin_membership_audit.py"
    spec = importlib.util.spec_from_file_location("m0003", mig_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0003_user_admin_membership_audit"
    assert mod.down_revision == "0002_multi_market_and_us_options"
    assert not audit_logger.disabled
    assert not logging.getLogger("pgc_ai.audit").disabled
    assert not logging.getLogger(asyncio.__name__).disabled


def test_oltp_store_registers_all_13_adr003_tables_and_pg_returning() -> None:
    for tbl in ("users", "refresh_tokens", *ADR003_NEW_TABLES):
        assert tbl in OLTP_TABLES
        assert classify_sql_layer(f"SELECT * FROM {tbl}") == "oltp"

    pg_sql, binds = translate_duckdb_sql_to_postgres(
        "INSERT OR REPLACE INTO platform_settings (setting_key, value_json, updated_by, updated_at) "
        "VALUES (?, ?, ?, ?)",
        ["registration_mode", '"invite_only"', "admin-1", datetime(2026, 12, 1, 12, 0)],
    )
    assert "ON CONFLICT (setting_key) DO UPDATE SET value_json = EXCLUDED.value_json" in pg_sql
    assert binds["p0"] == "registration_mode"

    pg_ar, _ = translate_duckdb_sql_to_postgres(
        "INSERT OR REPLACE INTO announcement_reads (user_id, announcement_id, read_at) VALUES (?, ?, ?)",
        ["u1", "a1", datetime(2026, 12, 1, 12, 0)],
    )
    assert "ON CONFLICT (user_id, announcement_id) DO UPDATE SET read_at = EXCLUDED.read_at" in pg_ar

    # Verify PostgresOLTPStore.execute_returning_one uses engine.begin() (transactional commit)
    class _FakeRow:
        def __init__(self, mapping: dict[str, Any]) -> None:
            self._mapping = mapping

    class _FakeResult:
        returns_rows = True

        def fetchall(self) -> list[_FakeRow]:
            return [_FakeRow({"code_id": "c1", "used_count": 1})]

    class _FakeConn:
        def __init__(self, events: list[str]) -> None:
            self.events = events

        def execute(self, _stmt: Any, _binds: dict[str, Any]) -> _FakeResult:
            self.events.append("execute")
            return _FakeResult()

    class _FakeCtx:
        def __init__(self, events: list[str], tag: str) -> None:
            self.events = events
            self.tag = tag

        def __enter__(self) -> _FakeConn:
            self.events.append(f"enter:{self.tag}")
            return _FakeConn(self.events)

        def __exit__(self, *_args: Any) -> None:
            self.events.append(f"exit:{self.tag}")

    class _FakeEngine:
        def __init__(self) -> None:
            self.events: list[str] = []

        def begin(self) -> _FakeCtx:
            return _FakeCtx(self.events, "begin")

        def connect(self) -> _FakeCtx:
            return _FakeCtx(self.events, "connect")

    fake_engine = _FakeEngine()
    pg_store = PostgresOLTPStore("postgresql+psycopg://u:p@localhost/db", engine=fake_engine)  # type: ignore[arg-type]
    row = pg_store.execute_returning_one(
        "UPDATE redemption_codes SET used_count = used_count + 1 WHERE code_id = ? RETURNING code_id, used_count",
        ["c1"],
    )
    assert row == {"code_id": "c1", "used_count": 1}
    assert fake_engine.events == ["enter:begin", "execute", "exit:begin"]

    # Verify DualLayerStorageClient routes execute_returning_one to OLTP for redemption_codes
    class _Spy:
        def __init__(self, tag: str) -> None:
            self.tag = tag

        def execute_returning_one(self, _sql: str, _params=None):
            return {"routed": self.tag}

        def close(self) -> None:
            pass

    dual = DualLayerStorageClient(_Spy("olap"), _Spy("oltp"))  # type: ignore[arg-type]
    assert dual.execute_returning_one("UPDATE redemption_codes SET used_count = 1 RETURNING code_id") == {
        "routed": "oltp"
    }
    assert dual.execute_returning_one("SELECT * FROM daily_quotes LIMIT 1") == {"routed": "olap"}


def test_schema_sql_fresh_and_legacy_duckdb_idempotency_and_returning_one(tmp_path) -> None:
    # 1. Fresh DuckDB initialized twice with sql/schema.sql
    fresh = DuckDBClient(tmp_path / "fresh.duckdb", DEFAULT_SCHEMA_PATH)
    fresh.init_schema()

    fresh.execute(
        "INSERT INTO users (user_id, username, display_name, password_hash) VALUES (?, ?, ?, ?)",
        ["u1", "alice", "Alice", "hash"],
    )
    u = fresh.fetchone_dict("SELECT status, token_version, must_change_password FROM users WHERE user_id = ?", ["u1"])
    assert u == {"status": "active", "token_version": 1, "must_change_password": False}

    # Verify execute_returning_one atomicity on redemption_codes
    fresh.execute(
        """
        INSERT INTO redemption_codes (code_id, code_hash, code_type, max_uses, used_count, status)
        VALUES ('c1', 'h1', 'INVITE', 2, 0, 'ACTIVE')
        """
    )
    sql_redeem = (
        "UPDATE redemption_codes SET used_count = used_count + 1, "
        "status = CASE WHEN used_count + 1 >= max_uses THEN 'USED' ELSE status END "
        "WHERE code_hash = ? AND used_count < max_uses AND status = 'ACTIVE' "
        "RETURNING code_id, used_count, status"
    )
    r1 = fresh.execute_returning_one(sql_redeem, ["h1"])
    r2 = fresh.execute_returning_one(sql_redeem, ["h1"])
    r3 = fresh.execute_returning_one(sql_redeem, ["h1"])
    assert r1 == {"code_id": "c1", "used_count": 1, "status": "ACTIVE"}
    assert r2 == {"code_id": "c1", "used_count": 2, "status": "USED"}
    assert r3 is None
    fresh.close()

    # 2. Legacy pre-0003 DuckDB database upgraded idempotently via sql/schema.sql
    legacy_path = tmp_path / "legacy_pre0003.duckdb"
    raw = duckdb.connect(str(legacy_path))
    raw.execute(
        """
        CREATE TABLE users (
            user_id VARCHAR(36) PRIMARY KEY,
            username VARCHAR(64) UNIQUE NOT NULL,
            display_name VARCHAR(64) NOT NULL,
            password_hash VARCHAR(256) NOT NULL,
            role VARCHAR(16) DEFAULT 'trader',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_login_at TIMESTAMP
        );
        CREATE TABLE refresh_tokens (
            token_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL,
            token_hash VARCHAR(128) UNIQUE NOT NULL,
            expires_at TIMESTAMP NOT NULL,
            revoked_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO users (user_id, username, display_name, password_hash)
        VALUES ('u_old', 'legacy_user', 'Legacy', 'h');
        """
    )
    raw.close()

    migrated = DuckDBClient(legacy_path, DEFAULT_SCHEMA_PATH)
    migrated.init_schema()
    u_old = migrated.fetchone_dict(
        "SELECT status, token_version, must_change_password FROM users WHERE user_id = ?",
        ["u_old"],
    )
    assert u_old == {"status": "active", "token_version": 1, "must_change_password": False}
    for tbl in ADR003_NEW_TABLES:
        assert migrated.fetch_scalar(f"SELECT COUNT(*) FROM {tbl}") == 0
    migrated.close()
