"""Personal accounts and portfolios, with an append-only owner-revision history."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.audit.logger import write_audit_log
from app.storage.duckdb_client import DuckDBClient

Market = Literal["CN_A", "US"]
BookId = Annotated[str, Field(pattern=r"^(main|[0-9a-f]{32})$")]
SH = ZoneInfo("Asia/Shanghai")
Row = dict[str, Any]


class Inputs(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid", allow_inf_nan=False)


class NewBook(Inputs):
    kind: Literal["book"]
    market: Market
    book_id: BookId | None = None
    account_name: str = Field(min_length=1, max_length=32)
    portfolio: str = Field(min_length=1, max_length=32)


class Equity(Inputs):
    kind: Literal["equity"]
    book_id: BookId
    market: Market
    equity: Decimal | None = Field(gt=0, le=1_000_000_000_000, decimal_places=2)
    as_of: date


class Exchange(Inputs):
    kind: Literal["fx"]
    cny_per_usd: Decimal | None = Field(gt=0, le=1000, decimal_places=8)
    as_of: date
    source: str = Field(min_length=1, max_length=80)


class BookChange(Inputs):
    revision: int = Field(ge=0, strict=True)
    event: NewBook | Equity | Exchange = Field(discriminator="kind")

    @model_validator(mode="after")
    def past(self) -> Self:
        if isinstance(self.event, (Equity, Exchange)) and self.event.as_of > datetime.now(SH).date():
            raise ValueError("日期不可在未来")
        return self


def catalog(db: DuckDBClient, owner: str) -> Row:
    index = {}
    fx = None
    for market in ("CN_A", "US"):
        index[market, "main"] = dict(
            market=market,
            book_id="main",
            account_name="主账户",
            portfolio="默认组合",
            currency="CNY" if market == "CN_A" else "USD",
            equity=None,
            equity_day=None,
        )
    revision = 0
    for row in db.fetchall_dicts(
        "SELECT revision,payload FROM user_capital_events WHERE user_id=? ORDER BY revision", [owner]
    ):
        event = json.loads(row["payload"])
        revision = row["revision"]
        if event["kind"] == "fx":
            fx = event if event["cny_per_usd"] is not None else None
            continue
        key = (event["market"], event["book_id"])
        if event["kind"] == "book":
            index[key] = {
                **index.get(key, {"equity": None, "equity_day": None}),
                **event,
                "currency": "CNY" if event["market"] == "CN_A" else "USD",
            }
        elif event["kind"] == "equity":
            index[key].update(equity=event["equity"], equity_day=event["as_of"])
    return {"revision": revision, "books": list(index.values()), "exchange": fx}


def require_book(db: DuckDBClient, owner: str, market: str, book_id: str, scope: str = "actual") -> None:
    if book_id == "main":
        return
    if scope == "actual" and any(
        row["market"] == market and row["book_id"] == book_id for row in catalog(db, owner)["books"]
    ):
        return
    raise HTTPException(404, "未找到该账户组合")


def save_book(db: DuckDBClient, owner: str, body: BookChange) -> Row:
    conf = catalog(db, owner)
    conflict = HTTPException(409, "账户资料已更新，请刷新核对")
    if conf["revision"] != body.revision:
        raise conflict
    data = body.event.model_dump(mode="json")
    if isinstance(body.event, (Equity, NewBook)):
        evt = body.event
        if evt.book_id:
            require_book(db, owner, evt.market, evt.book_id)
        if isinstance(evt, NewBook):
            for item in conf["books"]:
                if item["market"] == evt.market and item["book_id"] != evt.book_id:
                    if (item["account_name"], item["portfolio"]) == (evt.account_name, evt.portfolio):
                        raise HTTPException(409, "该账户已有同名组合")
            if not evt.book_id:
                data["book_id"] = uuid4().hex
    if not db.execute_returning_one(
        "INSERT INTO user_capital_events(user_id,revision,payload,recorded_at) VALUES (?,?,?,?) ON CONFLICT(user_id,revision) DO NOTHING RETURNING revision",
        [
            owner,
            body.revision + 1,
            json.dumps(data, ensure_ascii=False, allow_nan=False),
            datetime.now(UTC).replace(tzinfo=None),
        ],
    ):
        raise conflict
    write_audit_log(
        db,
        category="user_action",
        action="capital_" + data["kind"],
        actor_user_id=owner,
        resource_type="capital",
        resource_id=str(body.revision + 1),
    )
    return catalog(db, owner)
