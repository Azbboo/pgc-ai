"""Unzoned clocks from historical A-share callers represent Shanghai wall time."""

from datetime import datetime

from app.domains.market import sessions


def cn_time(value: datetime | None = None) -> datetime:
    at = value or sessions.now_cn()
    return at.astimezone(sessions.CN) if at.tzinfo else at.replace(tzinfo=sessions.CN)


def observation_time(cutoff_cn: datetime | None = None) -> datetime:
    now = cn_time()
    return min(now, cn_time(cutoff_cn)) if cutoff_cn else now
