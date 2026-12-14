"""Shared eligibility test for price reminders and the administrator's timing checks."""

from datetime import datetime, timedelta

from app.domains.market.sessions import CN, domestic_day
from app.utils.math_safe import safe_float

MAX_SYNC_AGE_SECONDS = 180


def in_session(cn: datetime) -> bool:
    minute = cn.hour * 60 + cn.minute
    return (570 <= minute <= 690 or 780 <= minute <= 900) and domestic_day(
        cn.date() - timedelta(days=1)
    ) == cn.date()


def eligible_batch(day: str, cn: datetime, meta: object) -> tuple[set[str], str]:
    """A date alone or unrelated heartbeat cannot establish that a quote is current."""
    if day != cn.date().isoformat() or not in_session(cn):
        return set(), "outside_current_session"
    if (
        not isinstance(meta, dict)
        or meta.get("trade_date") != day
        or meta.get("is_closed_final") is not False
    ):
        return set(), "no_intraday_sync"
    stamp = safe_float(meta.get("ts"))
    if not 0 <= cn.timestamp() - stamp <= MAX_SYNC_AGE_SECONDS:
        return set(), "stale_sync"
    if not in_session(datetime.fromtimestamp(stamp, CN)):
        return set(), "outside_current_session"
    batch = meta.get("verified_symbols")
    if isinstance(batch, list):
        symbols = {s.strip().upper() for s in batch if isinstance(s, str) and s.strip()}
        if symbols:
            return symbols, ""
    return set(), "unverified_snapshot"
