"""US Options & Equities Trading Session State Machine (America/New_York DST-aware)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

NY_TZ = ZoneInfo("America/New_York")
BJT_TZ = ZoneInfo("Asia/Shanghai")

UsMarketSession = Literal["PRE_MARKET", "REGULAR", "INDEX_EXTENDED", "AFTER_HOURS", "CLOSED"]

_SESSION_LABELS_CN: dict[UsMarketSession, str] = {
    "PRE_MARKET": "盘前",
    "REGULAR": "盘中",
    "INDEX_EXTENDED": "指数延展",
    "AFTER_HOURS": "盘后",
    "CLOSED": "休市",
}


@dataclass(frozen=True)
class UsSessionStatus:
    session: UsMarketSession
    session_label_cn: str
    is_trading_day: bool
    is_market_open: bool
    is_extended_hours: bool
    is_eod_archive_window: bool
    is_dst: bool
    timezone_abbr: str
    trade_date: str
    et_time_str: str
    bjt_time_str: str
    observed_at: datetime

    def to_dict(self) -> dict[str, object]:
        return {
            "session": self.session,
            "session_label_cn": self.session_label_cn,
            "is_trading_day": self.is_trading_day,
            "is_market_open": self.is_market_open,
            "is_extended_hours": self.is_extended_hours,
            "is_eod_archive_window": self.is_eod_archive_window,
            "is_dst": self.is_dst,
            "timezone_abbr": self.timezone_abbr,
            "trade_date": self.trade_date,
            "et_time_str": self.et_time_str,
            "bjt_time_str": self.bjt_time_str,
        }


def _observed_holiday(d: date) -> date:
    if d.weekday() == 5:  # Saturday -> Friday
        return d - timedelta(days=1)
    if d.weekday() == 6:  # Sunday -> Monday
        return d + timedelta(days=1)
    return d


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    if month == 12:
        last_day = date(year, 12, 31)
    else:
        last_day = date(year, month + 1, 1) - timedelta(days=1)
    offset = (last_day.weekday() - weekday) % 7
    return last_day - timedelta(days=offset)


def _easter_sunday(year: int) -> date:
    """Meeus/Jones/Butcher Gregorian Easter algorithm."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month = (h + ell - 7 * m + 114) // 31
    day = ((h + ell - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def us_market_holidays(year: int) -> set[date]:
    """Return observed NYSE/OPRA full-day market holidays for `year`."""
    holidays: set[date] = {
        _observed_holiday(date(year, 1, 1)),  # New Year's Day
        _nth_weekday_of_month(year, 1, 0, 3),  # MLK Jr. Day (3rd Mon Jan)
        _nth_weekday_of_month(year, 2, 0, 3),  # Presidents' Day (3rd Mon Feb)
        _easter_sunday(year) - timedelta(days=2),  # Good Friday
        _last_weekday_of_month(year, 5, 0),  # Memorial Day (last Mon May)
        _observed_holiday(date(year, 7, 4)),  # Independence Day
        _nth_weekday_of_month(year, 9, 0, 1),  # Labor Day (1st Mon Sep)
        _nth_weekday_of_month(year, 11, 3, 4),  # Thanksgiving (4th Thu Nov)
        _observed_holiday(date(year, 12, 25)),  # Christmas Day
    }
    if year >= 2022:
        holidays.add(_observed_holiday(date(year, 6, 19)))  # Juneteenth
    return {h for h in holidays if h.year == year}


def is_us_market_holiday(d: date) -> bool:
    return d in us_market_holidays(d.year)


def regular_end(day: date) -> time:
    """Standard annual pattern checked against https://www.nyse.com/trade/hours-calendars (2026–28).
    Instrument-specific extensions are excluded from personal alerts.
    """
    thanksgiving = _nth_weekday_of_month(day.year, 11, 3, 4)
    early = day == thanksgiving + timedelta(days=1) or (day.month, day.day) in ((7, 3), (12, 24))
    return time(13 if early else 16)


def regular_close(expiration: str) -> datetime:
    day = date.fromisoformat(expiration)
    return datetime.combine(day, regular_end(day), NY_TZ)


def get_ny_session_dict(now_utc: datetime | None = None) -> dict[str, object]:
    return get_us_market_session(now_utc).to_dict()


def get_us_market_session(now_utc: datetime | None = None) -> UsSessionStatus:
    """Compute DST-aware NY session state and dual ET/BJT formatted timestamps."""
    if now_utc is None:
        aware_utc = datetime.now(UTC)
    elif now_utc.tzinfo is None:
        aware_utc = now_utc.replace(tzinfo=UTC)
    else:
        aware_utc = now_utc.astimezone(UTC)

    now_ny = aware_utc.astimezone(NY_TZ)
    now_bjt = aware_utc.astimezone(BJT_TZ)

    ny_date = now_ny.date()
    ny_time = now_ny.time()
    is_dst = bool(now_ny.dst())
    tz_abbr = "EDT" if is_dst else "EST"

    is_trading_day = ny_date.weekday() < 5 and not is_us_market_holiday(ny_date)

    close = regular_end(ny_date).hour
    if not is_trading_day:
        session: UsMarketSession = "CLOSED"
    elif time(4, 0) <= ny_time < time(9, 30):
        session = "PRE_MARKET"
    elif time(9, 30) <= ny_time < time(close, 0):
        session = "REGULAR"
    elif time(close, 0) <= ny_time < time(close, 15):
        session = "INDEX_EXTENDED"
    elif time(close, 15) <= ny_time < time(close + 4, 0):
        session = "AFTER_HOURS"
    else:
        session = "CLOSED"

    is_eod_archive_window = is_trading_day and ny_time >= time(close, 30)

    return UsSessionStatus(
        session=session,
        session_label_cn=_SESSION_LABELS_CN[session],
        is_trading_day=is_trading_day,
        is_market_open=session in ("REGULAR", "INDEX_EXTENDED"),
        is_extended_hours=session in ("PRE_MARKET", "AFTER_HOURS"),
        is_eod_archive_window=is_eod_archive_window,
        is_dst=is_dst,
        timezone_abbr=tz_abbr,
        trade_date=ny_date.isoformat(),
        observed_at=now_ny,
        et_time_str=f"{now_ny.strftime('%Y-%m-%d %H:%M:%S')} {tz_abbr}",
        bjt_time_str=f"{now_bjt.strftime('%Y-%m-%d %H:%M:%S')} BJT",
    )
