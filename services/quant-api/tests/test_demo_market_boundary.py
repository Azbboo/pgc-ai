"""Market fixtures must never be installed by a missing upstream, login or read."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.sync_meoz_daily import sync_rolling_20d_from_meoz
from app.domains.intel.baseline_seed import ensure_intel_baseline_if_empty
from app.domains.overview.service import get_health_status
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton


def test_empty_workspace_never_manufactures_market_or_intel(public_workspace, tmp_path):
    cfg = Settings(_env_file=None)
    assert not cfg.auto_seed_fallback
    db = DuckDBClient(tmp_path / "offline.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    try:
        with TestClient(create_app()) as client:
            health = client.get("/api/v1/health").json()
            assert health["status"] == "ok"
            assert health["latest_trade_date"] == ""
            assert health["trading_days_count"] == 0
            assert health["data_source"] == "unavailable"
            for path in ("hot-ranks", "lhb/daily", "stock/600410.SH", "news"):
                assert client.get("/api/v1/intel/" + path).status_code == 200
            result = sync_rolling_20d_from_meoz(db, settings=cfg)
            assert result["status"] == "failed" and result["mode"] == "unavailable"
            for table in (
                "market_pulse_daily", "daily_quotes", "intel_hot_ranks", "intel_lhb_summary",
                "intel_lhb_seats", "intel_catalyst_news", "intel_anomaly_watch",
            ):
                assert not db.fetch_scalar(f"SELECT COUNT(*) FROM {table}")
    finally:
        reset_db_singleton(None)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_demo_flag_is_ineffective_outside_development(tmp_path, env):
    cfg = Settings(_env_file=None, PGC_ENV=env, AUTO_SEED_FALLBACK=True)
    assert not cfg.allow_market_demo_seed()
    db = DuckDBClient(tmp_path / "isolated.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        ensure_intel_baseline_if_empty(db, settings=cfg)
        assert not db.fetch_scalar("SELECT COUNT(*) FROM intel_lhb_summary")
    finally:
        db.close()


def test_demo_requires_opt_in_and_no_live_feed(tmp_path, monkeypatch):
    cfg = Settings(_env_file=None, PGC_ENV="development", AUTO_SEED_FALLBACK=True)
    assert cfg.allow_market_demo_seed()
    db = DuckDBClient(tmp_path / "demo.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        with monkeypatch.context() as isolated:
            isolated.setattr(Settings, "has_meoz_api_key", lambda _self: True)
            ensure_intel_baseline_if_empty(db, settings=cfg)
            assert not db.fetch_scalar("SELECT COUNT(*) FROM intel_lhb_summary")
        ensure_intel_baseline_if_empty(db, settings=cfg)
        assert db.fetch_scalar("SELECT COUNT(*) FROM intel_lhb_summary") > 0
    finally:
        db.close()


def test_local_snapshot_has_no_implied_demo_or_live_status(tmp_path):
    cfg = Settings(_env_file=None)
    db = DuckDBClient(tmp_path / "snapshot.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        db.execute(
            """INSERT INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi, adj_factor)
            VALUES ('2026-11-20', '600410.SH', '测试标的', 10, 10, 10, 10, 10, 0, 10, 10, 1)"""
        )
        health = get_health_status(db, cfg)
        assert health.latest_trade_date == "2026-11-20"
        assert health.trading_days_count == 1
        assert health.data_source == "local_snapshot"
    finally:
        db.close()
