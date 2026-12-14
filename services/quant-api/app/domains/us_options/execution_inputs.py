"""Manual US fills. All amounts refer to the user's own USD executions."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from app.domains.account.books import BookId, Inputs
from app.domains.us_options.observations import NY
from app.engines.us_options.flow_detector import parse_occ_symbol

Ref = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
Money = Annotated[Decimal, Field(ge=0, le=100_000_000, decimal_places=6)]
Value = Annotated[Decimal, Field(gt=0, le=100_000_000, decimal_places=6)]
Ticker = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9.\-]{0,15}$")]


def eastern(value: str) -> datetime:
    naive = datetime.fromisoformat(value)
    clock = naive.replace(tzinfo=NY)
    if naive.year < 1970 or clock.utcoffset() != clock.replace(fold=1).utcoffset():
        raise ValueError("请核对美东时间，避开夏令时切换的重复或不存在时段")
    return clock


class Execution(Inputs):
    at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$")
    spot: Value | None = None
    note: str = Field(default="", max_length=600)

    @field_validator("at")
    @classmethod
    def occurred(cls, value: str) -> str:
        if eastern(value).astimezone(UTC) > datetime.now(UTC):
            raise ValueError("请输入已发生的美东成交时间")
        return value


class Cash(Inputs):
    quantity: Value
    price: Money
    fee: Money
    iv_pct: Decimal | None = Field(default=None, gt=0, le=2000, decimal_places=4)

    @field_validator("price", "fee", "quantity", "iv_pct", mode="before")
    @classmethod
    def amount(cls, v: object) -> object:
        if isinstance(v, bool):
            raise ValueError("请按成交单填写数字")
        return v


class Opening(Cash):
    side: Literal["long", "short"]
    occ: str = Field(default="", max_length=32)
    multiplier: int = Field(strict=True, ge=1, le=10000)

    @field_validator("occ")
    @classmethod
    def contract(cls, value: str) -> str:
        if value and not parse_occ_symbol(value):
            raise ValueError("请核对合约代码")
        return value.upper().removeprefix("O:")

    @model_validator(mode="after")
    def validate_open(self) -> Self:
        if not self.price:
            raise ValueError("开仓成交价应大于零")
        if self.occ:
            if self.quantity % 1 or self.quantity > 1_000_000:
                raise ValueError("期权张数须为正整数并在范围内")
        elif self.multiplier != 1 or self.iv_pct is not None:
            raise ValueError("正股按股记录，不填写波动率")
        return self


class Start(Execution):
    kind: Literal["open"]
    symbol: Ticker
    strategy: str = Field(min_length=1, max_length=48)
    event: str = Field(default="", max_length=200)
    legs: list[Opening] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def same_symbol(self) -> Self:
        for leg in self.legs:
            if leg.occ:
                details = parse_occ_symbol(leg.occ)
                if not details or details[0] != self.symbol or details[1] < self.at[:10]:
                    raise ValueError("合约须匹配标的，开仓日不可晚于到期日")
        return self


class Closing(Cash):
    leg: Ref
    outcome: Literal["trade", "expire", "exercise", "assigned", "cash"]


class Exit(Execution):
    kind: Literal["close"]
    group: Ref
    legs: list[Closing] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if len(set(x.leg for x in self.legs)) != len(self.legs):
            raise ValueError("同一腿不可重复提交")
        return self


class Review(Inputs):
    kind: Literal["review"]
    group: Ref
    result: Literal["met", "missed", "mixed", "unclear"]
    event_impact: str = Field(default="", max_length=600)
    note: str = Field(min_length=1, max_length=1000)


class Void(Inputs):
    kind: Literal["void"]
    target: Ref


class JournalChange(Inputs):
    book_id: BookId
    revision: int = Field(strict=True, ge=0)
    event: Start | Exit | Review | Void = Field(discriminator="kind")
    action: Literal["preview", "commit"]
    confirmed: bool = Field(strict=True, default=False)
    receipt: str = Field(default="", pattern=r"^(|[a-f0-9]{64})$")

    @model_validator(mode="after")
    def checked(self) -> Self:
        if self.action == "commit" and (not self.confirmed or not self.receipt):
            raise ValueError("请先预览核对本次成交")
        if self.action == "preview" and (self.confirmed or self.receipt):
            raise ValueError("预览不会记账")
        return self
