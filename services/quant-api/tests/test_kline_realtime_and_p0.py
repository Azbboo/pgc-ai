"""Regression tests for real-time K-line freshness, symbol routing, DuckDB single-writer publish, and P0 fixes."""

from __future__ import annotations

import errno
import threading
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import duckdb
import httpx
import pytest
from fastapi.testclient import TestClient

import app.config as cfg_mod
import app.domains.market.kline_service as kline_mod
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.us_market.massive_adapter import MassiveAdapter
from app.domains.market.directory_service import (
    normalize_symbol,
    repair_misclassified_bse_symbols,
    search_full_market,
)
from app.domains.market.kline_service import get_universal_kline
from app.domains.trading_agent.daily_orchestrator import emit_intraday_sentinel_alert
from app.domains.watchlist.service import fetch_enriched_watchlist
from app.infra.redis_client import INTRADAY_EVENTS_CHANNEL, RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.services.monitor_service import create_monitor_rule, evaluate_rules_for_ticks, list_monitor_rules
from app.storage import snapshot_publisher
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty
from app.storage.snapshot_publisher import publish_duckdb_snapshot
from app.storage.us_duckdb_client import reset_us_duckdb_singleton


class _SplitOltpOlapStub:
    """Routes OLTP tables to an isolated DuckDB connection so any hybrid OLTP+OLAP SQL fails fast."""

    _OLTP_TABLES = ("user_watchlists", "monitor_rules", "users", "audit_logs")
    _OLAP_TABLES = ("stock_directory", "screener_daily_snapshot", "daily_quotes", "limit_pool_history", "kline_cache")

    def __init__(self, tmp_path: Path) -> None:
        self.read_only = False
        self.oltp = DuckDBClient(tmp_path / "split_oltp.duckdb", DEFAULT_SCHEMA_PATH)
        self.olap = DuckDBClient(tmp_path / "split_olap.duckdb", DEFAULT_SCHEMA_PATH)
        seed_database_if_empty(self.olap, force=True)

    def _pick(self, sql: str) -> DuckDBClient:
        low = sql.lower()
        has_oltp = any(t in low for t in self._OLTP_TABLES)
        has_olap = any(t in low for t in self._OLAP_TABLES)
        if has_oltp and has_olap:
            raise AssertionError(f"Hybrid OLTP+OLAP SQL detected: {sql}")
        return self.oltp if has_oltp else self.olap

    def execute(self, sql: str, params: Any = None) -> None:
        self._pick(sql).execute(sql, params)

    def executemany(self, sql: str, rows: Any) -> None:
        self._pick(sql).executemany(sql, rows)

    def fetchall_dicts(self, sql: str, params: Any = None) -> list[dict[str, Any]]:
        return self._pick(sql).fetchall_dicts(sql, params)

    def fetchone_dict(self, sql: str, params: Any = None) -> dict[str, Any] | None:
        return self._pick(sql).fetchone_dict(sql, params)

    def fetch_scalar(self, sql: str, params: Any = None) -> Any:
        return self._pick(sql).fetch_scalar(sql, params)

    def close(self) -> None:
        self.oltp.close()
        self.olap.close()


def test_split_oltp_olap_watchlist_and_monitor_zero_hybrid_sql(tmp_path: Path) -> None:
    split_db = _SplitOltpOlapStub(tmp_path)
    try:
        split_db.olap.execute(
            """
            INSERT OR REPLACE INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
            VALUES ('2026-12-07', '600410.SH', '华胜天成', 14.0, 15.0, 13.9, 14.8, 14.0, 5.71, 200000, 12.0)
            """
        )
        wl = fetch_enriched_watchlist(split_db, "user-split-test")  # type: ignore[arg-type]
        assert len(wl["items"]) >= 1
        hs = next(x for x in wl["items"] if x["symbol"] == "600410.SH")
        assert hs["price"] == pytest.approx(14.8)

        create_monitor_rule(
            split_db,  # type: ignore[arg-type]
            "user-split-test",
            "600410.SH",
            "华胜天成",
            "STOP_LOSS",
            13.5,
        )
        rules = list_monitor_rules(split_db, "user-split-test")  # type: ignore[arg-type]
        assert len(rules) == 1
        assert rules[0]["live_price"] == pytest.approx(14.8)
    finally:
        split_db.close()


