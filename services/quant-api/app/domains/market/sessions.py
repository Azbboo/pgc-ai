"""Shanghai trading schedules. Unknown years intentionally have no inferred target day."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.engines.cn_schedule import CLOSED as _CN_MARKET_HOLIDAYS
from app.engines.cn_schedule import CONFIRMED as CONFIRMED
from app.engines.cn_schedule import next_cn_trading_dates

CN = ZoneInfo("Asia/Shanghai")
# SSE 2024-12-23 (10767108) and 2025-12-22 (10802507). Recheck before expanding.


def calendar_contract() -> dict:
    """Export configured schedules, including provisional dates, to the desk."""
    return {
        "years": sorted(CONFIRMED),
        "closed": sorted(item for item in _CN_MARKET_HOLIDAYS if int(item[:4]) in CONFIRMED),
    }


def domestic_day(floor: date) -> date | None:
    days = next_cn_trading_dates(floor.isoformat(), count=1)
    if not days:
        return None
    result = date.fromisoformat(days[0]["iso"])
    return result if result.year in CONFIRMED else None


def after_overnight(event: datetime) -> date | None:
    cn = event.astimezone(CN)
    # Before the auction, today's session is still in the future.
    return domestic_day(cn.date() - timedelta(days=int(cn.time() < time(9, 15))))


def closed_through(now: datetime) -> date:
    cn = now.astimezone(CN)
    return cn.date() - timedelta(days=int(cn.time() < time(15, 5)))


def now_cn() -> datetime:
    return datetime.now(CN)


def session_day(d: date) -> bool:
    return d.year in CONFIRMED and domestic_day(d - timedelta(days=1)) == d


def opening_limit(at: datetime) -> date:
    return at.date() - timedelta(days=int(at.time() < time(9, 25)))


def prior_session(td: str) -> str | None:
    day = date.fromisoformat(td)
    for delta in range(1, 22):
        candidate = day - timedelta(days=delta)
        if candidate.year not in CONFIRMED:
            return None
        if session_day(candidate):
            return candidate.isoformat()
    return None


def recent_sessions(day: str, count: int) -> list[str]:
    result = [day]
    while len(result) < count:
        previous = prior_session(result[-1])
        if not previous:
            break
        result.append(previous)
    return result[::-1]


def confirmed_between(start: date, end: date) -> list[date]:
    """Configured sessions only, inclusive. Avoid iterating through unsupported years."""
    days = []
    for year in sorted(CONFIRMED):
        first = max(start, date(year, 1, 1))
        last = min(end, date(year, 12, 31))
        for offset in range((last - first).days + 1):
            current = first + timedelta(days=offset)
            if current.weekday() < 5 and current.isoformat() not in _CN_MARKET_HOLIDAYS:
                days.append(current)
    return days
