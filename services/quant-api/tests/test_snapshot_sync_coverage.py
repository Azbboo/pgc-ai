"""An empty or partial upstream response cannot certify the whole stored day for alerts."""

from contextlib import nullcontext
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.meoz_adapter import MeoZError
from app.domains.screener import snapshot_service as svc
from app.storage.duckdb_client import DuckDBClient


@pytest.mark.parametrize("valid", [True, False])
def test_sync_coverage_requires_dated_rows_and_positive_prices(monkeypatch, valid):
    db, settings, adapter, runtime = Mock(read_only=False), Mock(), Mock(), Mock()
    db.olap = db
    db.oltp_transaction.return_value = nullcontext(db)
    settings.has_meoz_api_key.return_value = True
    db.fetchall_dicts.return_value = []
    db.fetch_scalar.return_value = 1
    rows = [
        {"symbol": "600410.SH", "tradedate": "20261203", "close": 32.0},
        {"symbol": "600411.SH", "tradedate": "20261204", "close": 0.0},
        {"symbol": "600412.SH", "close": 48.0},
    ]
    if valid:
        rows.append({"symbol": "600413.SH", "tradedate": "20261204", "close": 12.0})
    adapter.query.side_effect = lambda name, **kw: rows if name == "daily" else []
    monkeypatch.setattr(svc, "get_recent_real_trade_dates", lambda **kw: ["2026-12-04"])
    monkeypatch.setattr(svc, "_should_refresh_latest_td", lambda *a: (True, False))
    monkeypatch.setattr(svc, "get_meoz_adapter", lambda cfg: adapter)
    monkeypatch.setattr(svc, "get_redis_runtime", lambda cfg: runtime)
    monkeypatch.setattr(svc, "_last_today_sync_meta", {})
    observed = datetime(2026, 12, 4, 2, tzinfo=UTC)
    clock = Mock()
    clock.time.side_effect = [observed.timestamp() - 1, observed.timestamp()]
    monkeypatch.setattr(svc, "time", clock)
    for name in ("hydrate_unified_emotion_daily", "hydrate_daily_valuation", "hydrate_daily_auction",
                 "hydrate_theme_daily_flow", "hydrate_theme_kpl_members", "hydrate_dual_engine_wide_tables"):
        monkeypatch.setattr(svc, name, Mock())
    result = svc.ensure_screener_window(db, settings=settings)
    runtime.delete_key.assert_called_once_with("pgc:screener:last_sync:2026-12-04")
    assert result["synced"] is valid
    assert result["daily_days_fetched"] == int(valid)
    if valid:
        assert result["quotes_observed_at"] == observed.isoformat()
        assert runtime.set_json.call_args.args[1]["ts"] == observed.timestamp() - 1
        assert runtime.set_json.call_args.args[1]["verified_symbols"] == ["600413.SH"]
        assert [r[1] for r in db.executemany.call_args.args[1]] == ["600413.SH"]
    else:
        assert result["quotes_observed_at"] is None
        runtime.set_json.assert_not_called()
        db.executemany.assert_not_called()


def _seed_post_close_case(db: DuckDBClient, monkeypatch, *, is_closed_final: bool):
    td = "2026-12-22"
    cfg = Settings(_env_file=None, meoz_api_key="test-key-123456")
    rt = svc.get_redis_runtime(cfg)
    rt.delete_key(f"pgc:screener:last_sync:{td}")
    svc._last_today_sync_meta.clear()
    db.execute(
        "INSERT INTO screener_daily_snapshot VALUES (?, '600001.SH', '测试股', 10, 11, 9.9, 10.5, 10, 5.0, 1000, 3.0, 1)",
        [td],
    )
    db.execute(
        "INSERT INTO limit_pool_history VALUES (?, '300674.SZ', '宇信科技', 'u', FALSE, 1, 0.05, '10:00', 0, 20.0, 20.0, 5.0)",
        [td],
    )
    db.execute("INSERT INTO theme_members_cache VALUES (?, 'T1', '[\"600001.SH\"]')", [td])
    rt.set_json(
        f"pgc:screener:last_sync:{td}",
        {
            "trade_date": td,
            "ts": 100.0,
            "receipt_id": "rcpt-1",
            "verified_symbols": ["600001.SH"],
            "is_closed_final": is_closed_final,
            "is_settled_final": False,
        },
        ttl_seconds=86400.0,
    )
    monkeypatch.setattr(svc, "_cst_now", lambda: datetime(2026, 12, 22, 17, 25, tzinfo=UTC))
    monkeypatch.setattr(svc, "get_recent_real_trade_dates", lambda **kw: [td])
    for name in (
        "hydrate_unified_emotion_daily",
        "hydrate_daily_valuation",
        "hydrate_daily_auction",
        "hydrate_theme_daily_flow",
        "hydrate_theme_kpl_members",
        "hydrate_dual_engine_wide_tables",
    ):
        monkeypatch.setattr(svc, name, Mock(return_value={}))
    return td, cfg, rt


