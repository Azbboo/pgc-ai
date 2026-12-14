"""Personal quotes, private writes, late snapshots, auction inputs and exact prior sessions."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.market import completed, directory_service, marks, radar_service, sessions
from app.domains.watchlist.service import fetch_enriched_watchlist
from app.storage.duckdb_client import DuckDBClient
from app.ws import intraday_flash as stream

SYM = "600410.SH"
B = "300750.SZ"
AT = datetime(2026, 12, 8, 9, 47, tzinfo=sessions.CN)


def quote(db, day, volume=100, price=10, symbol=SYM):
    db.execute(
        """INSERT OR REPLACE INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        VALUES (?,?, '样本',10,11,9,?,10,0,?,7)""",
        [f"2026-12-{day:02d}", symbol, price, volume],
    )


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: AT)
    monkeypatch.setattr(radar_service, "now_cn", lambda: AT)
    monkeypatch.setattr(radar_service, "_fetch_remote_auction_map", lambda _: {})
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        for day in (1, 2, 3, 4, 7):
            quote(store, day)
        quote(store, 5, 450, 30)
        quote(store, 6, 860, 60)
        quote(store, 8, 22, 11)
        quote(store, 9, 600, 80)
        yield store
    finally:
        store.close()


def test_search_and_personal_marks_bound_by_close_time(db):
    search = directory_service.search_full_market(db, "hstc")[0]
    assert (search["price"], search["quote_day"]) == (10, "2026-12-07")
    item = next(r for r in fetch_enriched_watchlist(db, "owner1")["items"] if r["symbol"] == SYM)
    assert item["price"] == 10 and item["quote_day"] == "2026-12-07"
    assert item["volMult"] is None and item["auc_day"] is None
    assert completed.latest(db, AT.replace(hour=15, minute=4)).day == 7
    after = marks.closing_marks(db, [SYM], now=AT.replace(hour=15, minute=5))
    assert after[SYM]["price"] == 11 and after[SYM]["volMult"] == 0.22
    assert completed.close_fields({"close": 12, "pct_chg": float("nan")}, AT.date())["chg"] is None
    assert completed.close_fields({"close": 0, "pct_chg": 0}, AT.date())["quote_day"] is None


def test_no_automatic_writes_for_public_workspace(db):
    assert not fetch_enriched_watchlist(db, "user-demo-trader")["items"]
    assert not db.fetch_scalar("SELECT count(*) FROM user_watchlists")
    assert stream._collect_user_oltp_symbols(db, "user-demo-trader") == []


def test_weekend_or_amount_cannot_replace_missing_or_invalid_volume(db):
    day = AT.date().isoformat()
    at = AT.replace(minute=45)
    compute = marks.compute_snapshot_vol_mult_map
    assert compute(db, day, [SYM], now_cn=at) == {SYM: 3.52}
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date='2026-12-07'")
    assert not compute(db, day, [SYM], now_cn=at)
    for val in (0, -1, float("inf"), float("nan")):
        quote(db, 7, val)
        assert not compute(db, day, [SYM], now_cn=at)
    quote(db, 7)
    quote(db, 8, 0)
    assert not compute(db, day, [SYM], now_cn=at)
    assert not compute(db, "2026-12-06", [SYM], now_cn=at)


def test_only_recent_receipted_instruments_override_close_without_forging_vwap(db, monkeypatch):
    quote(db, 7, symbol=B)
    quote(db, 8, price=19, symbol=B)
    receipt = AT.replace(minute=45)
    meta = {
        "ts": receipt.timestamp(),
        "trade_date": AT.date().isoformat(),
        "verified_symbols": [SYM],
        "is_closed_final": False,
    }
    monkeypatch.setattr(marks, "get_redis_runtime", lambda: SimpleNamespace(get_json=lambda _: meta))
    rows, events = stream._load_real_snapshot_feed(db, "", [SYM, B])
    ticks = {t["symbol"]: t for t in stream._build_tick_items(rows)}
    assert not events and ticks[SYM]["vwap"] is None
    assert ticks[SYM]["price"] == 11 and ticks[SYM]["vol_mult"] == 3.52
    assert ticks[B]["price"] == 10 and not ticks[B]["synced_at"]
    meta["ts"] = (AT - timedelta(seconds=181)).timestamp()
    assert marks.display_marks(db, [SYM])[SYM]["price"] == 10
    meta["ts"] = (AT + timedelta(seconds=1)).timestamp()
    assert not marks.verified_marks(db, [SYM], AT)


def test_opening_score_requires_matched_finite_inputs(db):
    base = {"auc_vol": 10, "auc_amt": 1e7, "m_price": 1.1, "auc_vol_ratio": 2, "auc_pct_chg": 0}
    mark = radar_service._auction_mark
    assert mark(base, SYM, "2026-12-08")["aucPct"] == 0
    for key, value in [
        ("m_price", 0),
        ("auc_vol", -1),
        ("auc_amt", float("inf")),
        ("auc_vol_ratio", "N/A"),
        ("auc_pct_chg", float("nan")),
        ("auc_vol_ratio", -1),
    ]:
        assert mark({**base, key: value}, SYM, "2026-12-08") is None
    db.execute(
        """INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_vol,auc_amt,auc_pct_chg,auc_vol_ratio)
        VALUES ('2026-12-08',?,'样本',10,2000,1e8,0,2)""",
        [SYM],
    )
    item = next(r for r in fetch_enriched_watchlist(db, "owner2")["items"] if r["symbol"] == SYM)
    assert item["auc_day"] == "2026-12-08" and item["quote_day"] == "2026-12-07" and item["aucPct"] == 0
    db.execute("UPDATE daily_auction SET auc_pct_chg = 'NaN'::DOUBLE")
    assert not radar_service.auction_map_for_day(db, "2026-12-08", [SYM])
