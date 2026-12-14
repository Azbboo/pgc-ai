"""Resolve the plan timeline on read, without a writable timer or dependence on login dates."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from app.storage.duckdb_client import DuckDBClient


def parse_datetime(val: Any) -> datetime | None:
    if not val:
        return None
    try:
        dt = val if isinstance(val, datetime) else datetime.fromisoformat(str(val).strip().replace("Z", "+00:00"))
        return dt.astimezone(UTC).replace(tzinfo=None) if dt.tzinfo is not None else dt
    except (ValueError, TypeError, OverflowError):
        return None


def _queue(row: dict[str, Any]) -> list[dict[str, Any]]:
    raw = row.get("resume_json")
    if not raw:
        return []
    queue = json.loads(raw)
    if not isinstance(queue, list):
        raise ValueError("会员接续记录格式错误")
    return queue


def schedule_after_change(
    row: dict[str, Any] | None,
    now: datetime,
    *,
    upgrade: bool,
    extend: bool,
) -> str | None:
    """Renewals preserve the queue, upgrades prepend the unused part of the current term."""
    if not row or not (upgrade or extend):
        return None
    if extend:
        return row.get("resume_json")
    expires = parse_datetime(row.get("expires_at"))
    remaining = (expires - now) // timedelta(microseconds=1) if expires else None
    segment = {"plan_code": row["plan_code"], "remaining_us": remaining}
    return json.dumps([segment, *_queue(row)])


def scheduled_terms(row: dict[str, Any]) -> list[dict[str, Any]]:
    start = parse_datetime(row.get("expires_at"))
    if not start or row.get("status") != "ACTIVE" or not row.get("resume_json"):
        return []
    terms = []
    for item in _queue(row):
        duration = item["remaining_us"]
        end = start + timedelta(microseconds=duration) if duration is not None else None
        terms.append({"plan_code": item["plan_code"], "starts_at": start, "expires_at": end})
        if end is None:
            break
        start = end
    return terms


def active_term(row: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Keep the original row untouched. An expired queue never grants additional days."""
    terms = scheduled_terms(row)
    for index, term in enumerate(terms):
        if term["starts_at"] > now:
            break
        if term["expires_at"] is None or term["expires_at"] > now:
            remaining = _queue(row)[index + 1:]
            return {**row, **term, "source": "RESUMED", "resume_json": json.dumps(remaining) if remaining else None}
    if terms and terms[-1]["expires_at"] and terms[-1]["expires_at"] <= now:
        return {**row, **terms[-1], "source": "RESUMED", "resume_json": None}
    return row


def get_membership(db: DuckDBClient, user_id: str, now: datetime) -> dict[str, Any] | None:
    row = db.fetchone_dict(
        """
        SELECT plan_code, status, starts_at, expires_at, source, resume_json
        FROM user_memberships WHERE user_id = ?
        """,
        [user_id],
    )
    return active_term(row, now) if row else None
