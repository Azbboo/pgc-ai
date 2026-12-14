from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.connectors.us_market.base import UsQuoteSnapshot  # noqa:E402
from app.domains.us_options.archived_quotes import _load_bars_from_us_db  # noqa:E402
from app.storage.us_duckdb_client import UsDuckDBClient  # noqa:E402

from worker.us_archive import archive_us_eod_snapshot  # noqa:E402


def test_incomplete_bar_cannot_create_a_candle(tmp_path, monkeypatch):
    monkeypatch.setenv("US_DUCKDB_PUBLISH_PATH", "")
    store = UsDuckDBClient(tmp_path / "archive.duckdb", tmp_path / "pq")
    try:
        q = UsQuoteSnapshot(symbol="NVDA", price=165, timestamp_et="2026-12-01T15:59:20-05:00")
        stale = q.model_copy(update={"symbol": "MSFT", "timestamp_et": "2026-11-30T15:59:20-05:00"})
        old = q.model_copy(update={"symbol": "AMD", "historical": True})
        stats = archive_us_eod_snapshot(store, "2026-12-01", [q, stale, old], [])
        assert stats["daily_rows"] == 1
        stored = store.fetchone_dict("select * from us_underlying_daily where symbol='NVDA'")
        assert stored["close"] == 165
        assert all(stored[k] is None for k in ("open", "high", "low", "prev_close", "pct_chg"))
        assert not _load_bars_from_us_db(store, "NVDA", "week", 5)
    finally:
        store.close()
