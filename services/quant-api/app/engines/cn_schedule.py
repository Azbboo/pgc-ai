"""Published Shanghai schedules. Dates outside confirmed years have no day labels."""

from datetime import date, timedelta
from typing import Any

CONFIRMED = frozenset({2025, 2026})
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
}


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
