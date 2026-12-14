"""Batch A Backend Data-Bug Regression Tests."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.research_sources.public_feeds import (
    _OVERSEAS_RSS_URLS,
    _resolve_cn_symbol_suffix,
)
from app.domains.copilot.us_options_context import _compute_252d_ivr
from app.domains.intel.baseline_seed import ensure_intel_baseline_if_empty
from app.domains.market.sessions import recent_sessions
from app.domains.trading_agent import tool_readers
from app.domains.us_options.baseline_fixtures import get_ny_session_dict
from app.domains.watchlist.service import delete_watchlist_symbol, fetch_enriched_watchlist
from app.storage.duckdb_client import DuckDBClient
from app.storage.us_duckdb_client import UsDuckDBClient
from app.ws.us_options_ws import _resolve_delay_meta


def test_tool_readers_computes_real_ret_5d_and_10d_from_c_key(tmp_path, monkeypatch) -> None:
    db = DuckDBClient(tmp_path / "readers.duckdb", DEFAULT_SCHEMA_PATH)
    # Supply consecutive sessions and exchange references as required by the shared chart contract.
    bars = [
        {"t": day, "c": 10.0 + i * 0.5, "hasTrades": True, "referenceRatio": (20 + i) / (19 + i)}
        for i, day in enumerate(recent_sessions("2025-11-21", 15))
    ]
    seen_ranges: list[str] = []

    def _fake_kline(_db, sym, period="day", range_key="1y"):
        seen_ranges.append(range_key)
        return {
            "symbol": sym,
            "name": "测试标的",
            "industry": "算力",
            "quote": {"price": 20.0, "pctChg": 3.5},
            "bars": bars,
            "chip_bins": [{"price": 16.0, "weight": 0.9}],
        }

    monkeypatch.setattr(tool_readers, "get_universal_kline", _fake_kline)
    monkeypatch.setattr(tool_readers, "get_stock_intel_dossier", lambda *_a, **_kw: {})

    res = tool_readers.exec_stock_full_dossier(db, "600410.SH", user_id="u1")
    assert seen_ranges == ["6m"]
    # bars[-6]["c"] = 10 + 9*0.5 = 14.5 -> (20/14.5 - 1)*100 = 37.93
    # bars[-11]["c"] = 10 + 4*0.5 = 12.0 -> (20/12.0 - 1)*100 = 66.67
    assert res["ret_5d"] == 37.93
    assert res["ret_10d"] == 66.67
    # A series of calendar days and bare closes must not be reinterpreted as traded sessions.
    bars[:] = [{"t": f"2026-11-{i + 1:02d}", "c": 10.0 + i * 0.5} for i in range(15)]
    missing = tool_readers.exec_stock_full_dossier(db, "600410.SH", user_id="u1")
    assert missing["ret_5d"] is missing["ret_10d"] is None
    db.close()


def test_us_holiday_session_and_ws_source_mode(monkeypatch) -> None:
    ny_tz = ZoneInfo("America/New_York")
    xmas_et = datetime(2026, 12, 25, 11, 0, tzinfo=ny_tz).astimezone(UTC)
    sess = get_ny_session_dict(xmas_et)
    assert sess["is_trading_day"] is False
    assert sess["session"] == "CLOSED"

    class _FakeAdapter:
        def status_summary(self):
            return {"is_delayed": False, "delay_minutes": 0, "effective_source_mode": "advanced_live"}

    monkeypatch.setattr("app.ws.us_options_ws.get_massive_adapter", lambda _s: _FakeAdapter())
    delayed, mins, mode = _resolve_delay_meta(Settings(MASSIVE_API_KEY="test-key-123"))
    assert (delayed, mins, mode) == (False, 0, "advanced_live")


def test_us_252d_ivr_reads_real_history_and_sample_days(tmp_path) -> None:
    us_db = UsDuckDBClient(tmp_path / "us_ivr.duckdb", tmp_path / "us_ivr_pq")
    us_db.bulk_upsert_rows(
        "us_iv_history_daily",
        ("trade_date", "underlying", "atm_iv_30d", "iv_rank_252d", "iv_percentile_252d", "hv_20d", "spot_close"),
        [
            ("2026-12-01", "NVDA", 0.30, 50.0, 50.0, 0.25, 140.0),
            ("2026-12-02", "NVDA", 0.50, 100.0, 100.0, 0.28, 145.0),
            ("2026-12-03", "NVDA", 0.45, 75.0, 66.67, 0.27, 146.0),
        ],
    )
    ivr, sample_days, latest = _compute_252d_ivr(us_db, "NVDA")
    assert latest == "2026-12-03"
    assert sample_days == 3
    assert ivr == 75.0
    us_db.close()


def test_cninfo_920_bse_suffix_and_no_dead_reuters_rss() -> None:
    assert _resolve_cn_symbol_suffix("920001") == ".BJ"
    assert _resolve_cn_symbol_suffix("830799") == ".BJ"
    assert _resolve_cn_symbol_suffix("600410") == ".SH"
    assert _resolve_cn_symbol_suffix("300502") == ".SZ"
    urls = [u for _, u in _OVERSEAS_RSS_URLS]
    assert all("feeds.reuters.com" not in u for u in urls)


def test_baseline_seed_skips_when_live_meoz_key_present(tmp_path, monkeypatch) -> None:
    db = DuckDBClient(tmp_path / "seed_guard.duckdb", DEFAULT_SCHEMA_PATH)
    monkeypatch.setattr(
        "app.domains.intel.baseline_seed.get_settings",
        lambda: Settings(MEOZ_API_KEY="live-meoz-token-xyz"),
    )
    ensure_intel_baseline_if_empty(db)
    assert int(db.fetch_scalar("SELECT COUNT(*) FROM intel_hot_ranks") or 0) == 0
    db.close()


def test_watchlist_does_not_resurrect_after_user_empties_it(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "wl_no_resurrect.duckdb", DEFAULT_SCHEMA_PATH)
    first = fetch_enriched_watchlist(db, "user-empty-test")
    assert len(first["items"]) > 0
    for item in list(first["items"]):
        after = delete_watchlist_symbol(db, "user-empty-test", item["symbol"])
    assert after["items"] == []
    # Re-fetching must NOT resurrect the 10 starter stocks
    reloaded = fetch_enriched_watchlist(db, "user-empty-test")
    assert reloaded["items"] == []
    db.close()
