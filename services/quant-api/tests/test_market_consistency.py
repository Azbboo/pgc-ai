"""Symbol routing, evidence collection, raw price precedence and missing observations."""

from datetime import date

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.kol_forum_base import symbol_to_market_codes
from app.connectors.meoz_adapter import normalize_limit_pool_rows
from app.connectors.sync_meoz_daily import _normalize_symbol
from app.domains.market.chart_history import _enrich_ohlc_with_indicators, _load_duckdb_fallback_bars
from app.domains.market.directory_service import normalize_symbol, repair_misclassified_bse_symbols
from app.domains.screener.daily_batch import daily_batch, save_batch
from app.domains.screener.snapshot_service import ensure_offline_screener_baseline
from app.storage.duckdb_client import DuckDBClient


@pytest.fixture
def db(tmp_path):
    store = DuckDBClient(tmp_path / "history.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        yield store
    finally:
        store.close()


def test_aliases_are_resolved_before_lookup():
    for raw in ("920020", "sh920020", "920020.SH", "920020.BJ"):
        assert _normalize_symbol(raw) == normalize_symbol(raw) == "920020.BJ"
        assert symbol_to_market_codes(raw) == ("920020", "bj920020", "BJ920020")
    assert symbol_to_market_codes("900901.SH")[1] == "sh900901"
    assert _normalize_symbol("bj200002") == "200002.SZ"
    assert _normalize_symbol("sh000001") == "000001.SH"
    assert normalize_symbol("sh920020", market="US") == "SH920020"
    rows = normalize_limit_pool_rows(
        [{"symbol": "sh920020", "type": "ub"}, {"symbol": "920020.BJ", "type": "u"}]
    )
    assert len(rows) == 1 and not rows[0]["is_break"]


def add(db, symbol="920020.SH", price=14.0, day="2026-12-04"):
    db.execute(
        """INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi,adj_factor)
        VALUES (?, ?, '甲', 10, 22, 9, ?, 10, 5, 250, 3, 1.723)""",
        [day, symbol, price],
    )


def test_evidence_safe_repair_retains_collisions_and_metadata(db):
    add(db)
    add(db, "920021.SH")
    add(db, "920021.BJ", 20)
    add(db, "920022.SH")
    add(db, "9202.SH")
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES ('920022.SH','920022','同号待查')")
    db.execute("""INSERT INTO kline_cache VALUES
      ('200001.BJ','week','2026-12-04',1,1,1,1,1,1,1,1),
      ('200001.SZ','day','2026-12-04',2,2,2,2,2,2,2,2)""")
    result = repair_misclassified_bse_symbols(db)
    assert result["screener_daily_snapshot"] == result["kline_cache"] == 1
    assert db.fetch_scalar("select adj_factor from screener_daily_snapshot where symbol='920020.BJ'") == 1.723
    assert db.fetch_scalar("select close from screener_daily_snapshot where symbol='920021.BJ'") == 20
    assert db.fetch_scalar("select count(*) from screener_daily_snapshot where symbol like '%.SH'") == 3
    assert db.fetch_scalar("select count(*) from kline_cache where symbol='200001.SZ'") == 2
    assert (
        db.fetch_scalar(
            "select original_row from market_symbol_corrections where original_symbol='920020.SH'"
        ).find("1.723")
        > 0
    )
    assert not any(repair_misclassified_bse_symbols(db).values())


def test_rejected_prices_and_empty_fetch_never_erase_or_certify_an_older_print(db):
    add(db, "920020.BJ")
    day = "2026-12-04"
    base = {"tradedate": "20261204", "symbol": "920020.SH", "close": 13}
    batch = daily_batch(
        day,
        [
            base,
            {**base, "symbol": "920020.BJ", "close": 12},
            {**base, "symbol": "600000.SH", "high": 10},
            {**base, "symbol": "600123.SH", "close": float("inf")},
            {**base, "symbol": "ABC"},
            {**base, "symbol": "000001.SZ"},
            {**base, "symbol": "600123.SH", "trade_date": "20261205", "tradedate": None},
        ],
    )
    assert batch.conflicts == {"920020.BJ", "600000.SH"} and batch.verified == {"000001.SZ"}
    for b in (batch, daily_batch(day, [])):
        save_batch(db, b, started=10, received=20, is_close=False)
    assert db.fetch_scalar("select close from screener_daily_snapshot where symbol='920020.BJ'") == 14
    assert db.fetch_scalar("select sum(accepted) from market_feed_receipts") == 1
    assert db.fetch_scalar("select sum(rejected) from market_feed_receipts") == 6
    save_batch(db, daily_batch(day, [base]), started=30, received=35, is_close=True)
    assert db.fetchall_tuples(
        "select close,adj_factor from screener_daily_snapshot where symbol='920020.BJ'"
    ) == [(13, 1.723)]


def test_cached_chart_merge_uses_snapshot_and_preserves_holes_and_missing_ratio(db):
    db.execute("""INSERT INTO kline_cache VALUES
      ('920020.BJ','day','2026-12-01',11,11,11,11,11,0,11,11),
      ('920020.BJ','day','2026-12-04',12,12,12,12,12,0,12,12)""")
    add(db, "920020.BJ", 13, day="2026-12-02")
    add(db, "920020.BJ")
    bars = _load_duckdb_fallback_bars(db, "920020.BJ", "day", [{"iso": "2026-12-04", "close": 99}])
    assert [r["close"] for r in bars] == [11, 13, 14]
    assert _enrich_ohlc_with_indicators(bars)[-1]["vMult"] is None
    bars = _load_duckdb_fallback_bars(db, "920020.BJ", "week")
    assert len(bars) == 1 and bars[-1]["close"] == 14


def test_offline_daily_quotes_are_not_limit_or_volume_evidence(db):
    db.execute(
        """INSERT INTO daily_quotes (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,
         turnover_yi,vol_mult_5d,ma5,ma10,ma20,boll_up,boll_low,consec_boards)
         VALUES (?,'600123.SH','离线',10,11,10,11,10,10,12,2,10,10,10,11,9,1)""",
        [date(2026, 12, 4)],
    )
    source = _load_duckdb_fallback_bars(db, "600123.SH", "day")
    assert "vol" not in source[0]
    price = _enrich_ohlc_with_indicators(source)[0]
    assert price["hasTrades"] is True and price["referenceRatio"] == 1.1
    for patch in ({"vol": 0}, {"vol": None}, {"amount_yi": 0}, {"amount_yi": None}):
        empty = _enrich_ohlc_with_indicators([{**source[0], **patch}])[0]
        assert empty["hasTrades"] is False and empty["referenceRatio"] is None
    assert ensure_offline_screener_baseline(db) == 1
    assert db.fetch_scalar("select vol from screener_daily_snapshot") is None
    assert db.fetch_scalar("select count(*) from limit_pool_history") == 0
    assert db.fetch_scalar("select count(*) from market_feed_receipts") == 0


def test_short_periods_do_not_substitute_listing_average_for_missing_ma():
    rows = [{"iso": "2026-01-01", "close": i} for i in range(1, 61)]
    bars = _enrich_ohlc_with_indicators(rows)
    assert bars[3]["ma5"] == bars[8]["ma10"] == bars[18]["ma20"] == bars[58]["ma60"] == 0
    assert bars[4]["ma5"] == 3 and bars[9]["ma10"] == 5.5
    assert bars[19]["ma20"] == 10.5 and bars[59]["ma60"] == 30.5
    assert bars[18]["bollU"] == bars[18]["bollL"] == 0
    assert bars[19]["bollU"] > bars[19]["ma20"] > bars[19]["bollL"]


def test_rolling_calendar_window_applies_after_indicators():
    from datetime import timedelta

    from app.domains.market.kline_service import visible_range

    rows = [{"iso": (date(2024, 8, 31) - timedelta(days=7*i)).isoformat(), "close": 80-i}
            for i in range(79, -1, -1)]
    enriched = _enrich_ohlc_with_indicators(rows)
    short = visible_range(enriched, "6m")
    assert len(short) == 27 and short[0]["iso"] == "2024-03-02"
    assert short[0]["ma20"] > 0 and short[-1]["ma60"] == 50.5
    assert visible_range(enriched, "1y")[-1] == short[-1]
    assert visible_range(enriched, "all") == enriched
    dates = [{"iso": d} for d in ("2024-02-28", "2024-02-29", "2024-08-31")]
    assert visible_range(dates, "6m") == dates[1:]
