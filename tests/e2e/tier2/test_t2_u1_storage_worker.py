"""Tier 2 Boundary, Corner & Negative Tests — Phase U1 (F-U1-01 .. F-U1-06, 30 tests)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Self
from zoneinfo import ZoneInfo

import httpx
import pytest

from helpers.auth_helpers import login_admin, register_trader
from helpers.contract_helpers import (
    assert_no_nan_inf,
    load_fixture,
    validate_occ_symbol,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def _get(obj: Any, *names: str) -> Any:
    if isinstance(obj, dict):
        for n in names:
            if n in obj:
                return obj[n]
    for n in names:
        if hasattr(obj, n):
            return getattr(obj, n)
    raise KeyError(f"Missing {names} on {obj!r}")


# =============================================================================
# F-U1-01: Alembic 0002 & Dual-Layer Storage Sync (5 boundary/negative tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-01")
def test_t2_f_u1_01_01_alembic_0002_idempotent_downgrade_and_reupgrade(
    e2e_tmp_env: dict[str, Any],
) -> None:
    """T2-F-U1-01-01: 0002 upgrade -> downgrade 0001 -> upgrade head compiles/runs cleanly."""
    from alembic.config import Config
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_mock_engine

    quant_api_dir = REPO_ROOT / "services" / "quant-api"
    alembic_cfg = Config(str(quant_api_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(quant_api_dir / "migrations"))
    script = ScriptDirectory.from_config(alembic_cfg)
    rev_0002 = next(r for r in script.walk_revisions() if r.revision.startswith("0002"))

    def _run_step(fn: Any) -> str:
        stmts: list[str] = []

        def _dump(sql: Any, *multiparams: Any, **params: Any) -> None:
            stmts.append(str(sql.compile(dialect=mock_engine.dialect)))

        mock_engine = create_mock_engine("postgresql+psycopg://", _dump)
        ctx = MigrationContext.configure(mock_engine.connect())
        with Operations.context(ctx):
            fn()
        return "\n".join(stmts).lower()

    up_1 = _run_step(rev_0002.module.upgrade)
    down_1 = _run_step(rev_0002.module.downgrade)
    up_2 = _run_step(rev_0002.module.upgrade)

    for tbl in ("us_universe_symbols", "us_option_strategies", "us_option_positions"):
        assert tbl in up_1
        assert "drop table" in down_1 and tbl in down_1
        assert tbl in up_2
    assert up_1 == up_2


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-01")
def test_t2_f_u1_01_02_max_length_occ_symbol_and_boundaries(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U1-01-02: 22-23 char OCC codes and 32-char boundary store cleanly; >23 fails OCC validation."""
    from app.config import DEFAULT_SCHEMA_PATH
    from app.storage.duckdb_client import DuckDBClient

    fx = load_fixture("occ_contract_vectors.json")
    assert isinstance(fx, dict)
    for item in fx["valid_occ"]:
        assert validate_occ_symbol(item["symbol"]) is True
        assert len(item["symbol"]) == item["length"]
    for bad in fx["invalid_occ"]:
        assert validate_occ_symbol(bad) is False

    occ_22 = "O:BRK.B261218C00450000"
    sym_32 = "O:ABCDEF261218C00100000_BOUND32_"[:32]
    assert len(sym_32) == 32

    db = DuckDBClient(e2e_tmp_env["duckdb_path"], DEFAULT_SCHEMA_PATH)
    try:
        db.execute(
            "INSERT INTO users (user_id, username, password_hash, display_name, role, created_at) "
            "VALUES ('u_max', 'u_max', 'h', 'Max', 'trader', CURRENT_TIMESTAMP)"
        )
        db.execute(
            "INSERT INTO us_option_positions "
            "(position_id, user_id, strategy_group_id, underlying, contract_symbol, option_type, strike, expiration, side, contracts, entry_price, status) "
            "VALUES ('p22', 'u_max', '', 'BRK.B', ?, 'call', 450.0, '2026-12-18', 'BUY', 1, 2.5, 'OPEN')",
            [occ_22],
        )
        db.execute(
            "INSERT INTO us_option_positions "
            "(position_id, user_id, strategy_group_id, underlying, contract_symbol, option_type, strike, expiration, side, contracts, entry_price, status) "
            "VALUES ('p32', 'u_max', '', 'ABCDEF', ?, 'call', 100.0, '2026-12-18', 'BUY', 1, 1.0, 'OPEN')",
            [sym_32],
        )
        r22 = db.fetchone_dict("SELECT contract_symbol FROM us_option_positions WHERE position_id = 'p22'")
        r32 = db.fetchone_dict("SELECT contract_symbol FROM us_option_positions WHERE position_id = 'p32'")
        assert r22 == {"contract_symbol": occ_22}
        assert r32 == {"contract_symbol": sym_32}
    finally:
        db.close()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-01")
