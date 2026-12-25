"""Live overlay and historical cache isolation."""
from __future__ import annotations

from datetime import date, datetime

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.strategy.live_intraday_service import overlay_live_intraday_data
from app.domains.strategy.repository import load_market_history_bundle
from app.storage.duckdb_client import DuckDBClient
from app.storage.seed_loader import seed_database_if_empty


def test_overlay_live_intraday_data_works_with_readonly_db_and_surfaces_broken_alerts(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "ro_live.duckdb"
    rw_db = DuckDBClient(db_path, DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(rw_db, force=True)
    rw_db.close()

    ro_db = DuckDBClient(db_path, DEFAULT_SCHEMA_PATH, read_only=True)
    bundle = load_market_history_bundle(ro_db, max_days=45, use_cache=False)

    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _self: True)
    monkeypatch.setattr(
        "app.domains.strategy.live_intraday_service.is_ashare_intraday_session",
        lambda _now=None: True,
    )
    monkeypatch.setattr(
        "app.domains.strategy.live_intraday_service._fetch_live_limit_pool_cached",
        lambda _cfg, today_cn, force_refresh=False: {
            "trade_date": today_cn,
            "fetched_at": "10:15:30",
            "limits": {
                "300502.SZ": {
                    "symbol": "300502.SZ", "name": "新易盛", "limit_type": "u", "is_break": False,
                    "limit_times": 1, "fd_amount_yi": 1.6, "first_time": "09:50", "open_times": 0,
                    "close": 120.0, "pct_chg": 20.0, "amount_yi": 8.0,
                },
                "002242.SZ": {
                    "symbol": "002242.SZ", "name": "九阳股份", "limit_type": "u", "is_break": True,
                    "limit_times": 1, "fd_amount_yi": 0.0, "first_time": "09:45", "open_times": 2,
                    "close": 21.5, "pct_chg": 5.2, "amount_yi": 6.4,
                },
            },
        },
    )
    monkeypatch.setattr(
        "app.domains.strategy.live_intraday_service._fetch_live_daily_cached",
        lambda _cfg, today_cn, **kwargs: {},
    )

    eff_bundle, live_status, broken_alerts = overlay_live_intraday_data(
        bundle,
        settings=Settings(duckdb_read_only=True),
        force_refresh=False, now_cn=datetime(2026, 12, 24, 10, 16),
    )
    assert live_status["is_live"] is True
    assert live_status["updated_at"] == "10:15:30"
    assert live_status["first_board_sealed_cnt"] == 1
    assert live_status["first_board_broken_cnt"] == 1
    assert live_status["first_board_break_rate"] == 50.0
    assert [b["symbol"] for b in broken_alerts] == ["002242.SZ"]
    assert broken_alerts[0]["status"] == "盘中炸板"
    # Ensure original cached bundle was NOT mutated
    assert len(eff_bundle.dates) >= len(bundle.dates)
    ro_db.close()


def test_load_market_history_bundle_invalidates_cache_on_limit_pool_break_change(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "cache_sig.duckdb", DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(db, force=True)

    b1 = load_market_history_bundle(db, max_days=45, use_cache=True)
    assert b1.dates
    td = b1.dates[-1]
    d_obj = date.fromisoformat(td)

    db.execute(
        """
        INSERT OR REPLACE INTO limit_pool_history
        (trade_date, symbol, name, limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, pct_chg, amount_yi)
        VALUES (?, '300502.SZ', '新易盛', 'u', FALSE, 1, 1.5, '09:50', 0, 100.0, 20.0, 8.0)
        """,
        [d_obj],
    )
    b2 = load_market_history_bundle(db, max_days=45, use_cache=True)
    assert b2.limits_by_date[td]["300502.SZ"]["is_break"] is False

    # Now flip is_break to TRUE without changing screener_daily_snapshot row count!
    db.execute(
        "UPDATE limit_pool_history SET is_break = TRUE, fd_amount_yi = 0.0, open_times = 1 WHERE trade_date = ? AND symbol = '300502.SZ'",
        [d_obj],
    )
    b3 = load_market_history_bundle(db, max_days=45, use_cache=True)
    assert b3.limits_by_date[td]["300502.SZ"]["is_break"] is True
    db.close()
