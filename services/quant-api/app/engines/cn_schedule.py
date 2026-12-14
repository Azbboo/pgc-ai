"""Shanghai sessions. 2027 is provisional pending the exchange notices.

Weekday closures follow 国办发明电〔2026〕10号, including Feb 5 (New Year's Eve).
Set CN_MARKET_HOLIDAYS_OVERRIDE to a JSON object mapping each affected year
to its complete ISO closure list. Restart API and workers after changing it.
Weekends always remain closed. Unknown years have no inferred trading dates.
"""

import json
import logging
import os
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

CONFIRMED = frozenset({2025, 2026, 2027})
CLOSED: set[str] = {
    # 2025
    "2025-01-01",
    "2025-01-28",
    "2025-01-29",
    "2025-01-30",
    "2025-01-31",
    "2025-02-01",
    "2025-02-02",
    "2025-02-03",
    "2025-02-04",
    "2025-04-04",
    "2025-05-01",
    "2025-05-02",
    "2025-05-05",
    "2025-06-02",
    "2025-10-01",
    "2025-10-02",
    "2025-10-03",
    "2025-10-06",
    "2025-10-07",
    "2025-10-08",
    # 2026
    "2026-01-01",
    "2026-01-02",
    "2026-02-16",
    "2026-02-17",
    "2026-02-18",
    "2026-02-19",
    "2026-02-20",
    "2026-02-23",
    "2026-04-06",
    "2026-05-01",
    "2026-05-04",
    "2026-05-05",
    "2026-06-19",
    "2026-09-25",
    "2026-10-01",
    "2026-10-02",
    "2026-10-05",
    "2026-10-06",
    "2026-10-07",
    # 2027 (weekdays only)
    "2027-01-01",
    "2027-02-05",
    "2027-02-08",
    "2027-02-09",
    "2027-02-10",
    "2027-02-11",
    "2027-02-12",
    "2027-04-05",
    "2027-05-03",
    "2027-05-04",
    "2027-05-05",
    "2027-06-09",
    "2027-09-15",
    "2027-10-01",
    "2027-10-04",
    "2027-10-05",
    "2027-10-06",
    "2027-10-07",
}


def _calendar(raw: str) -> tuple[frozenset[int], set[str]]:
    years, closed = set(CONFIRMED), CLOSED.copy()
    override = json.loads(raw)
    if not isinstance(override, dict):
        raise ValueError("Expected a year-to-dates object for CN_MARKET_HOLIDAYS_OVERRIDE")
    for key, dates in override.items():
        if not (key.isdecimal() and len(key) == 4 and isinstance(dates, list) and dates):
            raise ValueError("Expected a full nonempty calendar per year")
        for day in dates:
            if not isinstance(day, str) or day[:4] != key or date.fromisoformat(day).isoformat() != day:
                raise ValueError("Expected ISO dates in the specified year")
        years.add(int(key))
        closed = {d for d in closed if d[:4] != key} | set(dates)
    return frozenset(years), closed


CONFIRMED, CLOSED = _calendar(os.environ.get("CN_MARKET_HOLIDAYS_OVERRIDE") or "{}")


def warn_calendar_expiry(today: date | None = None) -> None:
    today = today or datetime.now(ZoneInfo("Asia/Shanghai")).date()
    end = date(max(CONFIRMED), 12, 31)
    if (end - today).days <= 45:
        logging.getLogger(__name__).warning("CN trading calendar ends %s. Update holiday coverage.", end)


def next_cn_trading_dates(as_of_iso: str, count: int = 10) -> list[dict[str, Any]]:
    """Return next `count` CN A-share trading dates after `as_of_iso` skipping weekends and holidays."""
    try:
        cur = date.fromisoformat(str(as_of_iso)[:10])
    except ValueError:
        return []
    out: list[dict[str, Any]] = []
    guard = 0
    while len(out) < count and guard < 120:
        if cur == date.max:
            break
        cur = cur + timedelta(days=1)
        if cur.year not in CONFIRMED:
            break
        guard += 1
        iso = cur.isoformat()
        if cur.weekday() >= 5 or iso in CLOSED:
            continue
        idx = len(out) + 1
        out.append({"day_idx": idx, "iso": iso, "mmdd": iso[5:], "label": f"T+{idx}"})
    return out


def simulation_dates(as_of_iso: str, count: int = 10) -> list[dict[str, Any]]:
    """An undated scenario is possible even when the next calendar is not known."""
    dates = next_cn_trading_dates(as_of_iso, count)
    for i in range(len(dates) + 1, count + 1):
        dates.append({"day_idx": i, "label": f"T+{i}", "iso": "", "mmdd": "待定"})
    return dates
