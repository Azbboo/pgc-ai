from datetime import UTC, datetime

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.sync_meoz_daily import import_local_snapshot
from app.domains.market.kline_service import get_universal_kline
from app.domains.market.minute_quotes import minute_key, minute_snapshot
from app.storage.duckdb_client import DuckDBClient

SYMBOL = "600410.SH"
DAY = "2025-12-01"


@pytest.fixture
def market(tmp_path):
    db = DuckDBClient(tmp_path / "minute.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        db.execute(
            """INSERT INTO screener_daily_snapshot
               (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, amount_yi)
               VALUES (?, ?, '样本', 10, 11, 9, 10, 10, 0, 10)""",
            [DAY, SYMBOL],
        )
        yield db
    finally:
        db.close()


def price(minute, **fields):
    return dict({"trade_date": DAY, "symbol": SYMBOL, "minute_label": minute,
                 "price": 10.1, "vwap_price": 10.06}, **fields)


def test_explicit_snapshot_required(market):
    market.execute(
        """INSERT INTO intraday_vwap_bars (trade_date, symbol, minute_label, price, vwap_price)
           VALUES (?, ?, '09:32', 10, 10)""",
        [DAY, SYMBOL],
    )
    assert not minute_snapshot(market, SYMBOL, DAY, 10)
    result = import_local_snapshot(market, {"intraday_vwap_bars": [
        price("09:31"), price("09:32:00", vol_ratio=0), price("09:33", price=0),
        price("09:34", vwap_price=float("nan")), price("12:30"), price("09:35", symbol="000001.SZ"),
    ]})
    assert result["inserted"]["intraday_vwap_bars"] == 3
    bars = minute_snapshot(market, SYMBOL, DAY, 10)
    assert [b["time"] for b in bars] == ["09:31", "09:32"]
    assert bars[0]["volRatio"] is None and bars[1]["volRatio"] == 0
    assert bars[0]["pct"] == 1
    assert minute_snapshot(market, SYMBOL, DAY, None)[0]["pct"] is None
    assert minute_snapshot(market, SYMBOL, "2025-12-02", 10) == []
    snapshot = get_universal_kline(market, SYMBOL, "intraday")
    assert snapshot["intraday_available"]
    assert snapshot["adjust_mode"] == "none"
    assert get_universal_kline(market, SYMBOL, "day")["intraday_bars"] == []


def test_no_future_sample(market):
    import_local_snapshot(market, {"intraday_vwap_bars": [price("9:30"), price("13:00"), price("15:00")]})
    now = datetime(2025, 12, 1, 2, 0, tzinfo=UTC)
    assert [bar["time"] for bar in minute_snapshot(market, SYMBOL, DAY, 10, now=now)] == ["09:30"]
    assert minute_snapshot(market, SYMBOL, DAY, 10, now=now.replace(month=11)) == []
    assert minute_key("11:30") == "11:30"
    assert not any(minute_key(s) for s in ("09:25", "11:31", "15:01", "15:00:59", "9:6"))


def test_no_imported_quote_in_demo(market, demo_market_data):
    import_local_snapshot(market, {"intraday_vwap_bars": [price("10:05")]})
    assert get_universal_kline(market, SYMBOL, "intraday")["intraday_bars"] == []