def test_legacy_user_watchlists_migration_preserves_origin_columns(tmp_path: Path) -> None:
    legacy_path = tmp_path / "legacy.duckdb"
    conn = duckdb.connect(str(legacy_path))
    conn.execute(
        """
        CREATE TABLE user_watchlists (
            user_id VARCHAR(64) NOT NULL,
            symbol VARCHAR(32) NOT NULL,
            group_name VARCHAR(64) DEFAULT '主线核心',
            sort_order INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, symbol)
        )
        """
    )
    conn.execute(
        "INSERT INTO user_watchlists VALUES ('u1', '600410.SH', '主线核心', 0, CURRENT_TIMESTAMP)"
    )
    conn.close()

    client = DuckDBClient(legacy_path, DEFAULT_SCHEMA_PATH)
    try:
        cols = {
            r["column_name"]
            for r in client.fetchall_dicts(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'user_watchlists'"
            )
        }
        assert {"market", "asset_class", "origin_type", "agent_pick_id", "added_trade_date"}.issubset(cols)
        idx = client.fetchall_dicts(
            "SELECT index_name FROM duckdb_indexes() WHERE table_name = 'user_watchlists'"
        )
        assert any(r["index_name"] == "ix_user_watchlists_origin" for r in idx)
        rows = client.fetchall_dicts("SELECT * FROM user_watchlists WHERE user_id = 'u1'")
        assert len(rows) == 1
        assert rows[0]["market"] == "CN_A"
    finally:
        client.close()


def test_sentinel_alert_uses_publish_event_and_zero_close_never_triggers_stop_loss(tmp_path: Path) -> None:
    reset_redis_runtime(None)
    rt = RedisRuntime(redis_url="")
    captured: list[tuple[dict[str, Any], str]] = []
    orig_pub = rt.publish_event

    def _spy_publish(payload: dict[str, Any], *, channel: str = INTRADAY_EVENTS_CHANNEL) -> int:
        captured.append((dict(payload), channel))
        return orig_pub(payload, channel=channel)

    rt.publish_event = _spy_publish  # type: ignore[method-assign]
    import app.domains.trading_agent.daily_orchestrator as orch_mod

    orig_get_rt = orch_mod.get_redis_runtime
    orch_mod.get_redis_runtime = lambda *_a, **_kw: rt
    try:
        sent = emit_intraday_sentinel_alert("600410.SH", "BREAKOUT", "放量突破", "触发盘中异动")
        assert sent is True
        assert len(captured) == 1
        msg, ch = captured[0]
        assert ch == INTRADAY_EVENTS_CHANNEL
        assert msg["type"] == "agent_sentinel_alert"
        assert msg["symbol"] == "600410.SH"
    finally:
        orch_mod.get_redis_runtime = orig_get_rt
        reset_redis_runtime(None)

    db = DuckDBClient(tmp_path / "rules.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        create_monitor_rule(
            db,
            "u-zero",
            "600410.SH",
            "华胜天成",
            "STOP_LOSS",
            12.0,
        )
        alerts = evaluate_rules_for_ticks(db, "u-zero", {"600410.SH": {"price": 0.0, "pct_chg": 0.0}})
        assert alerts == []
    finally:
        db.close()


