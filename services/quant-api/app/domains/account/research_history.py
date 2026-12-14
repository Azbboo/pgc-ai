"""Private, immutable close observations. The latest projection is kept on the same note."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, FiniteFloat, TypeAdapter

from app.storage.duckdb_client import DuckDBClient


class CloseCheck(BaseModel):
    as_of: date
    evidence: str
    checked_at: datetime | None
    status: Literal["updated", "due", "archived"]
    close: FiniteFloat | None = None
    prev_close: FiniteFloat | None = None
    change_pct: FiniteFloat | None = None


class CheckHistory(BaseModel):
    total: int
    checks: list[CloseCheck]


checks_adapter = TypeAdapter(list[CloseCheck])


def stored_checks(row: dict[str, Any]) -> list[CloseCheck]:
    if row["check_history"] is not None:
        return checks_adapter.validate_json(row["check_history"])
    # Preserve the last pre-migration observation. Its execution time and raw prices are unknown.
    if row["track_date"] and row["track_evidence"]:
        return [
            CloseCheck(
                as_of=row["track_date"],
                evidence=row["track_evidence"],
                status="archived",
                checked_at=None,
            )
        ]
    return []


def history(db: DuckDBClient, owner: str, note_id: str, offset: int, limit: int) -> CheckHistory:
    rows = db.fetchall_dicts(
        """SELECT check_history,track_date,track_evidence FROM user_research_notes
           WHERE user_id = ? AND note_id = ?""",
        [owner, note_id],
    )
    if not rows:
        raise HTTPException(404, "未找到该研究档案")
    try:
        records = stored_checks(rows[0])
    except ValueError:
        raise HTTPException(503, "核验历史暂不可读，请稍后重试") from None
    return CheckHistory(total=len(records), checks=records[::-1][offset : offset + limit])
