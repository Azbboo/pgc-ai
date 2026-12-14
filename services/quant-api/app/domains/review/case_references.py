"""One explicit, immutable, private citation to a previously marked execution."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

Row = dict[str, Any]


class TradeCaseRef(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    seq: int = Field(gt=0, le=2**63 - 1)
    review_seq: int = Field(gt=0, le=2**63 - 1)


def freeze_case(
    active: dict[int, Row], target: int, book_id: str, reference: TradeCaseRef | None, *, explicit: bool
) -> Row:
    """Resolve the source from this account. Never copy another citation, prices or account values."""
    current = active.get(target, {})
    saved = current.get("case_ref")
    selected = reference.model_dump() if reference else None
    if saved and (not explicit or saved == selected):
        return {"case_ref": saved, "case_snapshot": current.get("case_snapshot")}
    if not selected:
        return {"case_ref": None, "case_snapshot": None}
    source = active.get(selected["seq"])
    if (
        not source
        or not current
        or source.get("book_id", "main") != book_id
        or (source["at"], source["seq"]) >= (current["at"], target)
        or source.get("review_seq") != selected["review_seq"]
        or not (source.get("success") or source.get("mistake"))
        or not (source.get("lesson") or source.get("note"))
    ):
        raise HTTPException(409, "引用的案例已变化或不属于此组合，请重新选择")
    fields = ("symbol", "name", "side", "at", "reviewed_at", "lesson", "note", "mistake", "success")
    return {"case_ref": selected, "case_snapshot": {key: source.get(key) for key in fields}}


def reference_text(event: Row) -> str | None:
    saved = event.get("case_snapshot")
    if not saved:
        return None
    caption = saved["at"].replace("T", " ") + " " + saved["name"]
    return "复盘时引用　" + caption + " · " + (saved["lesson"] or saved["note"])
