"""US stock and ETF option listings. Never move a received contract to a new date."""

from datetime import date, timedelta
from typing import Any

from app.domains.us_options.trading_clock import is_us_market_holiday


def listing_day(day: date) -> bool:
    return day.weekday() < 5 and not is_us_market_holiday(day)


def previous_or_same(day: date) -> date:
    while not listing_day(day):
        day -= timedelta(days=1)
    return day


def monthly_day(year: int, month: int) -> date:
    # Standard stock/ETF series only. OCC 2026 Holiday and Expiration Schedule, memo 57897.
    start = date(year, month, 15)
    friday = start + timedelta(days=(4 - start.weekday()) % 7)
    return previous_or_same(friday)


def current_listings(items: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Recheck the local session date after any cache read, including across New York midnight."""
    result = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        iso = str(item.get("expiration") or "")
        try:
            day = date.fromisoformat(iso)
        except ValueError:
            continue
        if day < today or iso != day.isoformat() or not listing_day(day):
            continue
        monthly = day == monthly_day(day.year, day.month)
        result[iso] = {
            **item, "dte": (day - today).days, "is_0dte": day == today,
            "is_monthly": monthly, "is_weekly": not monthly,
            "cycle_type": "0DTE" if day == today else "MONTHLY" if monthly else "WEEKLY",
        }
    return [result[iso] for iso in sorted(result)]
