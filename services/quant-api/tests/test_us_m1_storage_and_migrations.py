"""M1 Tests: Config, Alembic 0002, Dual-Layer OLTP Sync, sql/schema.sql & Independent US DuckDB/Parquet."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import time
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import duckdb
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from pydantic import SecretStr

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.infra.oltp_store import (
    OLTP_TABLES,
    DualLayerStorageClient,
    classify_sql_layer,
    translate_duckdb_sql_to_postgres,
)
from app.storage.duckdb_client import DuckDBClient
from app.storage.us_duckdb_client import (
    UsDuckDBClient,
    get_us_duckdb,
    init_us_duckdb_for_settings,
    reset_us_duckdb_singleton,
)

QUANT_API_ROOT = Path(__file__).resolve().parents[1]


def test_config_massive_secret_redaction_and_us_paths(tmp_path, monkeypatch) -> None:
    secret_val = "massive_live_secret_987654"
    monkeypatch.setenv("MASSIVE_API_KEY", secret_val)
    monkeypatch.setenv("US_DUCKDB_PATH", str(tmp_path / "us" / "pgc_us_options.duckdb"))
    monkeypatch.setenv("US_PARQUET_DIR", str(tmp_path / "us" / "parquet"))

    settings = Settings()
    assert settings.has_massive_api_key() is True
    assert settings.resolve_massive_api_key() == secret_val
    assert secret_val not in repr(settings)
    assert secret_val not in str(settings.massive_api_key)
    assert settings.resolved_us_duckdb_path().parent.is_dir()
    assert settings.resolved_us_parquet_dir().is_dir()

    # Placeholder keys must be ignored (case-insensitively)
    for raw_placeholder in ("your_massive_key", "YOUR_LOCAL_KEY", "ChangeMe_123"):
        placeholder = Settings(MASSIVE_API_KEY=SecretStr(raw_placeholder))
        monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
        assert placeholder.has_massive_api_key() is False
        assert placeholder.resolve_massive_api_key() is None


def test_alembic_0002_offline_upgrade_and_downgrade_sql(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    buf_up = StringIO()
    cfg_up = AlembicConfig(str(QUANT_API_ROOT / "alembic.ini"))
    cfg_up.set_main_option("script_location", str(QUANT_API_ROOT / "migrations"))
    cfg_up.set_main_option("sqlalchemy.url", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    with redirect_stdout(buf_up):
        command.upgrade(cfg_up, "head", sql=True)
    up_sql = buf_up.getvalue()

    assert "ALTER TABLE user_watchlists ALTER COLUMN symbol TYPE VARCHAR(32)" in up_sql
    assert "ALTER TABLE monitor_rules ADD COLUMN IF NOT EXISTS underlying_symbol VARCHAR(16)" in up_sql
    assert "ALTER TABLE agent_messages ADD COLUMN IF NOT EXISTS market VARCHAR(8)" in up_sql
    assert "CREATE TABLE IF NOT EXISTS us_universe_symbols" in up_sql
    assert "CREATE TABLE IF NOT EXISTS us_option_strategies" in up_sql
    assert "CREATE TABLE IF NOT EXISTS us_option_positions" in up_sql
    assert "PRIMARY KEY (user_id, market, symbol)" in up_sql
    assert "%%I" not in up_sql
    assert "quote_ident(pk_name)" in up_sql

    buf_down = StringIO()
    cfg_down = AlembicConfig(str(QUANT_API_ROOT / "alembic.ini"))
    cfg_down.set_main_option("script_location", str(QUANT_API_ROOT / "migrations"))
    cfg_down.set_main_option("sqlalchemy.url", "postgresql+psycopg://pgc:pgc@localhost:5432/pgc_ai")
    with redirect_stdout(buf_down):
        command.downgrade(cfg_down, "0002_multi_market_and_us_options:0001_initial_oltp", sql=True)
    down_sql = buf_down.getvalue()

    assert "DROP TABLE IF EXISTS us_option_positions" in down_sql
    assert "DROP TABLE IF EXISTS us_option_strategies" in down_sql
    assert "DROP TABLE IF EXISTS us_universe_symbols" in down_sql
    assert "PRIMARY KEY (user_id, symbol)" in down_sql
    assert "%%I" not in down_sql
    assert "quote_ident(pk_name)" in down_sql

    mig_path = QUANT_API_ROOT / "migrations" / "versions" / "0002_multi_market_and_us_options.py"
    spec = importlib.util.spec_from_file_location("m0002", mig_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0002_multi_market_and_us_options"
    assert mod.down_revision == "0001_initial_oltp"


def test_schema_sql_fresh_and_legacy_duckdb_with_23_char_occ_symbol(tmp_path) -> None:
    # 1. Fresh DuckDB initialized with sql/schema.sql
    db = DuckDBClient(tmp_path / "fresh.duckdb", DEFAULT_SCHEMA_PATH)
    occ_23 = "O:GOOGL261218C00180000"
    assert len(occ_23) == 22

    db.execute(
        "INSERT INTO user_watchlists (user_id, market, asset_class, symbol, group_name) VALUES (?, ?, ?, ?, ?)",
        ["u1", "US", "OPTION", occ_23, "美股期权"],
    )
    db.execute(
        "INSERT INTO monitor_rules (rule_id, user_id, market, asset_class, symbol, underlying_symbol, name, rule_type, threshold, meta_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ["r1", "u1", "US", "OPTION", occ_23, "GOOGL", "期权止盈", "OPTION_PRICE_ABOVE", 12.5, '{"target": 12.5}'],
    )
    db.execute(
        "INSERT INTO agent_messages (msg_id, user_id, market, asset_class, agent_role, symbol, role, content) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        ["m1", "u1", "US", "OPTION", "analyst", occ_23, "user", "分析流动性"],
    )
    db.execute(
        "INSERT INTO us_option_positions (position_id, user_id, underlying, contract_symbol, option_type, strike, expiration, side, contracts, entry_price) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ["p1", "u1", "GOOGL", occ_23, "CALL", 180.0, "2026-12-18", "BUY", 2, 7.25],
    )

    wl = db.fetchone_dict("SELECT * FROM user_watchlists WHERE user_id = ? AND market = ?", ["u1", "US"])
    assert wl is not None and wl["symbol"] == occ_23
    mr = db.fetchone_dict("SELECT * FROM monitor_rules WHERE rule_id = ?", ["r1"])
    assert mr is not None and mr["underlying_symbol"] == "GOOGL"
    pos = db.fetchone_dict("SELECT * FROM us_option_positions WHERE position_id = ?", ["p1"])
    assert pos is not None and pos["contract_symbol"] == occ_23
    db.close()

    # 2. Simulate pre-0002 legacy DuckDB and apply sql/schema.sql idempotently
    legacy_path = tmp_path / "legacy.duckdb"
    raw_conn = duckdb.connect(str(legacy_path))
    raw_conn.execute(
        """
        CREATE TABLE user_watchlists (
            user_id VARCHAR(36) NOT NULL,
            symbol VARCHAR(12) NOT NULL,
            group_name VARCHAR(32) DEFAULT '默认自选',
            sort_order INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, symbol)
        );
        CREATE TABLE monitor_rules (
            rule_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL,
            symbol VARCHAR(12) NOT NULL,
            name VARCHAR(32) NOT NULL,
            rule_type VARCHAR(24) NOT NULL,
            threshold DOUBLE NOT NULL,
            note VARCHAR(256) DEFAULT '',
            enabled BOOLEAN DEFAULT TRUE,
            last_triggered_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE agent_messages (
            msg_id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL,
            agent_role VARCHAR(24) NOT NULL,
            symbol VARCHAR(12) DEFAULT '',
            role VARCHAR(16) NOT NULL,
            content VARCHAR NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO user_watchlists (user_id, symbol) VALUES ('u1', '600519.SH');
        """
    )
    raw_conn.close()

    migrated = DuckDBClient(legacy_path, DEFAULT_SCHEMA_PATH)
    row = migrated.fetchone_dict("SELECT user_id, market, asset_class, symbol FROM user_watchlists")
    assert row is not None
    assert row["market"] == "CN_A"
    assert row["asset_class"] == "EQUITY"
    migrated.close()


def test_oltp_store_registers_us_tables_and_conflict_keys() -> None:
    for tbl in ("us_universe_symbols", "us_option_strategies", "us_option_positions"):
        assert tbl in OLTP_TABLES
        assert classify_sql_layer(f"SELECT * FROM {tbl}") == "oltp"

    pg_sql, binds = translate_duckdb_sql_to_postgres(
        "INSERT OR REPLACE INTO us_universe_symbols (symbol, name_cn, sector, asset_class, enabled, sort_order) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ["NVDA", "英伟达", "算力芯片", "EQUITY", True, 10],
    )
    assert "ON CONFLICT (symbol) DO UPDATE SET name_cn = EXCLUDED.name_cn" in pg_sql
    assert binds["p0"] == "NVDA"

    class _Spy:
        def __init__(self, tag: str) -> None:
            self.tag = tag

        def fetch_scalar(self, _sql: str, _params=None):
            return self.tag

        def close(self) -> None:
            pass

    dual = DualLayerStorageClient(_Spy("olap"), _Spy("oltp"))  # type: ignore[arg-type]
    assert dual.fetch_scalar("SELECT COUNT(*) FROM us_universe_symbols") == "oltp"
    assert dual.fetch_scalar("SELECT COUNT(*) FROM us_option_strategies") == "oltp"
    assert dual.fetch_scalar("SELECT COUNT(*) FROM us_option_positions") == "oltp"
    assert dual.fetch_scalar("SELECT COUNT(*) FROM us_underlying_daily") == "olap"


def test_us_duckdb_client_isolation_monthly_parquet_and_singleton(tmp_path) -> None:
    us_db_path = tmp_path / "pgc_us_options.duckdb"
    parquet_dir = tmp_path / "us_parquet"
    cn_db_path = tmp_path / "pgc_ai_20d.duckdb"

    cn_db = DuckDBClient(cn_db_path, DEFAULT_SCHEMA_PATH)
    us_db = UsDuckDBClient(us_db_path, parquet_dir)
    assert cn_db.db_path != us_db.db_path

    # Insert 2 months of US daily data
    us_db.executemany(
        "INSERT OR REPLACE INTO us_underlying_daily "
        "(trade_date, symbol, open, high, low, close, prev_close, pct_chg, volume, vwap, transactions) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("2026-11-30", "NVDA", 138.1, 140.5, 137.4, 139.45, 138.4, 0.76, 41200500, 139.02, 445800),
            ("2026-12-01", "NVDA", 140.2, 144.8, 139.6, 143.8, 139.45, 3.12, 48250100, 142.65, 518900),
        ],
    )
    p_nov = us_db.export_month_parquet("us_underlying_daily", "2026-11")
    p_dec = us_db.export_month_parquet("us_underlying_daily", "2026-12")
    p_empty = us_db.export_month_parquet("us_underlying_daily", "2026-01")

    assert p_nov == parquet_dir / "us_underlying_daily" / "2026-11.parquet"
    assert p_dec == parquet_dir / "us_underlying_daily" / "2026-12.parquet"
    assert p_nov.is_file() and p_dec.is_file()
    assert p_empty is None
    assert list((parquet_dir / "us_underlying_daily").glob("*.tmp")) == []

    dec_rows = us_db.read_parquet_table("us_underlying_daily", month_ym="2026-12")
    assert len(dec_rows) == 1
    assert dec_rows[0]["symbol"] == "NVDA"
    assert dec_rows[0]["close"] == pytest.approx(143.8)

    all_rows = us_db.read_parquet_table(
        "us_underlying_daily",
        where_sql="symbol = ?",
        params=["NVDA"],
    )
    assert len(all_rows) == 2

    with pytest.raises(ValueError):
        us_db.export_month_parquet("users", "2026-12")
    with pytest.raises(ValueError):
        us_db.export_month_parquet("us_underlying_daily", "2026-13")

    us_db.close()
    cn_db.close()

    # Verify singleton lifecycle
    reset_us_duckdb_singleton(None)
    cfg = Settings(
        US_DUCKDB_PATH=str(tmp_path / "singleton_us.duckdb"),
        US_PARQUET_DIR=str(tmp_path / "singleton_pq"),
    )
    s1 = init_us_duckdb_for_settings(cfg)
    s2 = get_us_duckdb(cfg)
    assert s1 is s2
    reset_us_duckdb_singleton(None)


def test_legacy_0001_duckdb_user_watchlists_pk_migration(tmp_path) -> None:
    legacy_path = tmp_path / "legacy_0001.duckdb"
    raw_conn = duckdb.connect(str(legacy_path))
    raw_conn.execute(
        """
        CREATE TABLE user_watchlists (
            user_id VARCHAR(36) NOT NULL,
            symbol VARCHAR(12) NOT NULL,
            group_name VARCHAR(32) DEFAULT '默认自选',
            sort_order INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, symbol)
        );
        INSERT INTO user_watchlists (user_id, symbol, group_name) VALUES ('u1', 'AAPL', 'CN自选');
        """
    )
    raw_conn.close()

    db = DuckDBClient(legacy_path, DEFAULT_SCHEMA_PATH)
    # Re-running init_schema must remain idempotent
    db.init_schema()

    db.execute(
        "INSERT INTO user_watchlists (user_id, market, asset_class, symbol, group_name) VALUES (?, ?, ?, ?, ?)",
        ["u1", "US", "EQUITY", "AAPL", "美股核心"],
    )
    rows = db.fetchall_dicts(
        "SELECT user_id, market, asset_class, symbol, group_name FROM user_watchlists WHERE user_id = ? AND symbol = ? ORDER BY market",
        ["u1", "AAPL"],
    )
    assert len(rows) == 2
    assert [(r["market"], r["asset_class"], r["group_name"]) for r in rows] == [
        ("CN_A", "EQUITY", "CN自选"),
        ("US", "EQUITY", "美股核心"),
    ]
    db.close()


def test_us_duckdb_client_read_only_missing_file_and_auto_attach(tmp_path) -> None:
    missing_path = tmp_path / "not_created_yet.duckdb"
    pq_dir = tmp_path / "us_parquet_ro"

    ro_db = UsDuckDBClient(missing_path, pq_dir, read_only=True)
    assert ro_db.fetchall_dicts("SELECT * FROM us_underlying_daily") == []
    assert ro_db.fetch_scalar("SELECT COUNT(*) FROM us_underlying_daily") == 0

    with pytest.raises(RuntimeError):
        ro_db.export_month_parquet("us_underlying_daily", "2026-12")
    with pytest.raises(RuntimeError):
        ro_db.execute("INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'SPY', 1, 1, 1, 1, 1, 0, 0, 1, 0)")
    with pytest.raises(RuntimeError):
        ro_db.executemany(
            "INSERT INTO us_underlying_daily VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [("2026-12-01", "SPY", 1, 1, 1, 1, 1, 0, 0, 1, 0)],
        )

    # Once worker creates and populates the DB file, read-only client attaches automatically
    rw_db = UsDuckDBClient(missing_path, pq_dir, read_only=False)
    rw_db.executemany(
        "INSERT OR REPLACE INTO us_underlying_daily "
        "(trade_date, symbol, open, high, low, close, prev_close, pct_chg, volume, vwap, transactions) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [("2026-12-01", "SPY", 590.0, 595.0, 589.0, 594.0, 590.0, 0.68, 12000000, 592.5, 100000)],
    )
    rw_db.close()

    attached_rows = ro_db.fetchall_dicts("SELECT symbol, close FROM us_underlying_daily")
    assert attached_rows == [{"symbol": "SPY", "close": 594.0}]
    ro_db.close()


def test_us_duckdb_client_readonly_rejects_multistatement_and_allows_quoted_semicolon(tmp_path) -> None:
    ro_db = UsDuckDBClient(tmp_path / "missing_ro.duckdb", tmp_path / "pq_ro", read_only=True)

    for bad_sql in (
        "SELECT 1; CREATE TABLE pwned(x INT)",
        "CREATE TABLE pwned(x INT)",
        "EXPLAIN ANALYZE CREATE TABLE pwned(x INT)",
        "",
        "   ",
    ):
        with pytest.raises(RuntimeError):
            ro_db.execute(bad_sql)
        with pytest.raises(RuntimeError):
            ro_db.fetchall_dicts(bad_sql)
        with pytest.raises(RuntimeError):
            ro_db.fetchone_dict(bad_sql)
        with pytest.raises(RuntimeError):
            ro_db.fetch_scalar(bad_sql)

    assert (
        ro_db.fetchall_dicts(
            "SELECT table_name FROM information_schema.tables WHERE table_name = 'pwned'"
        )
        == []
    )

    # Single SELECT containing ';' inside string literals and bound parameters must still work
    ro_db.execute("SELECT ';' AS semi WHERE 'a;b' = 'a;b'")
    row = ro_db.fetchone_dict("SELECT 'a;b' AS val, ? AS bound", ["x;y"])
    assert row == {"val": "a;b", "bound": "x;y"}
    assert ro_db.fetch_scalar("SELECT 'ok;1' WHERE 'x;y' = ?", ["x;y"]) == "ok;1"
    ro_db.close()


def test_us_duckdb_client_cross_process_no_lock_conflict(tmp_path) -> None:
    db_path = tmp_path / "cross_proc_us.duckdb"
    pq_dir = tmp_path / "cross_proc_pq"

    # 1. Initialize RO client BEFORE DB file exists
    ro_db = UsDuckDBClient(db_path, pq_dir, read_only=True)
    assert ro_db.fetchall_dicts("SELECT * FROM us_underlying_daily") == []
    assert not db_path.exists()

    # 2. Subprocess RW writer creates DB, inserts NVDA, exports Parquet, and closes
    writer_1 = (
        "from app.storage.us_duckdb_client import UsDuckDBClient; "
        f"db = UsDuckDBClient({str(db_path)!r}, {str(pq_dir)!r}, read_only=False); "
        "db.executemany('INSERT OR REPLACE INTO us_underlying_daily "
        "(trade_date, symbol, open, high, low, close, prev_close, pct_chg, volume, vwap, transactions) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', "
        "[('2026-12-01', 'NVDA', 140.0, 145.0, 139.0, 143.8, 140.0, 2.71, 1000, 142.0, 10)]); "
        "db.export_month_parquet('us_underlying_daily', '2026-12'); "
        "db.close()"
    )
    subprocess.run([sys.executable, "-c", writer_1], cwd=str(QUANT_API_ROOT), check=True)

    # 3. Existing RO client reads newly created DB + Parquet without staying stuck on placeholder
    assert ro_db.fetchall_dicts("SELECT symbol, close FROM us_underlying_daily") == [
        {"symbol": "NVDA", "close": 143.8}
    ]
    pq_rows = ro_db.read_parquet_table("us_underlying_daily", month_ym="2026-12")
    assert len(pq_rows) == 1 and pq_rows[0]["symbol"] == "NVDA"

    # 4. While ro_db remains open, a second RW subprocess can immediately open and write without lock conflict
    writer_2 = (
        "from app.storage.us_duckdb_client import UsDuckDBClient; "
        f"db = UsDuckDBClient({str(db_path)!r}, {str(pq_dir)!r}, read_only=False); "
        "db.executemany('INSERT OR REPLACE INTO us_underlying_daily "
        "(trade_date, symbol, open, high, low, close, prev_close, pct_chg, volume, vwap, transactions) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', "
        "[('2026-12-01', 'SPY', 590.0, 595.0, 589.0, 594.0, 590.0, 0.68, 2000, 592.0, 20)]); "
        "db.close()"
    )
    subprocess.run([sys.executable, "-c", writer_2], cwd=str(QUANT_API_ROOT), check=True)
    assert ro_db.fetchall_dicts("SELECT symbol FROM us_underlying_daily ORDER BY symbol") == [
        {"symbol": "NVDA"},
        {"symbol": "SPY"},
    ]

    # 5. Brief RW lock contention recovers cleanly via ephemeral RO retry
    writer_3 = (
        "import time; from app.storage.us_duckdb_client import UsDuckDBClient; "
        f"db = UsDuckDBClient({str(db_path)!r}, {str(pq_dir)!r}, read_only=False); "
        "print('LOCKED', flush=True); "
        "time.sleep(0.2); "
        "db.executemany('INSERT OR REPLACE INTO us_underlying_daily "
        "(trade_date, symbol, open, high, low, close, prev_close, pct_chg, volume, vwap, transactions) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', "
        "[('2026-12-01', 'AAPL', 230.0, 232.0, 229.0, 231.5, 230.0, 0.65, 3000, 231.0, 30)]); "
        "db.close()"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", writer_3],
        cwd=str(QUANT_API_ROOT),
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        assert proc.stdout.readline().strip() == "LOCKED"
        assert ro_db.fetchall_dicts(
            "SELECT symbol FROM us_underlying_daily WHERE symbol = 'AAPL'"
        ) == [{"symbol": "AAPL"}]
    finally:
        assert proc.wait(timeout=5) == 0
    ro_db.close()


def test_us_duckdb_client_readonly_blocks_writable_cte_and_allows_quoted_keywords(tmp_path) -> None:
    ro_db = UsDuckDBClient(tmp_path / "cte_missing_ro.duckdb", tmp_path / "cte_pq_ro", read_only=True)

    writable_ctes = (
        "WITH t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *) SELECT * FROM t",
        "WITH t AS (DELETE FROM us_underlying_daily RETURNING *) SELECT * FROM t",
        "WITH t AS (UPDATE us_underlying_daily SET close = 999.0 RETURNING *) SELECT * FROM t",
        "EXPLAIN WITH t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *) SELECT * FROM t",
    )
    for bad_sql in writable_ctes:
        with pytest.raises(RuntimeError):
            ro_db.execute(bad_sql)
        with pytest.raises(RuntimeError):
            ro_db.fetchall_dicts(bad_sql)
        with pytest.raises(RuntimeError):
            ro_db.fetchone_dict(bad_sql)
        with pytest.raises(RuntimeError):
            ro_db.fetch_scalar(bad_sql)

    assert ro_db.fetch_scalar("SELECT COUNT(*) FROM us_underlying_daily") == 0

    # Quoted literals, quoted identifiers, and SQL comments containing DML words must still succeed
    assert ro_db.fetchone_dict("SELECT 'insert' AS op, 'a;delete' AS note") == {
        "op": "insert",
        "note": "a;delete",
    }
    assert ro_db.fetchone_dict('SELECT 1 AS "delete_flag", 2 AS "update"') == {
        "delete_flag": 1,
        "update": 2,
    }
    assert (
        ro_db.fetch_scalar(
            "SELECT /* insert update delete */ 'ok' WHERE 'x' != 'a;delete' -- drop table"
        )
        == "ok"
    )
    assert ro_db.fetch_scalar(r"SELECT E'insert\'s' AS val") == "insert's"
    ro_db.close()


def test_us_duckdb_client_readonly_raises_on_lock_exhaustion_for_populated_db(tmp_path) -> None:
    db_path = tmp_path / "locked_populated_us.duckdb"
    pq_dir = tmp_path / "locked_populated_pq"

    rw_seed = UsDuckDBClient(db_path, pq_dir, read_only=False)
    rw_seed.bulk_upsert_rows(
        "us_underlying_daily",
        (
            "trade_date",
            "symbol",
            "open",
            "high",
            "low",
            "close",
            "prev_close",
            "pct_chg",
            "volume",
            "vwap",
            "transactions",
        ),
        [("2026-12-01", "SPY", 500.0, 502.0, 499.0, 501.0, 500.0, 0.2, 1000, 500.5, 10)],
    )
    rw_seed.close()

    ro_db = UsDuckDBClient(db_path, pq_dir, read_only=True)
    assert ro_db.fetch_scalar("SELECT COUNT(*) FROM us_underlying_daily") == 1

    holder_script = (
        "import sys, time; from app.storage.us_duckdb_client import UsDuckDBClient; "
        f"db = UsDuckDBClient({str(db_path)!r}, {str(pq_dir)!r}, read_only=False); "
        "print('LOCKED', flush=True); "
        "sys.stdin.readline(); "
        "db.close()"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", holder_script],
        cwd=str(QUANT_API_ROOT),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None and proc.stdin is not None
        assert proc.stdout.readline().strip() == "LOCKED"
        with pytest.raises(duckdb.IOException):
            ro_db.fetch_scalar("SELECT COUNT(*) FROM us_underlying_daily")
        with pytest.raises(duckdb.IOException):
            ro_db.fetchall_dicts("SELECT * FROM us_underlying_daily")
        proc.stdin.write("UNLOCK\n")
        proc.stdin.flush()
    finally:
        assert proc.wait(timeout=10) == 0

    # Once unlocked, RO reads recover and return populated disk data
    assert ro_db.fetch_scalar("SELECT COUNT(*) FROM us_underlying_daily") == 1
    ro_db.close()


def test_us_duckdb_client_bulk_upsert_2500_rows_and_parquet_under_2s(tmp_path) -> None:
    db_path = tmp_path / "bulk_2500.duckdb"
    pq_dir = tmp_path / "bulk_2500_pq"
    rw_db = UsDuckDBClient(db_path, pq_dir, read_only=False)

    columns = (
        "trade_date",
        "underlying",
        "expiration",
        "occ_symbol",
        "contract_type",
        "strike",
        "bid",
        "ask",
        "mid",
        "last",
        "volume",
        "open_interest",
        "implied_volatility",
        "delta",
        "gamma",
        "theta",
        "vega",
        "spot_price",
        "is_delayed",
    )
    rows = [
        (
            "2026-12-01",
            f"SYM{idx // 100:02d}",
            "2026-12-18",
            f"O:SYM{idx // 100:02d}261218C{100 + (idx % 100):05d}000",
            "call",
            float(100 + (idx % 100)),
            1.2,
            1.4,
            1.3,
            1.3,
            50,
            200,
            None if idx % 10 == 0 else 0.35,
            0.5,
            0.02,
            -0.05,
            0.1,
            150.0,
            True,
        )
        for idx in range(2500)
    ]

    t0 = time.perf_counter()
    inserted = rw_db.bulk_upsert_rows("us_option_chain_eod", columns, rows)
    pq_path = rw_db.export_month_parquet("us_option_chain_eod", "2026-12")
    elapsed = time.perf_counter() - t0

    assert inserted == 2500
    assert pq_path is not None and pq_path.is_file()
    assert elapsed < 2.0
    assert rw_db.fetch_scalar("SELECT COUNT(*) FROM us_option_chain_eod") == 2500
    rw_db.close()


def test_us_duckdb_client_readonly_blocks_dollar_quote_bypass_and_allows_valid_dollar_quotes(
    tmp_path,
) -> None:
    pq_dir = tmp_path / "dollar_pq"
    rw_seed = UsDuckDBClient(tmp_path / "dollar_seed.duckdb", pq_dir, read_only=False)
    rw_seed.bulk_upsert_rows(
        "us_underlying_daily",
        (
            "trade_date",
            "symbol",
            "open",
            "high",
            "low",
            "close",
            "prev_close",
            "pct_chg",
            "volume",
            "vwap",
            "transactions",
        ),
        [("2026-12-01", "NVDA", 140.0, 145.0, 139.0, 143.8, 140.0, 2.71, 1000, 142.0, 10)],
    )
    rw_seed.export_month_parquet("us_underlying_daily", "2026-12")
    rw_seed.close()

    bypass_payloads = (
        "WITH a AS (SELECT $$'$$ AS q), "
        "t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *), "
        "b AS (SELECT $$'$$ AS q) SELECT * FROM t",
        "WITH a AS (SELECT $$'$$ AS q), "
        "t AS (DELETE FROM us_underlying_daily RETURNING *), "
        "b AS (SELECT $$'$$ AS q) SELECT * FROM t",
        "WITH a AS (SELECT $$'$$ AS q), "
        "t AS (UPDATE us_underlying_daily SET close = 999.0 RETURNING *), "
        "b AS (SELECT $$'$$ AS q) SELECT * FROM t",
        "WITH a AS (SELECT $$/*$$ AS q), "
        "t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *), "
        "b AS (SELECT $$*/$$ AS q) SELECT * FROM t",
        "WITH a AS (SELECT $tag$'$tag$ AS q), "
        "t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *), "
        "b AS (SELECT $tag$'$tag$ AS q) SELECT * FROM t",
        "EXPLAIN WITH a AS (SELECT $$'$$ AS q), "
        "t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *), "
        "b AS (SELECT $$'$$ AS q) SELECT * FROM t",
        "WITH a AS (SELECT 1 AS col$tag$, $$'$$ AS q), "
        "t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *), "
        "b AS (SELECT $$'$$ AS q) SELECT * FROM t",
        "WITH a AS (SELECT $é$'$é$ AS q), "
        "t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *), "
        "b AS (SELECT $é$'$é$ AS q) SELECT * FROM t",
        "WITH a AS (SELECT $标签$'$标签$ AS q), "
        "t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *), "
        "b AS (SELECT $标签$'$标签$ AS q) SELECT * FROM t",
        "WITH a AS (SELECT $标签$/*$标签$ AS q), "
        "t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *), "
        "b AS (SELECT $标签$*/$标签$ AS q) SELECT * FROM t",
        "WITH a AS (SELECT $α$'$α$ AS q), "
        "t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *), "
        "b AS (SELECT $α$'$α$ AS q) SELECT * FROM t",
        "WITH a AS (SELECT $😀$'$😀$ AS q), "
        "t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *), "
        "b AS (SELECT $😀$'$😀$ AS q) SELECT * FROM t",
        "WITH a AS (SELECT 1 AS a🔥$tag$, $$'$$ AS q), "
        "t AS (INSERT INTO us_underlying_daily VALUES ('2026-12-01', 'PWN', 1, 1, 1, 1, 1, 0, 0, 1, 0) RETURNING *), "
        "b AS (SELECT $$'$$ AS q) SELECT * FROM t",
    )

    clients = (
        UsDuckDBClient(":memory:", pq_dir, read_only=True),
        UsDuckDBClient(tmp_path / "missing_placeholder.duckdb", pq_dir, read_only=True),
    )
    try:
        for ro_db in clients:
            for bad_sql in bypass_payloads:
                with pytest.raises(RuntimeError):
                    ro_db.execute(bad_sql)
                with pytest.raises(RuntimeError):
                    ro_db.fetchall_dicts(bad_sql)
                with pytest.raises(RuntimeError):
                    ro_db.fetchone_dict(bad_sql)
                with pytest.raises(RuntimeError):
                    ro_db.fetch_scalar(bad_sql)
            assert ro_db.fetch_scalar("SELECT COUNT(*) FROM us_underlying_daily") == 0

            assert ro_db.fetchall_dicts("SELECT $$INSERT$$ AS txt") == [{"txt": "INSERT"}]
            assert ro_db.fetchall_dicts("SELECT $tag$DELETE$tag$ AS txt") == [{"txt": "DELETE"}]
            assert ro_db.fetchone_dict("SELECT $outer$ $inner$ ' /* INSERT $outer$ AS txt") == {
                "txt": " $inner$ ' /* INSERT "
            }
            assert ro_db.fetchone_dict("SELECT 1 AS col$tag$") == {"col$tag$": 1}
            assert ro_db.fetchall_dicts("SELECT $é$INSERT$é$ AS txt") == [{"txt": "INSERT"}]
            assert ro_db.fetchall_dicts("SELECT $标签$INSERT$标签$ AS txt") == [{"txt": "INSERT"}]
            assert ro_db.fetchall_dicts("SELECT $😀$INSERT$😀$ AS txt") == [{"txt": "INSERT"}]
            assert ro_db.fetchone_dict("SELECT 1 AS a🔥$tag$") == {"a🔥$tag$": 1}
            assert ro_db.fetchone_dict("SELECT 1 AS 标签$a$") == {"标签$a$": 1}

            pq_rows = ro_db.read_parquet_table(
                "us_underlying_daily",
                month_ym="2026-12",
                where_sql="symbol != $$INSERT$$",
            )
            assert len(pq_rows) == 1
            assert pq_rows[0]["symbol"] == "NVDA"
    finally:
        for ro_db in clients:
            ro_db.close()


def test_us_duckdb_client_readonly_raises_on_in_process_mixed_rw_ro(tmp_path) -> None:
    db_path = tmp_path / "mixed_rw_ro.duckdb"
    pq_dir = tmp_path / "mixed_pq"

    rw_db = UsDuckDBClient(db_path, pq_dir, read_only=False)
    ro_db = UsDuckDBClient(db_path, pq_dir, read_only=True)
    try:
        rw_db.bulk_upsert_rows(
            "us_underlying_daily",
            (
                "trade_date",
                "symbol",
                "open",
                "high",
                "low",
                "close",
                "prev_close",
                "pct_chg",
                "volume",
                "vwap",
                "transactions",
            ),
            [("2026-12-01", "SPY", 500.0, 502.0, 499.0, 501.0, 500.0, 0.2, 1000, 500.5, 10)],
        )
        assert db_path.is_file() and db_path.stat().st_size > 0

        with pytest.raises(duckdb.ConnectionException):
            ro_db.fetch_scalar("SELECT COUNT(*) FROM us_underlying_daily")
        with pytest.raises(duckdb.ConnectionException):
            ro_db.fetchall_dicts("SELECT * FROM us_underlying_daily")
        with pytest.raises(duckdb.ConnectionException):
            ro_db.fetchone_dict("SELECT * FROM us_underlying_daily")
        with pytest.raises(duckdb.ConnectionException):
            ro_db.execute("SELECT 1")

        rw_db.close()
        assert ro_db.fetch_scalar("SELECT COUNT(*) FROM us_underlying_daily") == 1
    finally:
        try:
            rw_db.close()
        except Exception:
            pass
        ro_db.close()

    # Zero-byte and schema-less DBs still gracefully fall back to the empty placeholder
    zero_path = tmp_path / "zero.duckdb"
    zero_path.write_bytes(b"")
    zero_ro = UsDuckDBClient(zero_path, pq_dir, read_only=True)
    assert zero_ro.fetch_scalar("SELECT COUNT(*) FROM us_underlying_daily") == 0
    zero_ro.close()

    other_schema_path = tmp_path / "other_schema.duckdb"
    other_conn = duckdb.connect(str(other_schema_path))
    other_conn.execute("CREATE TABLE unrelated_table (id INTEGER)")
    other_conn.close()
    other_ro = UsDuckDBClient(other_schema_path, pq_dir, read_only=True)
    assert other_ro.fetchall_dicts("SELECT * FROM us_underlying_daily") == []
    other_ro.close()