def test_1725_daily_failure_with_limit_pool_settled_keeps_daily_retryable(monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        td, cfg, rt = _seed_post_close_case(db, monkeypatch, is_closed_final=False)
        adapter = Mock()

        def _query(name, **kw):
            if name == "daily":
                raise MeoZError("upstream timeout")
            if name == "limit_pool":
                return [
                    {
                        "tradedate": "20261222", "symbol": "300674.SZ", "name": "宇信科技", "type": "u",
                        "is_break": False, "limit_times": 1, "fd_amount": 1.2e8, "first_time": "100000",
                        "open_times": 0, "close": 20.0, "pct_chg": 20.0, "amount": 5.0e8,
                    }
                ]
            return []

        adapter.query.side_effect = _query
        monkeypatch.setattr(svc, "get_meoz_adapter", lambda _cfg: adapter)

        res = svc.ensure_screener_window(db, days=8, settings=cfg)
        assert res["synced"] is False
        assert res["daily_days_fetched"] == 0
        assert res["limit_pool_settled"] is True
        meta = rt.get_json(f"pgc:screener:last_sync:{td}")
        assert meta["is_closed_final"] is False
        assert meta["is_settled_final"] is True
        # Stale intraday daily snapshot must NOT be locked; next check must still retry daily close.
        assert svc._should_refresh_latest_td(td, {td}, cfg) == (True, True)
        assert svc._should_settle_limit_pool(td, {td}, cfg) == (False, True)
        rt.delete_key(f"pgc:screener:last_sync:{td}")
    finally:
        db.close()


def test_1725_limit_pool_settlement_after_closed_final_locks_both_flags(monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        td, cfg, rt = _seed_post_close_case(db, monkeypatch, is_closed_final=True)
        calls: list[str] = []
        adapter = Mock()

        def _query(name, **kw):
            calls.append(name)
            if name == "limit_pool":
                return [
                    {
                        "tradedate": "20261222", "symbol": "300674.SZ", "name": "宇信科技", "type": "u",
                        "is_break": False, "limit_times": 1, "fd_amount": 1.5e8, "first_time": "100000",
                        "open_times": 0, "close": 20.0, "pct_chg": 20.0, "amount": 5.0e8,
                    }
                ]
            return []

        adapter.query.side_effect = _query
        monkeypatch.setattr(svc, "get_meoz_adapter", lambda _cfg: adapter)

        res = svc.ensure_screener_window(db, days=8, settings=cfg)
        assert res["synced"] is True
        assert res["daily_days_fetched"] == 0
        assert res["limit_pool_settled"] is True
        assert "daily" not in calls and "limit_pool" in calls
        meta = rt.get_json(f"pgc:screener:last_sync:{td}")
        assert meta["is_closed_final"] is True
        assert meta["is_settled_final"] is True
        assert meta["receipt_id"] == "rcpt-1"
        assert meta["verified_symbols"] == ["600001.SH"]
        assert svc._should_refresh_latest_td(td, {td}, cfg) == (False, True)
        assert svc._should_settle_limit_pool(td, {td}, cfg) == (False, True)
        rt.delete_key(f"pgc:screener:last_sync:{td}")
    finally:
        db.close()