@pytest.mark.parametrize("stage", ["copy", "fsync"])
def test_snapshot_disk_full_removes_partial_copy_and_keeps_last_snapshot(tmp_path, monkeypatch, stage):
    src, dst = tmp_path / "writer.duckdb", tmp_path / "snapshot.duckdb"
    src.write_bytes(b"new snapshot")
    dst.write_bytes(b"previous snapshot")

    def fail_copy(source, temp):
        temp.write_bytes(source.read_bytes()[:3])
        raise OSError(errno.ENOSPC, "No space left on device")

    def fail_sync(temp):
        assert temp.read_bytes() == src.read_bytes()
        raise OSError(errno.ENOSPC, "No space left on device")

    if stage == "copy":
        monkeypatch.setattr(snapshot_publisher.shutil, "copy2", fail_copy)
    else:
        monkeypatch.setattr(snapshot_publisher, "_fsync_file", fail_sync)
    with pytest.raises(OSError) as failure:
        snapshot_publisher.publish_duckdb_file(
            conn=Mock(), lock=threading.RLock(), source_path=src, target_path=dst,
        )
    assert failure.value.errno == errno.ENOSPC
    assert dst.read_bytes() == b"previous snapshot"
    assert set(tmp_path.iterdir()) == {src, dst}


def test_duckdb_readonly_placeholder_stale_wal_and_atomic_snapshot_reload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.storage.duckdb_client as db_mod

    monkeypatch.setattr(db_mod, "_RO_STAT_POLL_SECONDS", 0.0)
    src_path = tmp_path / "worker.duckdb"
    pub_path = tmp_path / "published_ro.duckdb"
    wal_path = Path(f"{pub_path}.wal")

    writer = DuckDBClient(src_path, DEFAULT_SCHEMA_PATH, read_only=False)
    reader = DuckDBClient(pub_path, DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        assert reader._is_memory_placeholder is True
        assert reader.fetch_scalar("SELECT COUNT(*) FROM stock_directory") == 0

        # Simulate stale .wal alongside missing/new published snapshot
        wal_path.write_bytes(b"stale-wal-bytes")
        writer.execute(
            "INSERT OR REPLACE INTO stock_directory (symbol, code, name, cnspell, industry, market) "
            "VALUES ('600519.SH', '600519', '贵州茅台', 'gzmt', '白酒', '主板')"
        )
        assert publish_duckdb_snapshot(writer, pub_path) is True
        assert not wal_path.exists()
        assert reader.fetch_scalar("SELECT COUNT(*) FROM stock_directory") == 1
        assert reader._is_memory_placeholder is False

        # Second publish must cleanly reload without WAL conflicts
        writer.execute(
            "INSERT OR REPLACE INTO stock_directory (symbol, code, name, cnspell, industry, market) "
            "VALUES ('002213.SZ', '002213', '大为股份', 'dwgf', '半导体', '主板')"
        )
        assert publish_duckdb_snapshot(writer, pub_path) is True
        assert reader.fetch_scalar("SELECT COUNT(*) FROM stock_directory") == 2
    finally:
        reader.close()
        writer.close()


def test_redis_single_flight_cache_predicate_skips_empty_lists() -> None:
    rt = RedisRuntime(redis_url="")
    calls = 0

    def _loader() -> list[int]:
        nonlocal calls
        calls += 1
        return [] if calls == 1 else [1, 2, 3]

    first = rt.single_flight("k:sf", _loader, ttl_seconds=60.0, cache_predicate=bool)
    second = rt.single_flight("k:sf", _loader, ttl_seconds=60.0, cache_predicate=bool)
    third = rt.single_flight("k:sf", _loader, ttl_seconds=60.0, cache_predicate=bool)
    assert first == []
    assert second == [1, 2, 3]
    assert third == [1, 2, 3]
    assert calls == 2


def test_normalize_symbol_repair_bse_index_routing_and_b_share_search_exclusion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert normalize_symbol("920001") == "920001.BJ"
    assert normalize_symbol("920001.SH") == "920001.BJ"
    assert normalize_symbol("200002") == "200002.SZ"
    assert normalize_symbol("200002.BJ") == "200002.SZ"
    assert normalize_symbol("900901") == "900901.SH"
    assert normalize_symbol("sz000001") == "000001.SZ"
    assert normalize_symbol("000001.SH") == "000001.SH"

    db = DuckDBClient(tmp_path / "sym.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        seed_database_if_empty(db, force=True)
        db.execute(
            "INSERT OR REPLACE INTO stock_directory (symbol, code, name, cnspell, industry, market) VALUES "
            "('900901.SH', '900901', '云赛B股', 'ysbg', 'B股', 'B股'), "
            "('200002.SZ', '200002', '万科B', 'wkb', 'B股', 'B股'), "
            "('000001.SZ', '000001', '平安银行', 'payh', '银行', '主板')"
        )
        db.execute(
            """
            INSERT OR REPLACE INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
            VALUES ('2026-12-07', '920111.SH', '北交所测试', 10.0, 11.0, 9.8, 10.5, 10.0, 5.0, 1000, 1.0)
            """
        )
        repaired = repair_misclassified_bse_symbols(db)
        assert repaired["screener_daily_snapshot"] == 1
        assert db.fetch_scalar("SELECT symbol FROM screener_daily_snapshot WHERE name = '北交所测试'") == "920111.BJ"

        # B-shares excluded, major index included
        hits_b = search_full_market(db, "900901", limit=10)
        assert all(not x["symbol"].startswith("900") for x in hits_b)
        hits_idx = search_full_market(db, "szzs", limit=10)
        assert any(x["symbol"] == "000001.SH" and x["name"] == "上证指数" for x in hits_idx)

        # 000001.SH must route to indexdaily without colliding with 000001.SZ Ping An Bank
        called_endpoints: list[tuple[str, dict[str, Any]]] = []

        class _MockMeoZ:
            def query(
                self,
                api_name: str,
                *,
                fields: str = "",
                params: dict[str, Any] | None = None,
                task_id: str = "",
            ) -> list[dict[str, Any]]:
                _ = fields, task_id
                called_endpoints.append((api_name, dict(params or {})))
                return [
                    {
                        "symbol": "000001.SH",
                        "tradedate": "20261207",
                        "open": 3380.0,
                        "high": 3420.0,
                        "low": 3370.0,
                        "close": 3410.0,
                        "pre_close": 3390.0,
                        "pct_chg": 0.59,
                        "vol": 35000000,
                        "amount": 420000000,
                    }
                ]

            def close(self) -> None:
                return None

        monkeypatch.setattr(kline_mod, "get_meoz_adapter", lambda *_a, **_kw: _MockMeoZ())
        monkeypatch.setattr(kline_mod, "get_latest_real_trade_date", lambda *_a, **_kw: "2026-12-07")
        monkeypatch.setattr(kline_mod, "_ashare_session_meta", lambda: (True, False, "2026-12-07"))
        settings = Settings(MEOZ_API_KEY="TEST_MEOZ_SECRET")
        reset_redis_runtime(None)
        res = get_universal_kline(db, "000001.SH", period="day", range_key="6m", settings=settings)
        assert res["symbol"] == "000001.SH"
        assert res["name"] == "上证指数"
        assert res["data_origin"] == "live"
        assert res["intraday_bars"] == []
        assert res["intraday_available"] is False
        assert called_endpoints[0][0] == "indexdaily"
        assert called_endpoints[0][1]["symbols"] == "000001.SH"

        # Intraday cache TTL hits once unless force_refresh=True
        res2 = get_universal_kline(db, "000001.SH", period="day", range_key="6m", settings=settings)
        assert res2["data_origin"] == "live"
        assert len(called_endpoints) == 1
        _ = get_universal_kline(db, "000001.SH", period="day", range_key="6m", settings=settings, force_refresh=True)
        assert len(called_endpoints) == 2

        # Offline unavailable symbol returns empty bars instead of synthetic 2026-11-27 data
        offline_empty = get_universal_kline(db, "601318.SH", period="day", settings=Settings(MEOZ_API_KEY=""))
        assert offline_empty["data_origin"] == "unavailable"
        assert offline_empty["bars"] == []
    finally:
        reset_redis_runtime(None)
        db.close()


def test_massive_desc_sort_vix_mapping_and_honest_us_unavailable(public_workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen_reqs: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_reqs.append(req)
        if "/v2/aggs/ticker/NVDA/range/" in req.url.path:
            # Massive returns newest-first when sort=desc
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"t": 1796655600000, "o": 144.0, "h": 146.0, "l": 143.5, "c": 145.5, "v": 200},
                        {"t": 1796569200000, "o": 141.0, "h": 143.0, "l": 140.0, "c": 142.0, "v": 150},
                    ]
                },
            )
        if "/v2/aggs/ticker/I:VIX/range/" in req.url.path:
            return httpx.Response(
                200,
                json={"results": [{"t": 1796655600000, "o": 15.0, "h": 15.5, "l": 14.8, "c": 15.2, "v": 0}]},
            )
        return httpx.Response(404)

    adapter = MassiveAdapter(
        settings=Settings(
            MASSIVE_API_KEY="TEST_MASSIVE_SECRET",
            MASSIVE_PLAN_TIER="starter",
            DUCKDB_PATH=str(tmp_path / "m_cn.duckdb"),
            US_DUCKDB_PATH=str(tmp_path / "m_us.duckdb"),
            US_PARQUET_DIR=str(tmp_path / "m_us_pq"),
        ),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    nvda_bars = adapter.get_underlying_bars("NVDA", period="day", limit=2)
    assert [b.close for b in nvda_bars] == [142.0, 145.5]
    assert seen_reqs[0].url.params.get("sort") == "desc"

    vix_bars = adapter.get_underlying_bars("VIX", period="day", limit=2)
    assert len(vix_bars) == 1
    assert any("/I:VIX/range/" in r.url.path for r in seen_reqs)

    # Empty US DB + missing API key -> honest unavailable & 503 on empty-chain strategy draft
    monkeypatch.setenv("MASSIVE_API_KEY", "")
    monkeypatch.setenv("DUCKDB_PATH", str(tmp_path / "empty_cn.duckdb"))
    monkeypatch.setenv("US_DUCKDB_PATH", str(tmp_path / "empty_us.duckdb"))
    monkeypatch.setenv("US_PARQUET_DIR", str(tmp_path / "empty_us_pq"))
    monkeypatch.setenv("ENABLE_EMBEDDED_SCHEDULERS", "false")
    cfg_mod.get_settings.cache_clear()
    reset_redis_runtime(None)
    reset_us_duckdb_singleton(None)
    reset_db_singleton(None)

    app = create_app()
    with TestClient(app) as client:
        q = client.get("/api/v1/us/quotes/NVDA").json()
        assert q["source_mode"] == "unavailable"
        assert q["unavailable_reason"] == "missing_api_key"
        assert q["bars"] == []
        assert q["price"] == 0.0

        ch = client.get("/api/v1/us/options/NVDA/chain").json()
        assert ch["source_mode"] == "unavailable"
        assert ch["calls"] == [] and ch["puts"] == []

        fl = client.get("/api/v1/us/flow").json()
        assert fl["source_mode"] == "unavailable"
        assert fl["events"] == []

        draft_res = client.post(
            "/api/v1/us/copilot/strategy-draft",
            json={"underlying": "NVDA", "prompt": "NVDA 看涨"},
        )
        assert draft_res.status_code == 503
        assert "期权链数据" in draft_res.json()["detail"]

    reset_us_duckdb_singleton(None)
    reset_db_singleton(None)
    reset_redis_runtime(None)
    cfg_mod.get_settings.cache_clear()
