"""A fixed exchange session for the isolated option-rule and paper-ledger checks."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

AT = datetime(2026, 12, 1, 10, 45, tzinfo=ZoneInfo("America/New_York"))


class DecisionClock(datetime):
    @classmethod
    def now(cls, tz=None):
        mark = AT - timedelta(minutes=15)
        return mark.astimezone(tz) if tz else mark.replace(tzinfo=None)


def observed(price: float, iv: float):
    return dict(
        price=price,
        iv=iv,
        timestamp_et=AT.isoformat(),
        source_mode="advanced_live",
        is_delayed=False,
        delay_minutes=0,
    )
