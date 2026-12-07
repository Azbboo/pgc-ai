"""Pure validation and serialization helpers for Announcements domain."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status

from app.domains.membership.entitlement import _parse_dt

VALID_KINDS = frozenset({"BANNER", "INBOX"})
VALID_SEVERITIES = frozenset({"INFO", "WARN", "IMPORTANT"})
VALID_STATUSES = frozenset({"DRAFT", "PUBLISHED", "ARCHIVED"})


def now_utc_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def iso_str(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    dt = _parse_dt(val)
    return dt.isoformat() if dt is not None else str(val)


def parse_plans_json(raw: Any) -> list[str]:
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            items = parsed if isinstance(parsed, list) else []
        except Exception:
            items = []
    else:
        items = []
    seen: list[str] = []
    for p in items:
        clean = str(p or "").strip().lower()
        if clean and clean not in seen:
            seen.append(clean)
    return seen


def parse_schedule_bound(raw: str | None, field_name: str) -> datetime | None:
    if raw is None or not str(raw).strip():
        return None
    parsed = _parse_dt(raw)
    if parsed is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{field_name} 时间格式无效",
        )
    return parsed


def validate_schedule_window(starts_at: datetime | None, ends_at: datetime | None) -> None:
    if starts_at is not None and ends_at is not None and ends_at <= starts_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="结束时间 ends_at 必须晚于开始时间 starts_at",
        )


def serialize_admin_row(row: dict[str, Any], read_count: int = 0) -> dict[str, Any]:
    return {
        "announcement_id": str(row["announcement_id"]),
        "title": str(row.get("title") or ""),
        "content": str(row.get("content") or ""),
        "kind": str(row.get("kind") or "INBOX").upper(),
        "severity": str(row.get("severity") or "INFO").upper(),
        "target_plans": parse_plans_json(row.get("target_plans_json")),
        "status": str(row.get("status") or "DRAFT").upper(),
        "starts_at": iso_str(row.get("starts_at")),
        "ends_at": iso_str(row.get("ends_at")),
        "created_by": str(row["created_by"]) if row.get("created_by") else None,
        "read_count": int(read_count),
        "created_at": iso_str(row.get("created_at")),
        "updated_at": iso_str(row.get("updated_at")),
    }
