"""An empty or partial upstream response cannot certify the whole stored day for alerts."""

from contextlib import nullcontext
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from app.domains.screener import snapshot_service as svc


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
