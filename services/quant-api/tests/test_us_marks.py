"""Portfolio values must come from a dated quote made after entry."""

from datetime import datetime, timedelta

import pytest

from app.domains.us_options.marks import QuoteBook
from app.domains.us_options.observations import NY
from app.domains.us_options.quote_timing import observation_time

NOW = datetime(2026, 12, 1, 10, 45, tzinfo=NY)
OPENED = NOW - timedelta(hours=1)
CODE = "NVDA261218C00150000"


def book(at=NOW, *, quote_lag=0, trade_lag=0, delay=0, contract=None, **changes):
    quotes = QuoteBook(None, None)
    quotes.now = NOW
    flags = dict(is_delayed=bool(delay), delay_minutes=delay)
    common = dict(
        **flags, source_mode="starter_delayed" if delay else "advanced_live", trade_date=at.date().isoformat()
    )
    quotes.cache["NVDA", ""] = {
        **common,
        "symbol": "NVDA",
        "price": 150,
        "timestamp_et": at.isoformat(),
        **changes,
    }
    leg = {
        **flags,
        "occ_symbol": CODE,
        "underlying": "NVDA",
        "expiration": "2026-12-18",
        "mid": 4.25,
        "last": 4.19,
        "quoted_at": (at - timedelta(minutes=quote_lag)).isoformat(),
        "traded_at": (at - timedelta(minutes=trade_lag)).isoformat(),
        **(contract or {}),
    }
    quotes.cache["NVDA", "2026-12-18"] = {
        **common,
        "underlying": "NVDA",
        "expiration": "2026-12-18",
        "as_of": at.isoformat(),
        "lookup": {CODE: leg},
        **changes,
    }
    return quotes


@pytest.mark.parametrize("occ", ["", CODE])
def test_book_marks_only_coherent_post_entry_quotes(occ):
    q = book()
    assert q.mark("NVDA", occ, OPENED)["price"] == (4.25 if occ else 150)
    assert q.mark("NVDA", occ, NOW + timedelta(seconds=1))["reason"] == "报价早于开仓"
    assert q.mark("NVDA", occ, "")["reason"] == "开仓时间待核"
    delayed = book(at=NOW - timedelta(minutes=15), delay=15).mark("NVDA", occ, OPENED)
    assert delayed["price"] and delayed["delayed"] and not delayed["reason"]


@pytest.mark.parametrize("occ", ["", CODE])
@pytest.mark.parametrize(
    "changes",
    [
        {"at": NOW + timedelta(seconds=1)},
        {"at": NOW - timedelta(minutes=4)},
        {"delay": 15},
        {"delay": 15, "at": NOW - timedelta(minutes=19)},
        {"source_mode": "starter_delayed"},
        {"source_mode": "historical"},
        {"historical": True},
        {"synthetic_ticks": True},
        {"trade_date": "2026-12-02"},
        {"delay_minutes": "?"},
        {"delay_minutes": 99999999999},
        {"is_delayed": True},
    ],
)
def test_malformed_prices_stay_reference_only(changes, occ):
    val = book(**changes).mark("NVDA", occ, OPENED)
    assert val["price"] is None and val["reference"] and val["reason"]


def test_midpoint_and_last_are_not_interchangeable():
    recent = book(quote_lag=10).mark("NVDA", CODE, OPENED)
    assert recent["price"] == 4.19 and recent["method"] == "最近成交"
    after_entry = book(quote_lag=1).mark("NVDA", CODE, NOW - timedelta(seconds=10))
    assert after_entry["price"] == 4.19
    assert book(quote_lag=-1, trade_lag=-1).mark("NVDA", CODE, OPENED)["price"] is None
    assert book(contract={"is_delayed": True}).mark("NVDA", CODE, OPENED)["price"] is None


def test_regular_option_hours_and_extended_equity_hours():
    pre_market = NOW.replace(hour=8)
    q = book(at=pre_market)
    q.now = pre_market
    entry = pre_market - timedelta(minutes=1)
    assert q.mark("NVDA", CODE, entry)["reason"] == "非交易时段"
    assert q.mark("NVDA", "", entry)["price"] == 150
    stock = q.cache["NVDA", ""]
    assert observation_time(stock, stock["timestamp_et"], pre_market) is None
