from datetime import date

from app.domains.us_options.expirations import current_listings, monthly_day


def test_stock_and_etf_monthly_expiry_observes_non_trading_friday():
    # OCC 57897 -- June and December are different even though the 19th/18th are both Fridays.
    assert monthly_day(2026, 6) == date(2026, 6, 18)
    assert monthly_day(2026, 12) == date(2026, 12, 18)


def test_listings_do_not_reschedule_contracts_or_retain_previous_day_counters():
    today = date(2026, 12, 13)
    rows = [{"expiration": f"2026-12-{d:02}", "is_0dte": True, "dte": 0} for d in (25,24,13,11,18,24,35)]
    current = current_listings(rows,today)
    assert [r["expiration"] for r in current] == ["2026-12-18","2026-12-24"]
    assert [r["dte"] for r in current] == [5,11]
    assert [r["cycle_type"] for r in current] == ["MONTHLY","WEEKLY"]
    assert current_listings(current,date(2026,12,18))[0]["is_0dte"]
    assert len(current_listings(current,date(2026,12,19))) == 1
