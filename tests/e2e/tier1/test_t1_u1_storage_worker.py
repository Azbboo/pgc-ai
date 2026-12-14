"""Tier 1 Feature Coverage Tests — Phase U1 (F-U1-01 .. F-U1-06, 30 tests)."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Self
from zoneinfo import ZoneInfo

import httpx
import pytest

from helpers.auth_helpers import login_admin
from helpers.contract_helpers import (
    assert_no_nan_inf,
    load_fixture,
    validate_occ_symbol,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def _get_field(obj: Any, *names: str) -> Any:
    if isinstance(obj, dict):
        for name in names:
            if name in obj:
                return obj[name]
    for name in names:
        if hasattr(obj, name):
            return getattr(obj, name)
    raise KeyError(f"None of {names} found on {obj!r}")


# =============================================================================
# F-U1-01: Alembic 0002 & Dual-Layer Storage Sync (5 tests)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-01")
def test_t1_f_u1_01_01_alembic_0002_upgrade_schema(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-01-01: Alembic 0002 revises 0001 and produces evolved multi-market & US tables."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_mock_engine

    quant_api_dir = REPO_ROOT / "services" / "quant-api"
    alembic_cfg = Config(str(quant_api_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(quant_api_dir / "migrations"))
    script = ScriptDirectory.from_config(alembic_cfg)
    revs = list(script.walk_revisions())
    rev_ids = [r.revision for r in revs]
    assert any(r.startswith("0002") for r in rev_ids), f"Missing 0002 migration in {rev_ids}"
    rev_0002 = next(r for r in revs if r.revision.startswith("0002"))
    assert str(rev_0002.down_revision).startswith("0001")

    ddl_statements: list[str] = []

    def _dump(sql: Any, *multiparams: Any, **params: Any) -> None:
        ddl_statements.append(str(sql.compile(dialect=mock_engine.dialect)))

    mock_engine = create_mock_engine("postgresql+psycopg://", _dump)
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    ctx = MigrationContext.configure(mock_engine.connect())
    with Operations.context(ctx):
        rev_0002.module.upgrade()

    joined_ddl = "\n".join(ddl_statements).lower()
    for tbl in ("us_universe_symbols", "us_option_strategies", "us_option_positions"):
        assert tbl in joined_ddl, f"0002 upgrade DDL missing table {tbl}"
    assert "market" in joined_ddl and "asset_class" in joined_ddl
    assert "varchar(32)" in joined_ddl or "string(length=32)" in joined_ddl


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-01")
def test_t1_f_u1_01_02_occ_21_char_roundtrip(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-01-02: 21-char OCC contract round-trips through monitor_rules, us_option_positions, agent_messages."""
    from app.config import DEFAULT_SCHEMA_PATH
    from app.storage.duckdb_client import DuckDBClient

    occ = "O:NVDA261218C00150000"
    assert len(occ) == 21 and validate_occ_symbol(occ)

    db = DuckDBClient(e2e_tmp_env["duckdb_path"], DEFAULT_SCHEMA_PATH)
    try:
        uid = f"u_{uuid.uuid4().hex[:8]}"
        db.execute(
            "INSERT INTO users (user_id, username, password_hash, display_name, role, created_at) "
            "VALUES (?, ?, 'hash', 'Test', 'trader', CURRENT_TIMESTAMP)",
            [uid, f"usr_{uid}"],
        )
        rid = f"rule_{uuid.uuid4().hex[:8]}"
        db.execute(
            "INSERT INTO monitor_rules (rule_id, user_id, market, asset_class, symbol, underlying_symbol, "
            "name, rule_type, threshold, note, enabled, created_at) "
            "VALUES (?, ?, 'US', 'OPTION', ?, 'NVDA', 'NVDA期权突破', 'OPTION_PRICE_ABOVE', 5.0, 'occ test', TRUE, CURRENT_TIMESTAMP)",
            [rid, uid, occ],
        )
        pid = f"pos_{uuid.uuid4().hex[:8]}"
        db.execute(
            "INSERT INTO us_option_positions (position_id, user_id, strategy_group_id, underlying, contract_symbol, "
            "option_type, strike, expiration, side, contracts, entry_price, status, opened_at) "
            "VALUES (?, ?, '', 'NVDA', ?, 'call', 150.0, '2026-12-18', 'BUY', 1, 4.0, 'OPEN', CURRENT_TIMESTAMP)",
            [pid, uid, occ],
        )
        mid = f"msg_{uuid.uuid4().hex[:8]}"
        db.execute(
            "INSERT INTO agent_messages (msg_id, user_id, market, asset_class, agent_role, symbol, role, content, created_at) "
            "VALUES (?, ?, 'US', 'OPTION', 'analyst', ?, 'assistant', 'OCC check', CURRENT_TIMESTAMP)",
            [mid, uid, occ],
        )

        r_row = db.fetchone_dict("SELECT symbol, market, asset_class FROM monitor_rules WHERE rule_id = ?", [rid])
        p_row = db.fetchone_dict("SELECT contract_symbol, status FROM us_option_positions WHERE position_id = ?", [pid])
        m_row = db.fetchone_dict("SELECT symbol, market, asset_class FROM agent_messages WHERE msg_id = ?", [mid])
        assert r_row == {"symbol": occ, "market": "US", "asset_class": "OPTION"}
        assert p_row == {"contract_symbol": occ, "status": "OPEN"}
        assert m_row == {"symbol": occ, "market": "US", "asset_class": "OPTION"}
    finally:
        db.close()


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-01")
def test_t1_f_u1_01_03_classify_sql_layer_routes_us_tables_to_oltp(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-01-03: classify_sql_layer() classifies US OLTP tables as 'oltp' and DualLayerStorageClient routes them."""
    from app.infra.oltp_store import DualLayerStorageClient, classify_sql_layer

    for tbl in ("us_universe_symbols", "us_option_strategies", "us_option_positions"):
        assert classify_sql_layer(f"SELECT * FROM {tbl}") == "oltp"
        assert classify_sql_layer(f"INSERT INTO {tbl} (id) VALUES (?)") == "oltp"

    calls: list[str] = []

    class _StubStore:
        def __init__(self, tag: str) -> None:
            self.tag = tag

        def fetchall_dicts(self, sql: str, params: Any = None) -> list[dict[str, Any]]:
            calls.append(self.tag)
            return [{"tag": self.tag}]

        def close(self) -> None:
            return None

    dual = DualLayerStorageClient(olap_db=_StubStore("olap"), oltp_store=_StubStore("oltp"))  # type: ignore[arg-type]
    assert dual.fetchall_dicts("SELECT * FROM us_option_positions") == [{"tag": "oltp"}]
    assert dual.fetchall_dicts("SELECT * FROM stock_directory") == [{"tag": "olap"}]
    assert calls == ["oltp", "olap"]


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-01")
def test_t1_f_u1_01_04_translate_duckdb_upsert_user_watchlists() -> None:
    """T1-F-U1-01-04: translate_duckdb_sql_to_postgres rewrites user_watchlists upsert to composite PK."""
    from app.infra.oltp_store import translate_duckdb_sql_to_postgres

    sql = (
        "INSERT OR REPLACE INTO user_watchlists (user_id, market, symbol, group_name) "
        "VALUES (?, ?, ?, ?)"
    )
    pg_sql, binds = translate_duckdb_sql_to_postgres(sql, ["u1", "US", "NVDA", "美股期权"])
    assert "ON CONFLICT (user_id, market, symbol) DO UPDATE SET group_name = EXCLUDED.group_name" in pg_sql
    assert binds == {"p0": "u1", "p1": "US", "p2": "NVDA", "p3": "美股期权"}


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-01")
def test_t1_f_u1_01_05_offline_duckdb_schema_sql_parity(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-01-05: Fresh DuckDB from sql/schema.sql has evolved columns, US tables, and CN_A defaults."""
    from app.config import DEFAULT_SCHEMA_PATH
    from app.storage.duckdb_client import DuckDBClient

    db = DuckDBClient(e2e_tmp_env["duckdb_path"], DEFAULT_SCHEMA_PATH)
    try:
        tables = {
            r["table_name"]
            for r in db.fetchall_dicts(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
            )
        }
        assert {"us_universe_symbols", "us_option_strategies", "us_option_positions"}.issubset(tables)

        db.execute(
            "INSERT INTO users (user_id, username, password_hash, display_name, role, created_at) "
            "VALUES ('u_cn', 'u_cn', 'h', 'CN', 'trader', CURRENT_TIMESTAMP)"
        )
        db.execute(
            "INSERT INTO user_watchlists (user_id, symbol, group_name) VALUES ('u_cn', '600519.SH', '默认自选')"
        )
        row = db.fetchone_dict(
            "SELECT market, asset_class FROM user_watchlists WHERE user_id = 'u_cn' AND symbol = '600519.SH'"
        )
        assert row == {"market": "CN_A", "asset_class": "EQUITY"}
    finally:
        db.close()


# =============================================================================
# F-U1-02: US Redis Namespace & Pub/Sub (5 tests)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-02")
def test_t1_f_u1_02_01_us_quote_cache_isolation() -> None:
    """T1-F-U1-02-01: pgc:us:quote:* cache isolates cleanly from A-share cache keys."""
    from app.infra.redis_client import RedisRuntime

    rt = RedisRuntime("")
    nvda = {"symbol": "NVDA", "price": 145.0, "is_delayed": True}
    cn = {"symbol": "600519.SH", "price": 1520.0}
    rt.set_json("pgc:us:quote:NVDA", nvda, ttl_seconds=30)
    rt.set_json("pgc:cn:quote:600519.SH", cn, ttl_seconds=30)
    assert rt.get_json("pgc:us:quote:NVDA") == nvda
    assert rt.get_json("pgc:cn:quote:600519.SH") == cn


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-02")
def test_t1_f_u1_02_02_us_chain_and_structure_cache_roundtrip() -> None:
    """T1-F-U1-02-02: pgc:us:chain:* and pgc:us:structure:* preserve nested Greeks/GEX arrays."""
    from app.infra.redis_client import RedisRuntime

    rt = RedisRuntime("")
    chain = load_fixture("massive_starter_chain_nvda.json")
    structure = {
        "underlying": "SPY",
        "total_net_gex": 1250000.5,
        "zero_gamma_flip": 595.5,
        "call_wall": 605.0,
        "put_wall": 585.0,
        "max_pain": 595.0,
        "per_strike": [{"strike": 595.0, "net_gex": -100.0}, {"strike": 600.0, "net_gex": 250.0}],
    }
    rt.set_json("pgc:us:chain:NVDA:2026-12-18", chain, ttl_seconds=60)
    rt.set_json("pgc:us:structure:SPY", structure, ttl_seconds=60)
    assert rt.get_json("pgc:us:chain:NVDA:2026-12-18") == chain
    assert rt.get_json("pgc:us:structure:SPY") == structure


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-02")
def test_t1_f_u1_02_03_us_single_flight_concurrent_coalescing() -> None:
    """T1-F-U1-02-03: 8 concurrent callers to pgc:us:sf:* invoke loader exactly once."""
    from app.infra.redis_client import RedisRuntime

    rt = RedisRuntime("")
    calls = 0
    lock = threading.Lock()
    barrier = threading.Barrier(8)
    results: list[dict[str, Any]] = []

    def loader() -> dict[str, Any]:
        nonlocal calls
        with lock:
            calls += 1
        time.sleep(0.05)
        return {"underlying": "NVDA", "spot": 145.0, "run": calls}

    def worker() -> None:
        barrier.wait()
        res = rt.single_flight("pgc:us:sf:chain:NVDA", loader, ttl_seconds=30)
        results.append(res)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert calls == 1
    assert len(results) == 8
    assert all(r == {"underlying": "NVDA", "spot": 145.0, "run": 1} for r in results)


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-02")
async def test_t1_f_u1_02_04_us_pubsub_channels_disjoint_from_ashare() -> None:
    """T1-F-U1-02-04: pgc:us:ticks|flow|alerts deliver strictly to matching channels without CN_A leak."""
    from app.infra.redis_client import INTRADAY_EVENTS_CHANNEL, RedisRuntime

    rt = RedisRuntime("")
    received: dict[str, list[dict[str, Any]]] = {
        "pgc:us:ticks": [],
        "pgc:us:flow": [],
        "pgc:us:alerts": [],
        INTRADAY_EVENTS_CHANNEL: [],
    }

    async def _listen(ch: str) -> None:
        async for ev in rt.subscribe_events(channel=ch):
            received[ch].append(ev)
            if len(received[ch]) >= 1:
                break

    tasks = [
        asyncio.create_task(_listen("pgc:us:ticks")),
        asyncio.create_task(_listen("pgc:us:flow")),
        asyncio.create_task(_listen("pgc:us:alerts")),
        asyncio.create_task(_listen(INTRADAY_EVENTS_CHANNEL)),
    ]
    await asyncio.sleep(0.05)
    rt.publish_event({"type": "us_tick", "symbol": "SPY"}, channel="pgc:us:ticks")
    rt.publish_event({"type": "us_flow", "symbol": "NVDA"}, channel="pgc:us:flow")
    rt.publish_event({"type": "rule_triggered", "rule_id": "r1"}, channel="pgc:us:alerts")

    await asyncio.wait_for(asyncio.gather(*tasks[:3]), timeout=3.0)
    await asyncio.sleep(0.05)
    tasks[3].cancel()
    try:
        await tasks[3]
    except asyncio.CancelledError:
        pass

    assert received["pgc:us:ticks"] == [{"type": "us_tick", "symbol": "SPY"}]
    assert received["pgc:us:flow"] == [{"type": "us_flow", "symbol": "NVDA"}]
    assert received["pgc:us:alerts"] == [{"type": "rule_triggered", "rule_id": "r1"}]
    assert received[INTRADAY_EVENTS_CHANNEL] == []


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-02")
def test_t1_f_u1_02_05_us_flow_recent_ring_storage() -> None:
    """T1-F-U1-02-05: pgc:us:flow:recent stores recent OptionFlowEvent items for filtered retrieval."""
    from app.infra.redis_client import RedisRuntime

    rt = RedisRuntime("")
    events = [
        {"occ_symbol": "O:NVDA261218C00150000", "underlying": "NVDA", "notional": 600000.0, "sentiment": "BULLISH"},
        {"occ_symbol": "O:SPY261218P00590000", "underlying": "SPY", "notional": 396000.0, "sentiment": "BEARISH"},
    ]
    rt.set_json("pgc:us:flow:recent", events, ttl_seconds=300)
    loaded = rt.get_json("pgc:us:flow:recent")
    assert isinstance(loaded, list) and len(loaded) == 2
    nvda_only = [e for e in loaded if e["underlying"] == "NVDA"]
    assert len(nvda_only) == 1 and nvda_only[0]["sentiment"] == "BULLISH"


# =============================================================================
# F-U1-03: Independent US DuckDB & Parquet (5 tests)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-03")
def test_t1_f_u1_03_01_init_independent_us_duckdb(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-03-01: US DuckDB initializes in isolated file with all 5 OLAP tables without touching A-share DuckDB."""
    from app.storage.us_duckdb_client import US_OLAP_TABLES, UsDuckDBClient

    us_db_path = e2e_tmp_env["us_duckdb_path"]
    cn_db_path = e2e_tmp_env["duckdb_path"]
    assert not cn_db_path.exists()

    us_db = UsDuckDBClient(us_db_path, parquet_dir=e2e_tmp_env["us_parquet_dir"])
    try:
        assert us_db_path.is_file()
        assert not cn_db_path.exists()
        tables = {
            r["table_name"]
            for r in us_db.fetchall_dicts(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main'"
            )
        }
        assert US_OLAP_TABLES.issubset(tables)
    finally:
        us_db.close()


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-03")
def test_t1_f_u1_03_02_write_and_query_us_bars(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-03-02: Write and query US daily and intraday bars ordered by timestamp."""
    from app.storage.us_duckdb_client import UsDuckDBClient

    quotes_fx = load_fixture("massive_starter_quotes.json")
    assert isinstance(quotes_fx, dict)
    bars = quotes_fx["bars_daily_nvda"]

    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    try:
        rows = [
            (
                b["trade_date"],
                "NVDA",
                float(b["open"]),
                float(b["high"]),
                float(b["low"]),
                float(b["close"]),
                float(b["open"]),
                0.0,
                int(b["volume"]),
                float(b["close"]),
                100,
            )
            for b in bars
        ]
        us_db.executemany(
            "INSERT OR REPLACE INTO us_underlying_daily "
            "(trade_date, symbol, open, high, low, close, prev_close, pct_chg, volume, vwap, transactions) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        loaded = us_db.fetchall_dicts(
            "SELECT trade_date, symbol, open, high, low, close, volume "
            "FROM us_underlying_daily WHERE symbol = ? ORDER BY trade_date ASC LIMIT 10",
            ["NVDA"],
        )
        assert len(loaded) == len(bars)
        closes = [float(b["close"]) for b in loaded]
        assert closes[-1] == pytest.approx(145.0)
        assert_no_nan_inf(loaded, "us_bars")
    finally:
        us_db.close()


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-03")
def test_t1_f_u1_03_03_archive_eod_chain_writes_duckdb_and_parquet(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-03-03: Archiving EOD option chain writes both DuckDB and monthly Parquet partition."""
    from app.storage.us_duckdb_client import UsDuckDBClient

    chain_fx = load_fixture("massive_starter_chain_nvda.json")
    assert isinstance(chain_fx, dict)
    contracts = chain_fx["contracts"]

    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    try:
        rows = [
            (
                "2026-12-01",
                "NVDA",
                c["expiration"],
                c["occ_symbol"],
                c["option_type"],
                float(c["strike"]),
                float(c["bid"]),
                float(c["ask"]),
                float(c["mid"]),
                float(c["last"]),
                int(c["volume"]),
                int(c["open_interest"]),
                float(c["iv"]),
                float(c["delta"]),
                float(c["gamma"]),
                float(c["theta"]),
                float(c["vega"]),
                float(chain_fx["spot_price"]),
                True,
            )
            for c in contracts
        ]
        us_db.executemany(
            "INSERT OR REPLACE INTO us_option_chain_eod "
            "(trade_date, underlying, expiration, occ_symbol, contract_type, strike, "
            "bid, ask, mid, last, volume, open_interest, implied_volatility, delta, gamma, theta, vega, spot_price, is_delayed) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        pq_path = us_db.export_month_parquet("us_option_chain_eod", "2026-12")
        assert pq_path is not None and pq_path.is_file()

        stored = us_db.fetchall_dicts(
            "SELECT * FROM us_option_chain_eod WHERE trade_date = '2026-12-01' AND underlying = 'NVDA'"
        )
        assert len(stored) == len(contracts)

        pq_rows = us_db.read_parquet_table(
            "us_option_chain_eod",
            month_ym="2026-12",
            where_sql="underlying = ?",
            params=["NVDA"],
        )
        assert len(pq_rows) == len(contracts)
        parquet_files = list(Path(e2e_tmp_env["us_parquet_dir"]).rglob("*.parquet"))
        assert any("2026-12.parquet" in str(p) for p in parquet_files)
    finally:
        us_db.close()


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-03")
def test_t1_f_u1_03_04_252d_iv_rank_calculation(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-03-04: 252 trading days of IV history (0.30..0.80, current=0.55) in us_iv_history_daily yields IVR=50.0."""
    from app.storage.us_duckdb_client import UsDuckDBClient

    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    try:
        base_dt = datetime(2026, 1, 1).date()
        rows: list[tuple[Any, ...]] = []
        for idx in range(252):
            day_str = (base_dt + timedelta(days=idx)).isoformat()
            if idx == 0:
                iv = 0.30
            elif idx == 250:
                iv = 0.80
            elif idx == 251:
                iv = 0.55
            else:
                iv = 0.45
            rows.append((day_str, "NVDA", iv, 50.0 if idx == 251 else 0.0, 50.0, 0.40, 145.0))
        us_db.executemany(
            "INSERT OR REPLACE INTO us_iv_history_daily "
            "(trade_date, underlying, atm_iv_30d, iv_rank_252d, iv_percentile_252d, hv_20d, spot_close) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        stats = us_db.fetchone_dict(
            "SELECT MIN(atm_iv_30d) AS iv_min, MAX(atm_iv_30d) AS iv_max, "
            "ARG_MAX(atm_iv_30d, trade_date) AS iv_cur "
            "FROM us_iv_history_daily WHERE underlying = 'NVDA'"
        )
        assert stats is not None
        span = float(stats["iv_max"]) - float(stats["iv_min"])
        ivr = ((float(stats["iv_cur"]) - float(stats["iv_min"])) / span) * 100.0
        assert ivr == pytest.approx(50.0, abs=0.5)
    finally:
        us_db.close()


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-03")
def test_t1_f_u1_03_05_historical_gex_trajectory_roundtrip(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-03-05: Historical GEX trajectory writes and queries accurately in DuckDB and Parquet."""
    from app.storage.us_duckdb_client import UsDuckDBClient

    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    try:
        us_db.execute(
            "INSERT OR REPLACE INTO us_gex_history_daily "
            "(trade_date, underlying, spot_close, total_net_gex, zero_gamma_flip, call_wall, put_wall, max_pain, total_call_oi, total_put_oi) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ["2026-12-01", "NVDA", 145.0, 4200000.0, 141.5, 155.0, 135.0, 145.0, 180000, 160000],
        )
        pq_path = us_db.export_month_parquet("us_gex_history_daily", "2026-12")
        assert pq_path is not None and pq_path.is_file()
        rows = us_db.fetchall_dicts(
            "SELECT * FROM us_gex_history_daily WHERE underlying = 'NVDA' ORDER BY trade_date DESC LIMIT 10"
        )
        assert len(rows) == 1
        assert float(rows[0]["call_wall"]) == pytest.approx(155.0)
        assert float(rows[0]["put_wall"]) == pytest.approx(135.0)
        assert float(rows[0]["max_pain"]) == pytest.approx(145.0)
        pq_rows = us_db.read_parquet_table("us_gex_history_daily", month_ym="2026-12")
        assert len(pq_rows) == 1
    finally:
        us_db.close()


# =============================================================================
# F-U1-04: USMarketAdapter & MassiveAdapter (5 tests)
# =============================================================================


def _build_massive_mock_client(expirations: list[str] | None = None) -> httpx.Client:
    """Build an httpx.Client backed by MockTransport serving E2E Massive fixtures."""
    quotes_fx = load_fixture("massive_starter_quotes.json")
    chain_fx = load_fixture("massive_starter_chain_nvda.json")
    assert isinstance(quotes_fx, dict) and isinstance(chain_fx, dict)
    sample_ns = int(datetime.fromisoformat(quotes_fx["as_of_utc"]).timestamp()) * 1_000_000_000

    ny_today = datetime.now(ZoneInfo("America/New_York")).date()
    if expirations is None:
        days_to_fri = (4 - ny_today.weekday()) % 7 or 7
        weekly = ny_today + timedelta(days=days_to_fri)
        # Pick a 3rd Friday in next month for monthly tag
        next_m_1st = (ny_today.replace(day=28) + timedelta(days=4)).replace(day=1)
        first_fri = next_m_1st + timedelta(days=(4 - next_m_1st.weekday()) % 7)
        third_fri = first_fri + timedelta(days=14)
        expirations = [ny_today.isoformat(), weekly.isoformat(), third_fri.isoformat()]

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/v2/snapshot/locale/us/markets/stocks/tickers/"):
            sym = path.rsplit("/", 1)[-1].upper()
            q = quotes_fx["quotes"].get(sym, quotes_fx["quotes"]["NVDA"])
            return httpx.Response(
                200,
                json={
                    "status": "OK",
                    "delayed": True,
                    "ticker": {
                        "ticker": sym,
                        "todaysChange": q["change"],
                        "todaysChangePerc": q["change_pct"],
                        "updated": sample_ns,
                        "day": {"o": q["open"], "h": q["high"], "l": q["low"], "c": q["price"], "v": q["volume"]},
                        "prevDay": {"c": q["prev_close"]},
                        "lastTrade": {"p": q["price"], "t": sample_ns},
                        "lastQuote": {"p": q["price"] - 0.02, "P": q["price"] + 0.02, "t": sample_ns},
                    },
                },
            )
        if path.startswith("/v2/aggs/ticker/") and "/range/" in path:
            sym = path.split("/")[4].upper()
            raw_bars = quotes_fx["bars_daily_spy"] if sym == "SPY" else quotes_fx["bars_daily_nvda"]
            results = []
            for b in raw_bars:
                dt = datetime.fromisoformat(b["trade_date"]).replace(hour=16, tzinfo=ZoneInfo("America/New_York"))
                results.append(
                    {
                        "o": b["open"],
                        "h": b["high"],
                        "l": b["low"],
                        "c": b["close"],
                        "v": b["volume"],
                        "t": int(dt.timestamp() * 1000),
                    }
                )
            return httpx.Response(200, json={"status": "OK", "ticker": sym, "results": results})
        if path == "/v3/reference/options/contracts":
            ul = str(request.url.params.get("underlying_ticker") or "NVDA").upper()
            results = [
                {
                    "ticker": f"O:{ul}{exp.replace('-', '')[2:]}C00150000",
                    "underlying_ticker": ul,
                    "contract_type": "call",
                    "expiration_date": exp,
                    "strike_price": 150.0,
                }
                for exp in expirations
            ]
            return httpx.Response(200, json={"status": "OK", "results": results})
        if path.startswith("/v3/snapshot/options/"):
            ul = path.rsplit("/", 1)[-1].upper()
            exp_param = str(request.url.params.get("expiration_date") or expirations[0])
            results = []
            expiry_code = datetime.fromisoformat(exp_param).strftime("%y%m%d")
            for c in chain_fx["contracts"]:
                results.append(
                    {
                        "details": {
                            "ticker": f"O:{ul}{expiry_code}{c['occ_symbol'][-9:]}",
                            "contract_type": c["option_type"],
                            "expiration_date": exp_param,
                            "strike_price": c["strike"],
                        },
                        "underlying_asset": {"ticker": ul, "price": chain_fx["spot_price"]},
                        "day": {"close": c["last"], "volume": c["volume"]},
                        "last_quote": {"bid": c["bid"], "ask": c["ask"], "last_updated": sample_ns},
                        "last_trade": {"price": c["last"], "sip_timestamp": sample_ns},
                        "open_interest": c["open_interest"],
                        "implied_volatility": c["iv"],
                        "greeks": {"delta": c["delta"], "gamma": c["gamma"], "theta": c["theta"], "vega": c["vega"]},
                    }
                )
            return httpx.Response(200, json={"status": "OK", "results": results})
        return httpx.Response(404, json={"status": "NOT_FOUND"})

    return httpx.Client(transport=httpx.MockTransport(_handler))


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-04")
def test_t1_f_u1_04_01_starter_quote_delayed_metadata_and_fixture(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-04-01: Starter mode returns NVDA quote with is_delayed=True, delay_minutes=15."""
    from app.config import Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from pydantic import SecretStr

    settings = Settings(massive_api_key=SecretStr("dummy_starter_test_key"), massive_tier="starter")
    http_client = _build_massive_mock_client()
    adapter = MassiveAdapter(settings=settings, http_client=http_client)
    try:
        quote = adapter.get_underlying_quote("NVDA")
        assert quote.symbol == "NVDA"
        assert quote.is_delayed is True
        assert quote.delay_minutes == 15
        assert quote.source_mode == "starter_delayed"
        assert float(quote.price) == pytest.approx(145.0)
        assert_no_nan_inf(quote, "starter_quote")
    finally:
        adapter.close()
        http_client.close()


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-04")
def test_t1_f_u1_04_02_get_underlying_bars_sorted_ohlcv(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-04-02: get_underlying_bars returns sorted OHLCV sequence."""
    from app.config import Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from pydantic import SecretStr

    settings = Settings(massive_api_key=SecretStr("dummy_starter_test_key"), massive_tier="starter")
    http_client = _build_massive_mock_client()
    adapter = MassiveAdapter(settings=settings, http_client=http_client)
    try:
        bars = adapter.get_underlying_bars("SPY", period="day", limit=30)
        assert len(bars) >= 3
        timestamps = [b.timestamp for b in bars]
        assert timestamps == sorted(timestamps)
        for b in bars:
            assert float(b.high) >= float(b.low)
        assert_no_nan_inf(bars, "starter_bars")
    finally:
        adapter.close()
        http_client.close()


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-04")
def test_t1_f_u1_04_03_get_option_expirations_tagged(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-04-03: get_option_expirations returns tagged 0DTE/weekly/monthly expirations."""
    from app.config import Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from pydantic import SecretStr

    settings = Settings(massive_api_key=SecretStr("dummy_starter_test_key"), massive_tier="starter")
    http_client = _build_massive_mock_client()
    adapter = MassiveAdapter(settings=settings, http_client=http_client)
    try:
        exps = adapter.get_option_expirations("SPY")
        assert len(exps) >= 2
        assert any(e.is_0dte for e in exps)
        assert any(e.is_monthly for e in exps)
        assert all(e.contract_count >= 1 for e in exps)
        assert_no_nan_inf(exps, "expirations")
    finally:
        adapter.close()
        http_client.close()


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-04")
def test_t1_f_u1_04_04_get_option_chain_nvda_valid_occ(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-04-04: get_option_chain returns Calls & Puts with valid OCC symbols and Greeks."""
    from app.config import Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from pydantic import SecretStr

    settings = Settings(massive_api_key=SecretStr("dummy_starter_test_key"), massive_tier="starter")
    http_client = _build_massive_mock_client()
    adapter = MassiveAdapter(settings=settings, http_client=http_client)
    try:
        exps = adapter.get_option_expirations("NVDA")
        first_exp = exps[0].expiration
        chain = adapter.get_option_chain("NVDA", first_exp)
        assert len(chain.calls) >= 1 and len(chain.puts) >= 1
        for c in (*chain.calls, *chain.puts):
            assert validate_occ_symbol(c.occ_symbol), f"Invalid OCC symbol {c.occ_symbol!r}"
        assert_no_nan_inf(chain, "nvda_chain")
    finally:
        adapter.close()
        http_client.close()


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-04")
async def test_t1_f_u1_04_05_advanced_live_stream_events(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-04-05: Mocked Advanced mode stream_live_events yields real OPRA frames with is_delayed=False."""
    from app.config import Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from pydantic import SecretStr

    ws_fx = load_fixture("massive_advanced_ws_events.json")
    assert isinstance(ws_fx, dict)
    raw_trades = [ev for ev in ws_fx["events"] if ev.get("ev") == "T"]
    stop_event = asyncio.Event()

    class _FakeWs:
        def __init__(self) -> None:
            self._queue: list[str] = [
                json.dumps([{"ev": "status", "status": "auth_success", "message": "authenticated"}]),
                json.dumps(raw_trades),
            ]

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def send(self, _msg: str) -> None:
            return None

        async def recv(self) -> str:
            if self._queue:
                return self._queue.pop(0)
            stop_event.set()
            await asyncio.sleep(0.01)
            return "[]"

    settings = Settings(massive_api_key=SecretStr("dummy_advanced_test_token"), massive_tier="advanced")
    adapter = MassiveAdapter(settings=settings, ws_connect_fn=lambda _url: _FakeWs())
    try:
        events_out = []
        async for ev in adapter.stream_live_events(["NVDA", "SPY"], stop_event=stop_event):
            events_out.append(ev)
        assert len(events_out) == len(raw_trades)
        first = events_out[0]
        assert first.is_delayed is False
        assert first.delay_minutes == 0
        assert first.source_mode == "advanced_live"
        assert validate_occ_symbol(first.symbol)
    finally:
        adapter.close()


# =============================================================================
# F-U1-05: Elite Pool & Admin RBAC Seed/Service (5 tests)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-05")
def test_t1_f_u1_05_01_public_get_universe_seeded_20_to_30(e2e_api_client: Any) -> None:
    """T1-F-U1-05-01: Guest GET /api/v1/us/universe returns 200 with 20-30 seeded core symbols."""
    resp = e2e_api_client.get("/api/v1/us/universe")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    items = data if isinstance(data, list) else data.get("items", data.get("symbols", []))
    assert 20 <= len(items) <= 30, f"Expected 20-30 elite pool symbols, got {len(items)}"
    symbols = {item["symbol"] for item in items}
    for required in ("SPY", "QQQ", "IWM", "NVDA", "BABA"):
        assert required in symbols, f"Missing required elite pool symbol {required}"
    for item in items:
        assert {"symbol", "name_cn", "sector", "asset_class", "enabled", "sort_order"}.issubset(item.keys())


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-05")
def test_t1_f_u1_05_02_admin_post_universe_adds_symbol(e2e_api_client: Any) -> None:
    """T1-F-U1-05-02: Admin POST /api/v1/us/universe adds unseeded SOFI and subsequent GET includes it."""
    admin = login_admin(e2e_api_client)
    try:
        resp = e2e_api_client.post(
            "/api/v1/us/universe",
            json={
                "symbol": "SOFI",
                "name_cn": "SoFi金融",
                "sector": "金融科技",
                "asset_class": "EQUITY",
                "enabled": True,
                "sort_order": 95,
            },
            headers=admin["headers"],
        )
        assert resp.status_code in (200, 201), resp.text
        listed = e2e_api_client.get("/api/v1/us/universe").json()
        items = listed if isinstance(listed, list) else listed.get("items", listed.get("symbols", []))
        assert any(it["symbol"] == "SOFI" for it in items)
    finally:
        del_resp = e2e_api_client.delete("/api/v1/us/universe/SOFI", headers=admin["headers"])
        assert del_resp.status_code in (200, 204, 404), del_resp.text


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-05")
def test_t1_f_u1_05_03_admin_patch_universe_updates_symbol(e2e_api_client: Any) -> None:
    """T1-F-U1-05-03: Admin PATCH /api/v1/us/universe/{symbol} updates sort_order/enabled immediately."""
    admin = login_admin(e2e_api_client)
    try:
        e2e_api_client.post(
            "/api/v1/us/universe",
            json={"symbol": "SOFI", "name_cn": "SoFi金融", "sector": "金融科技", "asset_class": "EQUITY", "sort_order": 90},
            headers=admin["headers"],
        )
        patch = e2e_api_client.patch(
            "/api/v1/us/universe/SOFI",
            json={"sort_order": 99, "enabled": False},
            headers=admin["headers"],
        )
        assert patch.status_code == 200, patch.text
        listed = e2e_api_client.get("/api/v1/us/universe?include_disabled=true", headers=admin["headers"]).json()
        items = listed if isinstance(listed, list) else listed.get("items", listed.get("symbols", []))
        sofi = next(it for it in items if it["symbol"] == "SOFI")
        assert sofi["sort_order"] == 99
        assert sofi["enabled"] is False
    finally:
        del_resp = e2e_api_client.delete("/api/v1/us/universe/SOFI", headers=admin["headers"])
        assert del_resp.status_code in (200, 204, 404), del_resp.text


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-05")
def test_t1_f_u1_05_04_admin_delete_universe_removes_symbol(e2e_api_client: Any) -> None:
    """T1-F-U1-05-04: Admin DELETE /api/v1/us/universe/{symbol} removes symbol cleanly."""
    admin = login_admin(e2e_api_client)
    e2e_api_client.post(
        "/api/v1/us/universe",
        json={"symbol": "ORCL", "name_cn": "甲骨文", "sector": "企业软件", "asset_class": "EQUITY", "sort_order": 91},
        headers=admin["headers"],
    )
    del_resp = e2e_api_client.delete("/api/v1/us/universe/ORCL", headers=admin["headers"])
    assert del_resp.status_code == 200, del_resp.text
    listed = e2e_api_client.get("/api/v1/us/universe?include_disabled=true", headers=admin["headers"]).json()
    items = listed if isinstance(listed, list) else listed.get("items", listed.get("symbols", []))
    assert all(it["symbol"] != "ORCL" for it in items)


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-05")
def test_t1_f_u1_05_05_universe_symbol_case_normalization(e2e_api_client: Any) -> None:
    """T1-F-U1-05-05: Lowercase US ticker 'orcl' normalizes to 'ORCL' without .SH/.SZ suffix."""
    admin = login_admin(e2e_api_client)
    try:
        resp = e2e_api_client.post(
            "/api/v1/us/universe",
            json={"symbol": "orcl", "name_cn": "甲骨文", "sector": "企业软件", "asset_class": "EQUITY", "sort_order": 92},
            headers=admin["headers"],
        )
        assert resp.status_code in (200, 201), resp.text
        body = resp.json()
        sym = body.get("symbol") or body.get("item", {}).get("symbol")
        assert sym == "ORCL"
        assert not str(sym).endswith((".SH", ".SZ"))
    finally:
        del_resp = e2e_api_client.delete("/api/v1/us/universe/ORCL", headers=admin["headers"])
        assert del_resp.status_code in (200, 204, 404), del_resp.text


# =============================================================================
# F-U1-06: quant-worker-us & NY Market Session State Machine (5 tests)
# =============================================================================


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-06")
def test_t1_f_u1_06_01_ny_session_edt_summer_regular() -> None:
    """T1-F-U1-06-01: 2026-07-15 10:30 ET (EDT UTC-4) -> REGULAR, BJT 22:30 (+12h)."""
    from worker.us_session import get_us_market_session

    dt = datetime(2026, 7, 15, 10, 30, 0, tzinfo=ZoneInfo("America/New_York"))
    state = get_us_market_session(dt)
    assert state.session == "REGULAR"
    assert state.is_dst is True
    assert state.timezone_abbr == "EDT"
    assert "22:30" in state.bjt_time_str
    assert state.is_market_open is True


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-06")
def test_t1_f_u1_06_02_ny_session_est_winter_regular() -> None:
    """T1-F-U1-06-02: 2026-12-01 10:30 ET (EST UTC-5) -> REGULAR, BJT 23:30 (+13h)."""
    from worker.us_session import get_us_market_session

    dt = datetime(2026, 12, 1, 10, 30, 0, tzinfo=ZoneInfo("America/New_York"))
    state = get_us_market_session(dt)
    assert state.session == "REGULAR"
    assert state.is_dst is False
    assert state.timezone_abbr == "EST"
    assert "23:30" in state.bjt_time_str


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-06")
def test_t1_f_u1_06_03_ny_session_all_intraday_stages() -> None:
    """T1-F-U1-06-03: Verifies PRE_MARKET, INDEX_EXTENDED (16:05 ET), AFTER_HOURS, CLOSED."""
    from worker.us_session import get_us_market_session

    ny = ZoneInfo("America/New_York")
    cases = [
        (datetime(2026, 12, 1, 8, 15, tzinfo=ny), "PRE_MARKET"),
        (datetime(2026, 12, 1, 16, 5, tzinfo=ny), "INDEX_EXTENDED"),
        (datetime(2026, 12, 1, 17, 30, tzinfo=ny), "AFTER_HOURS"),
        (datetime(2026, 12, 1, 21, 0, tzinfo=ny), "CLOSED"),
    ]
    for dt, expected in cases:
        assert get_us_market_session(dt).session == expected


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-06")
async def test_t1_f_u1_06_04_worker_ingestion_cycle_populates_redis(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-06-04: One quant-worker-us cycle writes pgc:us:quote/chain/structure and publishes tick."""
    from app.config import DEFAULT_SCHEMA_PATH, Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from app.engines.us_options.gex_engine import compute_gex_structure
    from app.infra.redis_client import RedisRuntime
    from app.storage.duckdb_client import DuckDBClient
    from app.storage.us_duckdb_client import UsDuckDBClient
    from pydantic import SecretStr
    from worker.us_main import UsWorkerHooks, run_us_once

    rt = RedisRuntime("")
    db = DuckDBClient(e2e_tmp_env["duckdb_path"], DEFAULT_SCHEMA_PATH)
    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    settings = Settings(massive_api_key=SecretStr("dummy_worker_key"), massive_tier="starter")
    http_client = _build_massive_mock_client()
    adapter = MassiveAdapter(settings=settings, http_client=http_client)
    ticks_seen: list[dict[str, Any]] = []

    async def _collect() -> None:
        async for ev in rt.subscribe_events(channel="pgc:us:ticks"):
            ticks_seen.append(ev)
            break

    listener = asyncio.create_task(_collect())
    await asyncio.sleep(0.05)
    try:
        db.executemany(
            "INSERT OR REPLACE INTO us_universe_symbols (symbol, name_cn, sector, asset_class, enabled, sort_order) "
            "VALUES (?, ?, ?, ?, TRUE, ?)",
            [("NVDA", "英伟达", "算力芯片", "EQUITY", 1), ("SPY", "标普500", "指数ETF", "ETF", 2)],
        )
        hooks = UsWorkerHooks(
            on_chain_snapshot=lambda ch, _sess: compute_gex_structure(
                spot=ch.spot_price, contracts=[*ch.calls, *ch.puts], expiration_filter=ch.expiration
            ).model_dump()
        )
        ny_open = datetime(2026, 12, 1, 10, 30, tzinfo=ZoneInfo("America/New_York"))
        summary = run_us_once(
            db,
            us_db,
            settings,
            adapter=adapter,
            redis_runtime=rt,
            hooks=hooks,
            now_utc=ny_open,
        )
        await asyncio.wait_for(listener, timeout=3.0)
        assert summary["skipped"] is False
        assert summary["quotes_updated"] == 2
        assert rt.get_json("pgc:us:quote:NVDA") is not None
        assert rt.get_json("pgc:us:structure:NVDA") is not None
        assert len(ticks_seen) == 1
    finally:
        if not listener.done():
            listener.cancel()
            try:
                await listener
            except asyncio.CancelledError:
                pass
        adapter.close()
        http_client.close()
        us_db.close()
        db.close()


@pytest.mark.tier1
@pytest.mark.live
@pytest.mark.feature("F-U1-06")
def test_t1_f_u1_06_05_worker_eod_archive_and_compose_service(e2e_tmp_env: dict[str, Any]) -> None:
    """T1-F-U1-06-05: EOD cycle archives Parquet/DuckDB and docker-compose.yml defines quant-worker-us."""
    from app.config import Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from app.storage.us_duckdb_client import UsDuckDBClient
    from pydantic import SecretStr
    from worker.us_main import _archive_eod_snapshot

    compose_text = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "quant-worker-us" in compose_text
    assert "us_main" in compose_text

    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    settings = Settings(massive_api_key=SecretStr("dummy_worker_key"), massive_tier="starter")
    http_client = _build_massive_mock_client()
    adapter = MassiveAdapter(settings=settings, http_client=http_client)
    try:
        quote = adapter.get_underlying_quote("NVDA")
        exps = adapter.get_option_expirations("NVDA")
        chain = adapter.get_option_chain("NVDA", exps[0].expiration)
        wrong = _archive_eod_snapshot(us_db, "2026-12-02", [quote], [chain])
        assert wrong["daily_rows"] == wrong["chain_rows"] == 0
        assert quote.timestamp_et[:10] == chain.trade_date == "2026-12-01"
        counts = _archive_eod_snapshot(us_db, "2026-12-01", [quote], [chain], adapter=adapter)
        assert counts["daily_rows"] == 1
        assert counts["chain_rows"] >= 4
        parquet_files = list(Path(e2e_tmp_env["us_parquet_dir"]).rglob("*.parquet"))
        assert len(parquet_files) >= 2
    finally:
        adapter.close()
        http_client.close()
        us_db.close()
