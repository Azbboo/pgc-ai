"""Preview an A-share statement change and append only its confirmed, unchanged version."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from fastapi import HTTPException
from pydantic import Field, field_validator, model_validator

from app.domains.audit.logger import write_audit_log
from app.domains.monitor.discipline import after_confirmation
from app.domains.review import inventory
from app.domains.review import personal_trades as journal
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
Units = Annotated[int, Field(gt=0, le=999_999_999, strict=True)]


class Statement(journal.Event):
    symbol: str = Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")
    at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
    note: str = Field(default="", max_length=240)

    @field_validator("at")
    @classmethod
    def occurred(cls, stamp: str) -> str:
        if datetime.fromisoformat(stamp).replace(tzinfo=journal.SHANGHAI) > datetime.now(journal.SHANGHAI):
            raise ValueError("请核对实际入账时间")
        return stamp


class OpeningBalance(Statement):
    category: Literal["opening"]
    quantity: Units
    amount: Decimal = Field(ge=0, le=1_000_000_000_000, decimal_places=2, allow_inf_nan=False)


class UnitChange(Statement):
    category: Literal["shares"]
    previous: Units
    quantity: Units

    @model_validator(mode="after")
    def changed(self) -> Self:
        if self.previous == self.quantity:
            raise ValueError("请核对数量变化")
        return self


class CashPosting(Statement):
    category: Literal["cash"]
    amount: Decimal = Field(ge=-1_000_000_000, le=1_000_000_000, decimal_places=2, allow_inf_nan=False)

    @field_validator("amount")
    @classmethod
    def nonzero(cls, value: Decimal) -> Decimal:
        if value == 0:
            raise ValueError("请核对实际现金变动")
        return value


class CancelPosting(journal.Event):
    category: Literal["cancel"]
    seq: journal.Sequence


class Reconciliation(journal.Event):
    account: journal.Account
    book_id: journal.BookId
    revision: int = Field(ge=0, strict=True)
    event: OpeningBalance | UnitChange | CashPosting | CancelPosting = Field(discriminator="category")
    action: Literal["preview", "commit"]
    receipt: str = Field(default="", pattern=r"^(|[0-9a-f]{64})$")
    confirmed: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def checked(self) -> Self:
        if self.action == "commit" and not (self.receipt and self.confirmed):
            raise ValueError("请预览并确认对账结果")
        if self.action == "preview" and (self.receipt or self.confirmed):
            raise ValueError("预览时不写入账本")
        return self


def _project(symbol: str, fills: dict[int, Row], adjustments: dict[int, Row]) -> Row:
    rows = [p.copy() for p in adjustments.values() if p["symbol"] == symbol]
    positions, realized = inventory.positions(
        [f.copy() for f in fills.values() if f["symbol"] == symbol], rows
    )
    current = positions.get(symbol, {})
    return {
        "quantity": current.get("quantity", 0),
        "cost": inventory.money(current.get("cost", Decimal(0))),
        "realized": inventory.money(realized),
        "cash_income": inventory.money(inventory.net_cash(rows)),
    }


def _entry(
    db: DuckDBClient, request: Reconciliation, fills: dict[int, Row], adjustments: dict[int, Row]
) -> Row:
    event = request.event
    if isinstance(event, CancelPosting):
        if event.seq not in adjustments:
            raise HTTPException(400, "找不到待撤销的对账记录")
        return {"kind": "cancel_inventory", "book_id": request.book_id, "seq": event.seq}
    name = db.fetch_scalar("SELECT name FROM stock_directory WHERE symbol = ?", [event.symbol])
    if not name:
        name = next((f["name"] for f in fills.values() if f["symbol"] == event.symbol), None)
    if not name:
        name = next((a["name"] for a in adjustments.values() if a["symbol"] == event.symbol), None)
    if not name:
        raise HTTPException(400, "未找到该股票，请从搜索结果中选择")
    # Two identical cash changes for a stock must be reconciled before saving.
    if isinstance(event, CashPosting) and any(
        a["category"] == "cash"
        and a["symbol"] == event.symbol
        and a["at"] == event.at
        and Decimal(a["amount"]) == event.amount
        for a in adjustments.values()
    ):
        raise HTTPException(400, "同一时间已有该笔现金变动，请核对明细")
    return {
        "kind": "inventory",
        "book_id": request.book_id,
        "name": name,
        **event.model_dump(mode="json"),
    }


def reconcile(db: DuckDBClient, owner: str, request: Reconciliation) -> Row:
    account, book = request.account, request.book_id
    revision, fills, _, adjustments = journal.active_records(db, owner, account, book)
    conflict = HTTPException(409, "组合或对账内容已更新，请重新预览")
    if revision != request.revision:
        raise conflict
    payload = _entry(db, request, fills, adjustments)
    projected = adjustments.copy()
    if isinstance(request.event, CancelPosting):
        item = projected.pop(request.event.seq)
    else:
        item = projected[revision + 1] = {**payload, "seq": revision + 1}
    symbol = item["symbol"]
    before = _project(symbol, fills, adjustments)
    after = _project(symbol, fills, projected)
    summary = {"item": item, "before": before, "after": after}
    spec = [owner, account, book, revision, payload, summary]
    encoded = json.dumps(spec, ensure_ascii=False, allow_nan=False, sort_keys=True).encode()
    receipt = hashlib.sha256(encoded).hexdigest()
    if request.action == "preview":
        return {**summary, "committed": False, "receipt": receipt}
    if not hmac.compare_digest(request.receipt, receipt):
        raise conflict

    # All writes, including imports and reviews, compete for the same next sequence.
    saved = db.execute_returning_one(
        """INSERT INTO user_trade_journal (user_id,account,seq,payload,recorded_at) VALUES (?,?,?,?,?)
           ON CONFLICT (user_id,account,seq) DO NOTHING RETURNING seq""",
        [
            owner,
            account,
            revision + 1,
            json.dumps(payload, ensure_ascii=False, allow_nan=False),
            datetime.now(UTC).replace(tzinfo=None),
        ],
    )
    if not saved:
        raise conflict
    write_audit_log(
        db,
        category="user_action",
        action="journal_" + request.event.category,
        actor_user_id=owner,
        resource_type="trade_journal",
        resource_id=str(revision + 1),
        detail={"account": account, "book_id": book},
    )
    data = journal.load_journal(db, owner, account, book_id=book)
    after_confirmation(db, owner, data)
    return {**summary, "committed": True, "journal": data}
