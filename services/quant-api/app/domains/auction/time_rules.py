"""Bound auction reads by Shanghai sessions and distinguish pre-open archives from recalculations."""

from datetime import UTC, date, datetime, time, timedelta

from fastapi import HTTPException

from app.domains.market.sessions import CN, domestic_day
from app.domains.market.sessions import now_cn as now_cn
from app.domains.market.sessions import opening_limit as opening_limit
from app.domains.market.sessions import prior_session as prior_session
from app.domains.market.sessions import session_day as session_day


def request_day(raw: str, now: datetime | None = None) -> date:
    try:
        day = date.fromisoformat(raw)
    except ValueError:
        raise HTTPException(422, "请选择有效竞价日") from None
    if day.isoformat() != raw or day > (now or now_cn()).date():
        raise HTTPException(422, "请选择今天或此前的竞价日")
    return day


def before(td: str) -> str:
    return (date.fromisoformat(td) - timedelta(days=1)).isoformat()


def next_session(td: str) -> str | None:
    day = date.fromisoformat(td)
    following = domestic_day(day) if session_day(day) else None
    return following.isoformat() if following else None


def utc_stamp(td: str, hour: int = 9, minute: int = 25) -> datetime:
    return (
        datetime.combine(date.fromisoformat(td), time(hour, minute), tzinfo=CN)
        .astimezone(UTC)
        .replace(tzinfo=None)
    )


FREEZE_CUTOFF = time(9, 26)
FREEZE_COMMIT_CUTOFF = time(9, 27, 30)
LEGACY_FREEZE_CUTOVER = date(2026, 12, 28)
AI_CUTOFF = time(9, 29, 50)


def _naive_utc(stamp: datetime | None) -> datetime | None:
    if not stamp:
        return None
    if stamp.tzinfo is not None:
        return stamp.astimezone(UTC).replace(tzinfo=None)
    return stamp


def in_freeze_window(td: str, at: datetime) -> bool:
    return td == at.date().isoformat() and session_day(at.date()) and time(9, 25) <= at.time() < FREEZE_CUTOFF


def in_commit_window(td: str, at: datetime) -> bool:
    return (td == at.date().isoformat() and session_day(at.date())
            and time(9, 25) <= at.time() < FREEZE_COMMIT_CUTOFF)


def creation_end(day: date) -> datetime:
    """UTC exclusive bound for persisted records, never a start or write permission."""
    cutoff = time(9, 30) if day <= LEGACY_FREEZE_CUTOVER else FREEZE_COMMIT_CUTOFF
    return datetime.combine(day, cutoff, tzinfo=CN).astimezone(UTC).replace(tzinfo=None)


def in_ai_window(td: str, at: datetime) -> bool:
    return td == at.date().isoformat() and session_day(at.date()) and time(9, 25) <= at.time() < AI_CUTOFF


def created_at_call(td: str, created: datetime | None, at: datetime) -> bool:
    created_utc = _naive_utc(created)
    if not created_utc or not session_day(date.fromisoformat(td)):
        return False
    start = utc_stamp(td)
    return start <= created_utc < creation_end(date.fromisoformat(td)) and created_utc <= _naive_utc(at)


def frozen_at_call(td: str, updated: datetime | None, at: datetime) -> bool:
    updated_utc = _naive_utc(updated)
    if not updated_utc or not session_day(date.fromisoformat(td)):
        return False
    start = utc_stamp(td)
    return start <= updated_utc < start + timedelta(minutes=5) and updated_utc <= _naive_utc(at)


def frozen_row_at_call(
    td: str, created: datetime | None, updated: datetime | None, at: datetime
) -> bool:
    created_utc = _naive_utc(created)
    updated_utc = _naive_utc(updated)
    if not created_utc or not updated_utc or created_utc > updated_utc:
        return False
    return created_at_call(td, created_utc, at) and frozen_at_call(td, updated_utc, at)


def require_run_day(td: str, freeze: bool, at: datetime) -> None:
    day = request_day(td, at)
    if not session_day(day):
        raise HTTPException(422, "该日未确认开市，无法生成竞价记录")
    if freeze and day > opening_limit(at):
        raise HTTPException(422, "09:25 后才能核对竞价结果")
    if not freeze and (day != at.date() or not time(9, 20) <= at.time() < time(9, 25)):
        raise HTTPException(422, "竞价预览仅在 09:20 至 09:25 期间开放")