def test_t2_f_u1_01_03_multi_market_same_user_pk_coexistence(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U1-01-03: Composite PK (user_id, market, symbol) isolates CN_A vs US equity vs US option."""
    from app.config import DEFAULT_SCHEMA_PATH
    from app.storage.duckdb_client import DuckDBClient

    db = DuckDBClient(e2e_tmp_env["duckdb_path"], DEFAULT_SCHEMA_PATH)
    try:
        db.execute(
            "INSERT INTO users (user_id, username, password_hash, display_name, role, created_at) "
            "VALUES ('u_pk', 'u_pk', 'h', 'PK', 'trader', CURRENT_TIMESTAMP)"
        )
        db.execute(
            "INSERT INTO user_watchlists (user_id, market, asset_class, symbol, group_name) VALUES "
            "('u_pk', 'CN_A', 'EQUITY', '600519.SH', 'A股核心'), "
            "('u_pk', 'US', 'EQUITY', 'NVDA', '美股核心'), "
            "('u_pk', 'US', 'OPTION', 'O:NVDA261218C00150000', '美股期权')"
        )
        db.execute("DELETE FROM user_watchlists WHERE user_id = 'u_pk' AND market = 'US' AND symbol = 'NVDA'")
        rem = db.fetchall_dicts("SELECT market, symbol FROM user_watchlists WHERE user_id = 'u_pk' ORDER BY market")
        assert rem == [
            {"market": "CN_A", "symbol": "600519.SH"},
            {"market": "US", "symbol": "O:NVDA261218C00150000"},
        ]
    finally:
        db.close()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-01")
def test_t2_f_u1_01_04_backward_compatibility_cn_a_defaults(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U1-01-04: Legacy inserts omitting market/asset_class default to CN_A / EQUITY."""
    from app.config import DEFAULT_SCHEMA_PATH
    from app.storage.duckdb_client import DuckDBClient

    db = DuckDBClient(e2e_tmp_env["duckdb_path"], DEFAULT_SCHEMA_PATH)
    try:
        db.execute(
            "INSERT INTO users (user_id, username, password_hash, display_name, role, created_at) "
            "VALUES ('u_leg', 'u_leg', 'h', 'Legacy', 'trader', CURRENT_TIMESTAMP)"
        )
        db.execute(
            "INSERT INTO monitor_rules (rule_id, user_id, symbol, name, rule_type, threshold, enabled, note, created_at) "
            "VALUES ('r_leg', 'u_leg', '000001.SZ', '平安突破', 'PRICE_ABOVE', 12.0, TRUE, 'legacy', CURRENT_TIMESTAMP)"
        )
        row = db.fetchone_dict("SELECT market, asset_class FROM monitor_rules WHERE rule_id = 'r_leg'")
        assert row == {"market": "CN_A", "asset_class": "EQUITY"}
    finally:
        db.close()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-01")
def test_t2_f_u1_01_05_postgres_upsert_conflict_keys_new_tables() -> None:
    """T2-F-U1-01-05: _OLTP_CONFLICT_KEYS and translate_duckdb_sql_to_postgres handle all 3 new US tables."""
    from app.infra.oltp_store import (
        _OLTP_CONFLICT_KEYS,
        translate_duckdb_sql_to_postgres,
    )

    for tbl in ("us_universe_symbols", "us_option_strategies", "us_option_positions"):
        assert tbl in _OLTP_CONFLICT_KEYS

    sql_univ = "INSERT OR REPLACE INTO us_universe_symbols (symbol, name_cn, enabled) VALUES (?, ?, ?)"
    pg_u, _ = translate_duckdb_sql_to_postgres(sql_univ, ["NVDA", "英伟达", True])
    assert "ON CONFLICT (symbol) DO UPDATE SET" in pg_u

    sql_pos = "INSERT OR REPLACE INTO us_option_positions (position_id, status) VALUES (?, ?)"
    pg_p, _ = translate_duckdb_sql_to_postgres(sql_pos, ["p1", "CLOSED"])
    assert "ON CONFLICT (position_id) DO UPDATE SET" in pg_p


# =============================================================================
# F-U1-02: US Redis Namespace & Pub/Sub (5 boundary/negative tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-02")
def test_t2_f_u1_02_01_ttl_expiration_returns_none() -> None:
    """T2-F-U1-02-01: Expired pgc:us:quote:* key returns None."""
    from app.infra.redis_client import RedisRuntime

    rt = RedisRuntime("")
    rt.set_json("pgc:us:quote:TSLA", {"price": 348.6}, ttl_seconds=1.0)
    assert rt.get_json("pgc:us:quote:TSLA") == {"price": 348.6}
    time.sleep(1.1)
    assert rt.get_json("pgc:us:quote:TSLA") is None


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-02")
def test_t2_f_u1_02_02_single_flight_exception_not_cached_and_lock_released() -> None:
    """T2-F-U1-02-02: Upstream exception in single_flight does not cache None and releases lock."""
    from app.infra.redis_client import RedisRuntime

    rt = RedisRuntime("")

    def failing_loader() -> dict[str, Any]:
        raise RuntimeError("upstream timeout")

    with pytest.raises(RuntimeError, match="upstream timeout"):
        rt.single_flight("pgc:us:sf:chain:TSLA", failing_loader, ttl_seconds=30)

    assert rt.get_json("pgc:us:sf:chain:TSLA") is None
    recovered = rt.single_flight("pgc:us:sf:chain:TSLA", lambda: {"ok": True}, ttl_seconds=30)
    assert recovered == {"ok": True}


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-02")
def test_t2_f_u1_02_03_unreachable_redis_url_graceful_fallback() -> None:
    """T2-F-U1-02-03: Unreachable REDIS_URL degrades cleanly without raising on cache/pubsub."""
    from app.infra.redis_client import RedisRuntime

    rt = RedisRuntime("redis://127.0.0.1:59999/0")
    rt.set_json("pgc:us:quote:SPY", {"price": 598.42}, ttl_seconds=10)
    assert rt.get_json("pgc:us:quote:SPY") == {"price": 598.42}
    delivered = rt.publish_event({"type": "us_tick"}, channel="pgc:us:ticks")
    assert isinstance(delivered, int)


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-02")
async def test_t2_f_u1_02_04_subscriber_cancellation_cleanup_no_leak() -> None:
    """T2-F-U1-02-04: Cancelling subscribe_events cleans up _local_subs across 100 cycles."""
    from app.infra.redis_client import RedisRuntime

    rt = RedisRuntime("")
    for _ in range(100):
        async def _sub() -> None:
            async for _ev in rt.subscribe_events(channel="pgc:us:alerts"):
                break

        task = asyncio.create_task(_sub())
        await asyncio.sleep(0)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    assert len(rt._local_subs.get("pgc:us:alerts", set())) == 0


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-02")
async def test_t2_f_u1_02_05_pubsub_utf8_chinese_and_occ_payload() -> None:
    """T2-F-U1-02-05: Chinese alert text + 23-char OCC symbol preserves UTF-8 across pgc:us:alerts."""
    from app.infra.redis_client import RedisRuntime

    rt = RedisRuntime("")
    payload = {
        "type": "rule_triggered",
        "symbol": "O:ABCDEF261218C00100000",
        "message": "看涨期权隐含波动率突破阈值，注意风险与仓位管理！",
    }
    seen: list[dict[str, Any]] = []

    async def _listen() -> None:
        async for ev in rt.subscribe_events(channel="pgc:us:alerts"):
            seen.append(ev)
            break

    task = asyncio.create_task(_listen())
    await asyncio.sleep(0.02)
    rt.publish_event(payload, channel="pgc:us:alerts")
    await asyncio.wait_for(task, timeout=2.0)
    assert seen == [payload]


# =============================================================================
# F-U1-03: Independent US DuckDB & Parquet (5 boundary/negative tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-03")
def test_t2_f_u1_03_01_zero_lock_contention_with_ashare_duckdb(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U1-03-01: Concurrent open write on A-share DuckDB does not lock US DuckDB."""
    from app.config import DEFAULT_SCHEMA_PATH
    from app.storage.duckdb_client import DuckDBClient
    from app.storage.us_duckdb_client import UsDuckDBClient

    cn_db = DuckDBClient(e2e_tmp_env["duckdb_path"], DEFAULT_SCHEMA_PATH)
    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    try:
        cn_db.execute("BEGIN TRANSACTION")
        cn_db.execute(
            "INSERT INTO stock_directory (symbol, code, name, market, exchange) VALUES ('600519.SH', '600519', '贵州茅台', 'CN_A', 'SSE')"
        )
        us_db.execute(
            "INSERT OR REPLACE INTO us_underlying_daily "
            "(trade_date, symbol, open, high, low, close, prev_close, pct_chg, volume, vwap, transactions) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ["2026-12-01", "SPY", 596.0, 599.0, 594.8, 598.42, 595.1, 0.5579, 1000, 597.5, 50],
        )
        cn_db.execute("COMMIT")
        rows = us_db.fetchall_dicts("SELECT * FROM us_underlying_daily WHERE symbol = 'SPY'")
        assert len(rows) == 1
        assert float(rows[0]["close"]) == pytest.approx(598.42)
    finally:
        us_db.close()
        cn_db.close()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-03")
def test_t2_f_u1_03_02_constant_iv_history_no_zero_division(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U1-03-02: Constant 252D IV history (iv_max == iv_min) stores and queries cleanly without ZeroDivisionError."""
    from app.storage.us_duckdb_client import UsDuckDBClient

    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    try:
        base_dt = datetime(2026, 1, 1).date()
        rows = [
            ((base_dt + timedelta(days=i)).isoformat(), "SPY", 0.22, 0.0, 0.0, 0.20, 598.42)
            for i in range(60)
        ]
        us_db.executemany(
            "INSERT OR REPLACE INTO us_iv_history_daily "
            "(trade_date, underlying, atm_iv_30d, iv_rank_252d, iv_percentile_252d, hv_20d, spot_close) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        stats = us_db.fetchone_dict(
            "SELECT MIN(atm_iv_30d) AS iv_min, MAX(atm_iv_30d) AS iv_max, ARG_MAX(atm_iv_30d, trade_date) AS iv_cur "
            "FROM us_iv_history_daily WHERE underlying = 'SPY'"
        )
        assert stats is not None
        span = float(stats["iv_max"]) - float(stats["iv_min"])
        ivr = 0.0 if span <= 1e-12 else ((float(stats["iv_cur"]) - float(stats["iv_min"])) / span) * 100.0
        assert 0.0 <= ivr <= 100.0
        assert_no_nan_inf({"ivr": ivr, "stats": stats}, "constant_iv")
    finally:
        us_db.close()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-03")
def test_t2_f_u1_03_03_empty_or_single_day_iv_history_safe(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U1-03-03: Empty or 1-row IV history & missing Parquet partitions return cleanly."""
    from app.storage.us_duckdb_client import UsDuckDBClient

    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    try:
        assert us_db.fetch_scalar("SELECT COUNT(*) FROM us_iv_history_daily WHERE underlying = 'NEW_SYM'") == 0
        assert us_db.read_parquet_table("us_iv_history_daily") == []
        us_db.execute(
            "INSERT OR REPLACE INTO us_iv_history_daily "
            "(trade_date, underlying, atm_iv_30d, iv_rank_252d, iv_percentile_252d, hv_20d, spot_close) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ["2026-12-01", "NEW_SYM", 0.45, 0.0, 0.0, 0.40, 100.0],
        )
        row = us_db.fetchone_dict("SELECT * FROM us_iv_history_daily WHERE underlying = 'NEW_SYM'")
        assert row is not None and float(row["atm_iv_30d"]) == pytest.approx(0.45)
    finally:
        us_db.close()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-03")
def test_t2_f_u1_03_04_idempotent_eod_rearchive_no_duplicates(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U1-03-04: Archiving same (trade_date, underlying) twice causes zero duplicate rows."""
    from app.storage.us_duckdb_client import UsDuckDBClient

    chain_fx = load_fixture("massive_starter_chain_nvda.json")
    assert isinstance(chain_fx, dict)
    contracts = chain_fx["contracts"]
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
    sql = (
        "INSERT OR REPLACE INTO us_option_chain_eod "
        "(trade_date, underlying, expiration, occ_symbol, contract_type, strike, "
        "bid, ask, mid, last, volume, open_interest, implied_volatility, delta, gamma, theta, vega, spot_price, is_delayed) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )

    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    try:
        us_db.executemany(sql, rows)
        us_db.executemany(sql, rows)
        us_db.export_month_parquet("us_option_chain_eod", "2026-12")
        us_db.export_month_parquet("us_option_chain_eod", "2026-12")
        stored = us_db.fetchall_dicts(
            "SELECT * FROM us_option_chain_eod WHERE trade_date = '2026-12-01' AND underlying = 'NVDA'"
        )
        assert len(stored) == len(contracts)
        pq_rows = us_db.read_parquet_table("us_option_chain_eod", month_ym="2026-12")
        assert len(pq_rows) == len(contracts)
    finally:
        us_db.close()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-03")
def test_t2_f_u1_03_05_cross_month_parquet_partition_boundary(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U1-03-05: 2026-11-30 and 2026-12-01 archive into distinct monthly partitions."""
    from app.storage.us_duckdb_client import UsDuckDBClient

    chain_fx = load_fixture("massive_starter_chain_nvda.json")
    assert isinstance(chain_fx, dict)
    contracts = chain_fx["contracts"]
    sql = (
        "INSERT OR REPLACE INTO us_option_chain_eod "
        "(trade_date, underlying, expiration, occ_symbol, contract_type, strike, "
        "bid, ask, mid, last, volume, open_interest, implied_volatility, delta, gamma, theta, vega, spot_price, is_delayed) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )

    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    try:
        for tdate in ("2026-11-30", "2026-12-01"):
            rows = [
                (
                    tdate,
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
            us_db.executemany(sql, rows)
        p_nov = us_db.export_month_parquet("us_option_chain_eod", "2026-11")
        p_dec = us_db.export_month_parquet("us_option_chain_eod", "2026-12")
        assert p_nov is not None and p_nov.name == "2026-11.parquet"
        assert p_dec is not None and p_dec.name == "2026-12.parquet"
        assert len(us_db.read_parquet_table("us_option_chain_eod", month_ym="2026-11")) == len(contracts)
        assert len(us_db.read_parquet_table("us_option_chain_eod", month_ym="2026-12")) == len(contracts)
    finally:
        us_db.close()


# =============================================================================
# F-U1-04: USMarketAdapter & MassiveAdapter (5 boundary/negative tests)
# =============================================================================


def _build_t2_mock_client(*, force_401: bool = False, force_403_snapshot: bool = False) -> httpx.Client:
    quotes_fx = load_fixture("massive_starter_quotes.json")
    assert isinstance(quotes_fx, dict)

    def _handler(request: httpx.Request) -> httpx.Response:
        if force_401:
            api_key = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            return httpx.Response(401, json={"status": "ERROR", "error": f"unauthorized:{api_key}"})
        path = request.url.path
        if path.startswith("/v2/snapshot/locale/us/markets/stocks/tickers/"):
            if force_403_snapshot:
                return httpx.Response(403, json={"status": "NOT_AUTHORIZED", "message": "Starter plan"})
            sym = path.rsplit("/", 1)[-1].upper()
            q = quotes_fx["quotes"].get(sym, quotes_fx["quotes"]["SPY"])
            return httpx.Response(
                200,
                json={
                    "status": "OK",
                    "delayed": True,
                    "ticker": {
                        "ticker": sym,
                        "todaysChange": q["change"],
                        "todaysChangePerc": q["change_pct"],
                        "updated": 1764604800000000000,
                        "day": {"o": q["open"], "h": q["high"], "l": q["low"], "c": q["price"], "v": q["volume"]},
                        "prevDay": {"c": q["prev_close"]},
                        "lastTrade": {"p": q["price"], "t": 1764604800000000000},
                    },
                },
            )
        if path.startswith("/v2/aggs/ticker/") and path.endswith("/prev"):
            sym = path.split("/")[4].upper()
            q = quotes_fx["quotes"].get(sym, quotes_fx["quotes"]["NVDA"])
            return httpx.Response(
                200,
                json={
                    "status": "OK",
                    "results": [{"o": q["prev_close"], "c": q["price"], "v": q["volume"], "t": 1764604800000}],
                },
            )
        if path == "/v3/reference/options/contracts":
            return httpx.Response(200, json={"status": "OK", "results": []})
        return httpx.Response(404, json={"status": "NOT_FOUND"})

    return httpx.Client(transport=httpx.MockTransport(_handler))


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-04")
async def test_t2_f_u1_04_01_advanced_403_degrades_to_starter_delayed(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U1-04-01: Advanced WS auth_failed & HTTP 403 degrade gracefully to starter_delayed without crash."""
    from app.config import Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from pydantic import SecretStr

    class _RejectedWs:
        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def send(self, _msg: str) -> None:
            return None

        async def recv(self) -> str:
            return json.dumps([{"ev": "status", "status": "auth_failed", "message": "not authorized"}])

    settings = Settings(massive_api_key=SecretStr("dummy_test_key_only"), massive_tier="advanced")
    http_client = _build_t2_mock_client(force_403_snapshot=True)
    adapter = MassiveAdapter(settings=settings, http_client=http_client, ws_connect_fn=lambda _u: _RejectedWs())
    try:
        events: list[Any] = []
        async for ev in adapter.stream_live_events(["NVDA"]):
            events.append(ev)
        assert events == []
        assert adapter.effective_source_mode == "starter_delayed"
        quote = adapter.get_underlying_quote("NVDA")
        assert quote.is_delayed is True
        assert quote.delay_minutes == 15
        assert quote.source_mode == "starter_delayed"
    finally:
        adapter.close()
        http_client.close()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-04")
def test_t2_f_u1_04_02_zero_massive_api_key_leakage(
    e2e_tmp_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T2-F-U1-04-02: MASSIVE_API_KEY never leaks in repr(), Settings str, logs, or exceptions."""
    from app.config import get_settings
    from app.connectors.us_market.massive_adapter import (
        MassiveAdapter,
        MassiveUnauthorizedError,
    )

    sentinel_secret = "massive_test_secret_xyz_987"
    monkeypatch.setenv("MASSIVE_API_KEY", sentinel_secret)
    get_settings.cache_clear()
    settings = get_settings()

    http_client = _build_t2_mock_client(force_401=True)
    adapter = MassiveAdapter(settings=settings, http_client=http_client)
    try:
        assert sentinel_secret not in repr(adapter)
        assert sentinel_secret not in str(settings)
        with caplog.at_level(logging.DEBUG):
            with pytest.raises(MassiveUnauthorizedError) as exc_info:
                adapter.get_underlying_quote("NVDA")
            assert sentinel_secret not in str(exc_info.value)
        assert sentinel_secret not in caplog.text
    finally:
        adapter.close()
        http_client.close()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-04")
def test_t2_f_u1_04_03_offline_determinism_no_synthetic_jitter(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U1-04-03: Missing MASSIVE_API_KEY raises MassiveUnauthorizedError; fixture-backed adapter is deterministic."""
    from app.config import Settings
    from app.connectors.us_market.massive_adapter import (
        MassiveAdapter,
        MassiveUnauthorizedError,
    )
    from pydantic import SecretStr

    unauth_adapter = MassiveAdapter(settings=Settings(massive_api_key=None, massive_tier="starter"))
    try:
        with pytest.raises(MassiveUnauthorizedError):
            unauth_adapter.get_underlying_quote("SPY")
    finally:
        unauth_adapter.close()

    http_client = _build_t2_mock_client()
    det_adapter = MassiveAdapter(
        settings=Settings(massive_api_key=SecretStr("dummy_det_key"), massive_tier="starter"),
        http_client=http_client,
    )
    try:
        q1 = det_adapter.get_underlying_quote("SPY")
        q2 = det_adapter.get_underlying_quote("SPY")
        assert q1.price == q2.price
        assert q1.volume == q2.volume
    finally:
        det_adapter.close()
        http_client.close()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-04")
def test_t2_f_u1_04_04_singleton_lifecycle_and_reset(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U1-04-04: get_massive_adapter returns pooled singleton until close_shared_massive_adapter resets it."""
    from app.connectors.us_market.massive_adapter import (
        close_shared_massive_adapter,
        get_massive_adapter,
    )

    a1 = get_massive_adapter()
    a2 = get_massive_adapter()
    assert a1 is a2
    close_shared_massive_adapter()
    a3 = get_massive_adapter()
    assert a3 is not a1
    close_shared_massive_adapter()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-04")
def test_t2_f_u1_04_05_optional_live_massive_smoke() -> None:
    """T2-F-U1-04-05: Env-gated read-only Massive API smoke when PGC_E2E_MASSIVE_API_KEY is configured."""
    live_key = os.environ.get("PGC_E2E_MASSIVE_API_KEY", "").strip()
    if not live_key:
        pytest.skip("PGC_E2E_MASSIVE_API_KEY not configured; offline fixtures verified.")
    from app.config import Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter
    from pydantic import SecretStr

    settings = Settings(massive_api_key=SecretStr(live_key), massive_tier="starter")
    adapter = MassiveAdapter(settings=settings)
    try:
        quote = adapter.get_underlying_quote("SPY")
        assert float(quote.price) > 0
        assert_no_nan_inf(quote, "live_massive_smoke")
    finally:
        adapter.close()


# =============================================================================
# F-U1-05: Elite Pool & Admin RBAC (5 boundary/negative tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-05")
def test_t2_f_u1_05_01_guest_401_rejection_on_universe_mutations(e2e_api_client: Any) -> None:
    """T2-F-U1-05-01: Guest POST/PATCH/DELETE on /api/v1/us/universe* all return 401."""
    assert e2e_api_client.post("/api/v1/us/universe", json={"symbol": "SOFI", "name_cn": "SoFi金融"}).status_code == 401
    assert e2e_api_client.patch("/api/v1/us/universe/NVDA", json={"enabled": False}).status_code == 401
    assert e2e_api_client.delete("/api/v1/us/universe/NVDA").status_code == 401


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-05")
def test_t2_f_u1_05_02_non_admin_trader_403_rejection(e2e_api_client: Any) -> None:
    """T2-F-U1-05-02: Non-admin trader receives 403 on all universe mutations."""
    trader = register_trader(e2e_api_client)
    hdrs = trader["headers"]
    assert (
        e2e_api_client.post("/api/v1/us/universe", json={"symbol": "SOFI", "name_cn": "SoFi金融"}, headers=hdrs).status_code
        == 403
    )
    assert e2e_api_client.patch("/api/v1/us/universe/NVDA", json={"enabled": False}, headers=hdrs).status_code == 403
    assert e2e_api_client.delete("/api/v1/us/universe/NVDA", headers=hdrs).status_code == 403


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-05")
def test_t2_f_u1_05_03_non_pool_symbol_rejected_on_options_endpoint(e2e_api_client: Any) -> None:
    """T2-F-U1-05-03: Querying non-pool long-tail symbol returns 400 or 404 (not 200/500)."""
    resp = e2e_api_client.get("/api/v1/us/options/UNIVERSE_OUTSIDER_XYZ/chain")
    assert resp.status_code in (400, 404, 422), resp.text


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-05")
def test_t2_f_u1_05_04_duplicate_and_missing_universe_symbol_handling(e2e_api_client: Any) -> None:
    """T2-F-U1-05-04: Missing symbol PATCH/DELETE returns 404; duplicate POST returns 409 or safe upsert."""
    admin = login_admin(e2e_api_client)
    hdrs = admin["headers"]
    assert e2e_api_client.patch("/api/v1/us/universe/NO_SUCH_SYM", json={"enabled": False}, headers=hdrs).status_code == 404
    assert e2e_api_client.delete("/api/v1/us/universe/NO_SUCH_SYM", headers=hdrs).status_code == 404
    dup = e2e_api_client.post(
        "/api/v1/us/universe",
        json={"symbol": "NVDA", "name_cn": "英伟达", "sector": "半导体", "asset_class": "EQUITY"},
        headers=hdrs,
    )
    assert dup.status_code in (200, 409)


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-05")
def test_t2_f_u1_05_05_universe_validation_422_boundaries(e2e_api_client: Any) -> None:
    """T2-F-U1-05-05: Empty symbol, >16 char symbol, or invalid asset_class returns 422."""
    admin = login_admin(e2e_api_client)
    hdrs = admin["headers"]
    for bad in (
        {"symbol": "", "name_cn": "空", "asset_class": "EQUITY"},
        {"symbol": "A" * 20, "name_cn": "过长", "asset_class": "EQUITY"},
        {"symbol": "BTC", "name_cn": "无效类别", "asset_class": "CRYPTO"},
    ):
        resp = e2e_api_client.post("/api/v1/us/universe", json=bad, headers=hdrs)
        assert resp.status_code == 422, f"Expected 422 for {bad}, got {resp.status_code}"


# =============================================================================
# F-U1-06: quant-worker-us & NY State Machine (5 boundary/negative tests)
# =============================================================================


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-06")
def test_t2_f_u1_06_01_ny_session_exact_minute_second_boundaries() -> None:
    """T2-F-U1-06-01: Verifies exact second boundaries across all NY market sessions."""
    from worker.us_session import get_us_market_session

    ny = ZoneInfo("America/New_York")
    cases = [
        (datetime(2026, 12, 1, 3, 59, 59, tzinfo=ny), "CLOSED"),
        (datetime(2026, 12, 1, 4, 0, 0, tzinfo=ny), "PRE_MARKET"),
        (datetime(2026, 12, 1, 9, 29, 59, tzinfo=ny), "PRE_MARKET"),
        (datetime(2026, 12, 1, 9, 30, 0, tzinfo=ny), "REGULAR"),
        (datetime(2026, 12, 1, 15, 59, 59, tzinfo=ny), "REGULAR"),
        (datetime(2026, 12, 1, 16, 0, 0, tzinfo=ny), "INDEX_EXTENDED"),
        (datetime(2026, 12, 1, 16, 14, 59, tzinfo=ny), "INDEX_EXTENDED"),
        (datetime(2026, 12, 1, 16, 15, 0, tzinfo=ny), "AFTER_HOURS"),
        (datetime(2026, 12, 1, 19, 59, 59, tzinfo=ny), "AFTER_HOURS"),
        (datetime(2026, 12, 1, 20, 0, 0, tzinfo=ny), "CLOSED"),
    ]
    for dt, expected in cases:
        assert get_us_market_session(dt).session == expected, f"Failed at {dt.isoformat()}"


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-06")
def test_t2_f_u1_06_02_ny_session_dst_spring_forward_and_fall_back() -> None:
    """T2-F-U1-06-02: Spring-forward (2026-03-08) and fall-back (2026-11-01) compute exact ET/BJT delta."""
    from worker.us_session import get_us_market_session

    ny = ZoneInfo("America/New_York")
    edt_open = get_us_market_session(datetime(2026, 3, 9, 9, 30, tzinfo=ny))
    est_open = get_us_market_session(datetime(2026, 11, 2, 9, 30, tzinfo=ny))
    assert edt_open.is_dst is True and edt_open.timezone_abbr == "EDT"
    assert est_open.is_dst is False and est_open.timezone_abbr == "EST"
    assert "21:30" in edt_open.bjt_time_str  # UTC-4 -> +12h
    assert "22:30" in est_open.bjt_time_str  # UTC-5 -> +13h


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-06")
async def test_t2_f_u1_06_03_weekend_closed_no_synthetic_ticks_or_alerts(e2e_tmp_env: dict[str, Any]) -> None:
    """T2-F-U1-06-03: Saturday 12:00 ET is CLOSED and worker cycle without API key emits zero fake ticks/alerts."""
    from app.config import DEFAULT_SCHEMA_PATH, Settings
    from app.infra.redis_client import RedisRuntime
    from app.storage.duckdb_client import DuckDBClient
    from app.storage.us_duckdb_client import UsDuckDBClient
    from worker.us_main import run_us_once
    from worker.us_session import get_us_market_session

    sat_dt = datetime(2026, 12, 5, 12, 0, tzinfo=ZoneInfo("America/New_York"))
    status = get_us_market_session(sat_dt)
    assert status.session == "CLOSED"
    assert status.is_trading_day is False

    rt = RedisRuntime("")
    db = DuckDBClient(e2e_tmp_env["duckdb_path"], DEFAULT_SCHEMA_PATH)
    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    seen_alerts: list[dict[str, Any]] = []

    async def _watch() -> None:
        async for ev in rt.subscribe_events(channel="pgc:us:alerts"):
            seen_alerts.append(ev)

    task = asyncio.create_task(_watch())
    await asyncio.sleep(0.02)
    try:
        summary = run_us_once(
            db,
            us_db,
            Settings(massive_api_key=None),
            redis_runtime=rt,
            now_utc=sat_dt,
        )
        await asyncio.sleep(0.05)
        assert summary["skipped"] is True
        assert summary["quotes_updated"] == 0
        assert seen_alerts == []
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        us_db.close()
        db.close()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-06")
def test_t2_f_u1_06_04_worker_resilient_on_transient_symbol_error(
    e2e_tmp_env: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T2-F-U1-06-04: Transient error on one symbol does not crash worker or skip remaining symbols."""
    from app.config import DEFAULT_SCHEMA_PATH, Settings
    from app.connectors.us_market.massive_adapter import MassiveAdapter, MassiveError
    from app.infra.redis_client import RedisRuntime
    from app.storage.duckdb_client import DuckDBClient
    from app.storage.us_duckdb_client import UsDuckDBClient
    from pydantic import SecretStr
    from worker.us_main import run_us_once

    class _FlakyAdapter(MassiveAdapter):
        def get_underlying_quote(self, symbol: str) -> Any:
            if symbol == "NVDA":
                raise MassiveError("transient upstream failure", status_code=500, operation="get_underlying_quote")
            return super().get_underlying_quote(symbol)

    rt = RedisRuntime("")
    db = DuckDBClient(e2e_tmp_env["duckdb_path"], DEFAULT_SCHEMA_PATH)
    us_db = UsDuckDBClient(e2e_tmp_env["us_duckdb_path"], parquet_dir=e2e_tmp_env["us_parquet_dir"])
    settings = Settings(massive_api_key=SecretStr("dummy_worker_key"), massive_tier="starter")
    http_client = _build_t2_mock_client()
    adapter = _FlakyAdapter(settings=settings, http_client=http_client)
    try:
        db.executemany(
            "INSERT OR REPLACE INTO us_universe_symbols (symbol, name_cn, sector, asset_class, enabled, sort_order) "
            "VALUES (?, ?, ?, ?, TRUE, ?)",
            [("NVDA", "英伟达", "算力芯片", "EQUITY", 1), ("SPY", "标普500", "指数ETF", "ETF", 2)],
        )
        with caplog.at_level(logging.WARNING):
            ny_open = datetime(2026, 12, 1, 10, 30, tzinfo=ZoneInfo("America/New_York"))
            summary = run_us_once(
                db,
                us_db,
                settings,
                adapter=adapter,
                redis_runtime=rt,
                now_utc=ny_open,
            )
        assert summary["quotes_updated"] == 1
        assert any("NVDA" in err for err in summary["errors"])
        assert rt.get_json("pgc:us:quote:SPY") is not None
    finally:
        adapter.close()
        http_client.close()
        us_db.close()
        db.close()


@pytest.mark.tier2
@pytest.mark.live
@pytest.mark.feature("F-U1-06")
def test_t2_f_u1_06_05_worker_compose_process_isolation() -> None:
    """T2-F-U1-06-05: docker-compose.yml isolates quant-worker-us command and US DuckDB from A-share worker."""
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "quant-worker:" in compose
    assert "quant-worker-us:" in compose
    assert "pgc_us_options.duckdb" in compose
    assert "worker.us_main" in compose or "us_main.py" in compose
