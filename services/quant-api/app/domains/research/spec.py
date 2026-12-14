"""A confirmed, finite research scope. No trading or publication operations are expressible."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from typing import Literal, Self

from pydantic import Field, model_validator

from app.domains.account.theses import Style
from app.domains.research.library import Ref, Symbol
from app.domains.strategy.experiments import Input
from app.domains.strategy.notebook import Key, Revision

Depth = Literal["auto", "quick", "standard", "deep"]
Provider = Literal["rules", "platform", "personal"]
Role = Literal["market", "industry", "company", "capital", "quant", "events", "risk"]
ROLES: dict[str, str] = {
    "market": "市场",
    "industry": "产业",
    "company": "公司",
    "capital": "资金",
    "quant": "量价",
    "events": "情报",
    "risk": "风险",
}
STYLES = {
    "general": "综合",
    "fast": "超短",
    "leader": "龙头",
    "trend": "趋势",
    "industry": "产业",
    "quant": "量化",
    "risk": "风险",
    "custom": "自定义",
}


def fingerprint(data: object) -> str:
    return hashlib.sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def moment(value: str) -> datetime:
    at = datetime.fromisoformat(value)
    if at.tzinfo is None:
        raise ValueError("请标明当地时区")
    return at.astimezone(UTC).replace(tzinfo=None)


class Scope(Input):
    symbols: list[Symbol] = Field(min_length=1, max_length=12)
    question: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]+$")
    excerpt: str = Field(default="", max_length=2000, pattern=r"^[^\x00]*$")
    period: str = Field(default="", max_length=30)
    adjustment: str = Field(default="", max_length=30)
    source: str = Field(default="", max_length=80)
    from_day: str | None = Field(default=None, max_length=10)
    to_day: str | None = Field(default=None, max_length=10)
    depth: Depth = "auto"
    style: Style = "general"
    framework: str = Field(default="", max_length=600)
    provider: Provider = "rules"
    materials: list[Ref] = Field(default_factory=list, max_length=6)
    memories: list[Ref] = Field(default_factory=list, max_length=12)
    method: Ref | None = None
    follow: Ref | None = None
    basis: Literal["current", "frozen"] = "current"
    challenge: bool = False
    output: Literal["summary", "detailed"] = "summary"

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if len(set(self.symbols)) != len(self.symbols):
            raise ValueError("同一股票只能选择一次")
        for refs in (self.materials, self.memories):
            if len({r.key for r in refs}) != len(refs):
                raise ValueError("请移除重复的来源")
        if self.style == "custom" and not self.framework:
            raise ValueError("请补充自定义框架")
        if self.to_day:
            end = date.fromisoformat(self.to_day)
            if not date(1990, 1, 1) <= end <= date(2099, 12, 31):
                raise ValueError("日期超出支持范围")
            if self.from_day and not 0 <= (end - date.fromisoformat(self.from_day)).days <= 365:
                raise ValueError("请检查选区日期")
        elif self.from_day:
            raise ValueError("缺少截止日期")
        if self.basis == "frozen" and not self.follow:
            raise ValueError("请选择原报告")
        if self.basis == "frozen" and (self.materials or self.memories or self.method or self.to_day):
            raise ValueError("沿用旧证据时不可追加其他来源")
        return self

    @property
    def level(self) -> str:
        if self.depth != "auto":
            return self.depth
        if (
            len(self.symbols) > 2
            or self.method
            or self.materials
            or any(k in self.question for k in ("深度", "产业链", "推演", "分歧", "多角度", "深入", "财报"))
        ):
            return "deep"
        if self.challenge or len(self.symbols) > 1 or len(self.question) > 45 or self.memories:
            return "standard"
        return "quick"

    @property
    def roles(self) -> list[str]:
        if self.level == "deep":
            return list(ROLES)
        roles = ["quant", "risk"]
        if self.level == "standard":
            roles.extend(["market", "events"])
        if self.challenge or self.style in ("leader", "industry") or "行业" in self.question:
            roles.append("industry")
        if self.style in ("fast", "leader") or "资金" in self.question:
            roles.append("capital")
        if any(k in self.question for k in ["公告", "经营", "业绩", "财报"]):
            roles += ["company", "events"]
        return list(dict.fromkeys(roles))


class Task(Input):
    scope: Scope
    frequency: Literal["once", "hourly", "daily", "weekly", "close"] = "once"
    starts: str | None = Field(default=None, max_length=40)
    expires: str = Field(max_length=40)
    limit: int = Field(default=1, ge=1, le=365)
    budget: int = Field(default=0, ge=0, le=100000)
    notify: Literal["inbox", "silent"] = "inbox"
    stop: Literal["limit", "new_event", "data_gap", "matched"] = "limit"

    @model_validator(mode="after")
    def valid(self) -> Self:
        end = moment(self.expires)
        if self.starts and not timedelta(0) < end - moment(self.starts) <= timedelta(days=366):
            raise ValueError("请先确认起止时间")
        if self.frequency == "once" and self.limit != 1:
            raise ValueError("单次任务只执行一次")
        if self.frequency != "once" and (self.scope.basis == "frozen" or self.scope.to_day):
            raise ValueError("固定截止资料只能核对一次")
        if self.stop == "matched" and not self.scope.method:
            raise ValueError("请先选择个人方法")
        return self


class Submit(Input):
    key: Key
    revision: Revision = 0
    proposal: Task
    ticket: str = Field(pattern="^[a-f0-9]{64}$")
    confirmed: Literal[True]


class Control(Ref):
    action: Literal["pause", "resume", "cancel", "retry"]
    confirmed: Literal[True]
