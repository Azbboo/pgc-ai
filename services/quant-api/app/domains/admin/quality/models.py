"""Data quality checks are read-only, bounded summaries of local evidence."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Market = Literal["CN_A", "US", "platform"]
State = Literal["pass", "attention", "error", "unknown", "idle"]


class QualityExample(BaseModel):
    label: str
    note: str
    symbol: str | None = None


def stock(symbol: str, note: str) -> QualityExample:
    code = str(symbol).upper()
    if not re.fullmatch(r"[0-9]{6}[.](?:SH|BJ|SZ)|[A-Z][A-Z0-9.-]{0,14}", code):
        return QualityExample(label="代码异常", note=note)
    return QualityExample(label=code, note=note, symbol=code)


class QualityCheck(BaseModel):
    key: str
    market: Market = "CN_A"
    label: str
    source: str
    state: State
    summary: str
    next_step: str
    impact: list[str]
    facts: dict[str, str]
    examples: list[QualityExample] = Field(default_factory=list)
    matched: int | None = None
    total: int | None = None
    day: str | None = None


class QualityReport(BaseModel):
    captured_at: datetime
    checks: list[QualityCheck]
    run_id: str | None = None


class QualityRun(BaseModel):
    run_id: str
    captured_at: datetime
    counts: dict[str, int]


class QualityCase(BaseModel):
    case_id: str
    check_key: str
    opened_at: datetime
    reviewed_at: datetime | None
    revision: int
    state: Literal["open", "resolved"]
    first_run: str
    last_run: str
    initial: QualityCheck
    latest: QualityCheck


class QualityHistory(BaseModel):
    runs: list[QualityRun]
    cases: list[QualityCase]


class OpenCase(BaseModel):
    run_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    check_key: str = Field(pattern=r"^[a-z_]{1,64}$")


class ReviewCase(BaseModel):
    revision: int = Field(ge=1)


def coverage(matched: int, total: int) -> str:
    return f"{matched:,} / {total:,}" if total else "无对照分母"


def level(matched: int, total: int) -> State:
    if not total:
        return "unknown"
    if not matched:
        return "error"
    return "attention" if matched < total else "pass"


def stamp(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    return str(value) if value else "未记录"
