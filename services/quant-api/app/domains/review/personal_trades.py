"""Personal A-share journal. Plan references never create or price a fill."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domains.account.books import BookId, require_book
from app.domains.audit.logger import write_audit_log
from app.domains.market import completed
from app.domains.monitor.discipline import after_confirmation
from app.domains.review import inventory
from app.domains.review.case_references import TradeCaseRef, freeze_case
from app.domains.review.inventory import money as _money
from app.domains.review.inventory import positions as _positions
from app.domains.review.plan_facade import capture_plan, journal_plans
from app.storage.duckdb_client import DuckDBClient

Account = Literal["actual", "paper"]
SHANGHAI = ZoneInfo("Asia/Shanghai")
Sequence = Annotated[int, Field(gt=0, strict=True)]


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Fill(Event):
    kind: Literal["fill"]
    symbol: str = Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")
    name: str = Field(min_length=1, max_length=64)
    at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?$")
    side: Literal["buy", "sell"]
    price: Decimal = Field(gt=0, le=999999, decimal_places=4)
    quantity: int = Field(gt=0, le=999999999, strict=True)
    fee: Decimal | None = Field(default=None, ge=0, le=9999999, decimal_places=2)
    reason: str = Field(default="", max_length=500)
    plan: str = Field(default="", max_length=80, pattern=r"^(|slot:[0-4]|book:[0-9a-f]{32}|pool:[\w-]+)$")
    plan_version: str = Field(default="", pattern=r"^(|[a-f0-9]{32})$")

    @field_validator("at")
    @classmethod
    def validate_date(cls, value: str) -> str:
        dt = datetime.fromisoformat(value).replace(tzinfo=SHANGHAI)
        if dt > datetime.now(SHANGHAI):
            raise ValueError("请填写已发生的成交时间")
        return value


class Review(Event):
    kind: Literal["review"]
    seq: Sequence
    note: str = Field(max_length=1000)
    discipline: Literal["planned", "adapted", "unplanned", ""]
    mistake: Literal["timing", "size", "exit", "emotion", "other", ""] = ""
    lesson: str = Field(default="", max_length=500)
    thesis: Literal["valid", "changed", "invalid", "unclear", ""] = ""
    success: bool = Field(default=False, strict=True)
    case_ref: TradeCaseRef | None = None


class Void(Event):
    kind: Literal["void"]
    seq: Sequence


class Daily(Event):
    kind: Literal["daily"]
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    complete: bool = Field(strict=True)
    unplanned: bool = Field(strict=True)
    reason: str = Field(default="", max_length=500)
    reflection: str = Field(default="", max_length=1000)
    tomorrow: str = Field(default="", max_length=500)

    @field_validator("day")
    @classmethod
    def validate_day(cls, value: str) -> str:
        if datetime.strptime(value, "%Y-%m-%d").date() > datetime.now(SHANGHAI).date():
            raise ValueError("请选择今天或更早的日期")
        return value


class ChangeRequest(Event):
    account: Account
    book_id: BookId | None = None
    revision: int = Field(ge=0, strict=True)
    event: Fill | Review | Void | Daily = Field(discriminator="kind")


def _apply(
    fills: dict[int, dict[str, Any]], daily: dict[str, dict[str, Any]], seq: int, event: dict[str, Any]
) -> None:
    kind = event.pop("kind")
    if kind == "daily":
        previous = daily.get(event["day"])
        event["review_seq"] = seq
        history = previous["versions"] if previous else []
        history.append(event.copy())
        daily[event["day"]] = {**event, "versions": history}
        return
    if kind == "fill":
        fills[seq] = {
            **event,
            "seq": seq,
            "note": "",
            "discipline": "",
            "mistake": "",
            "lesson": "",
            "thesis": "",
            "success": False,
            "realized": None,
        }
        return
    ref = event["seq"]
    if ref not in fills:
        raise HTTPException(400, "未找到该笔成交，请核对最新流水")
    if kind == "void":
        del fills[ref]
    elif kind == "review":
        event["review_seq"] = seq
        fills[ref].setdefault("review_history", []).append(event.copy())
        fills[ref].update(event)


def _mark_positions(
    db: DuckDBClient, positions: dict[str, dict[str, Any]]
) -> tuple[str | None, float | None]:
    """Only mark inventory using a dated close after its most recent fill."""
    if not positions:
        return None, 0.0
    latest = completed.latest(db)
    as_of = str(latest)[:10] if latest else None
    quotes: dict[str, Decimal] = {}
    params = ",".join("?" for _ in positions)
    industries = {
        row["symbol"]: str(row["industry"] or "").strip() or None
        for row in db.fetchall_dicts(
            f"SELECT symbol, industry FROM stock_directory WHERE symbol IN ({params})", list(positions)
        )
    }
    if as_of:
        rows = db.fetchall_dicts(
            f"SELECT symbol, close FROM screener_daily_snapshot WHERE trade_date = ? AND symbol IN ({params})",
            [as_of, *positions],
        )
        for row in rows:
            price = Decimal(str(row["close"] or 0))
            if price.is_finite() and price > 0:
                quotes[row["symbol"]] = price
    changes = inventory.factor_changes(db, positions, as_of) if as_of else {}
    unrealized = Decimal(0)
    complete = True
    for symbol, p in positions.items():
        last = p.pop("last_fill")
        close = quotes.get(symbol) if as_of and last <= as_of + "T15:00:00" else None
        p.update(
            close=None,
            valuation=None,
            unrealized=None,
            industry=industries.get(symbol),
            factor_day=changes.get(symbol),
        )
        if close is not None:
            valuation = close * p["quantity"]
            unrealized += valuation - p["cost"]
            p.update(
                close=float(close), valuation=_money(valuation), unrealized=_money(valuation - p["cost"])
            )
        else:
            complete = False
        p["average"] = float((p["cost"] / p["quantity"]).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
        p["cost"] = _money(p["cost"])
    return as_of, _money(unrealized) if complete else None


def active_records(
    db: DuckDBClient, owner: str, account: Account, book_id: str | None = None, *, with_times: bool = False
) -> tuple[int, dict[int, inventory.Row], dict[str, inventory.Row], dict[int, inventory.Row]]:
    if book_id is not None:
        require_book(db, owner, "CN_A", book_id, account)
    rows = db.fetchall_dicts(
        "SELECT seq, payload, recorded_at FROM user_trade_journal WHERE user_id = ? AND account = ? ORDER BY seq",
        [owner, account],
    )
    revision = rows[-1]["seq"] if rows else 0
    active: dict[int, dict[str, Any]] = {}
    adjustments: dict[int, inventory.Row] = {}
    daily: dict[str, dict[str, Any]] = {}
    for row in rows:
        event = json.loads(row["payload"])
        if with_times and event["kind"] in ("fill", "inventory"):
            event["entered_at"] = row["recorded_at"].replace(tzinfo=ZoneInfo("UTC"))
        if event["kind"] == "inventory":
            adjustments[row["seq"]] = {**event, "seq": row["seq"]}
            continue
        if event["kind"] == "cancel_inventory":
            adjustments.pop(event["seq"], None)
            continue
        if event["kind"] == "daily" and event.get("book_id", "main") != (book_id or "main"):
            continue
        if event["kind"] in ("review","daily"):
            event["reviewed_at"] = row["recorded_at"].replace(tzinfo=ZoneInfo("UTC")).isoformat()
        _apply(active, daily, row["seq"], event)
    if book_id is not None:
        active = {seq: item for seq, item in active.items() if item.get("book_id", "main") == book_id}
        adjustments = {k: v for k, v in adjustments.items() if v["book_id"] == book_id}
    return revision, active, daily, adjustments


def load_journal(
    db: DuckDBClient,
    owner: str,
    account: Account,
    change: ChangeRequest | None = None,
    *,
    book_id: str | None = None,
) -> dict[str, Any]:
    if change:
        book_id = change.book_id
    revision, active, daily, changes = active_records(db, owner, account, book_id)
    conflict = HTTPException(409, "账本已有更新，请重新读取")
    if change and (change.revision != revision or change.account != account):
        raise conflict
    plans = journal_plans(db, owner)
    if change:
        payload = change.event.model_dump(mode="json")
        if isinstance(change.event, (Fill, Daily)):
            payload["book_id"] = book_id or "main"
        elif active.get(change.event.seq, {}).get("book_id", "main") != (book_id or "main"):
            raise HTTPException(400, "请在这笔成交所属的组合内操作")
        if isinstance(change.event, Review):
            payload.update(freeze_case(
                active, change.event.seq, book_id or "main", change.event.case_ref,
                explicit="case_ref" in change.event.model_fields_set,
            ))
        if isinstance(change.event, Fill):
            fill = change.event
            snapshot = capture_plan(plans, fill.symbol, fill.plan, fill.plan_version)
            payload["plan_snapshot"] = snapshot
            payload["plan_version"] = snapshot["version"] if snapshot else ""
        revision += 1
        recorded = datetime.now(ZoneInfo("UTC"))
        entry = payload.copy()
        if isinstance(change.event, (Review,Daily)):
            entry["reviewed_at"] = recorded.isoformat()
        _apply(active, daily, revision, entry)

    for item in active.values():
        item.pop("reference_hash", None)
    fills = sorted(active.values(), key=lambda f: (f["at"], f["seq"]))
    adjustments = sorted(changes.values(), key=inventory.order)
    positions, realized = _positions(fills, adjustments)
    cost = sum((p["cost"] for p in positions.values()), Decimal(0))
    as_of, unrealized = _mark_positions(db, positions)
    # A concurrent append at this revision must fail, including a retry of the same POST.
    if change:
        inserted = db.execute_returning_one(
            """
            INSERT INTO user_trade_journal (user_id, account, seq, payload, recorded_at)
            VALUES (?, ?, ?, ?, ?) ON CONFLICT (user_id, account, seq) DO NOTHING RETURNING seq
            """,
            [
                owner,
                account,
                revision,
                json.dumps(payload, ensure_ascii=False),
                recorded.replace(tzinfo=None),
            ],
        )
        if not inserted:
            raise conflict
        write_audit_log(
            db,
            category="user_action",
            action="trade_journal_" + change.event.kind,
            actor_user_id=owner,
            resource_type="trade_journal",
            resource_id=str(revision),
            detail={"account": account},
        )
    result: dict[str, Any] = {
        "account": account,
        "book_id": book_id,
        "revision": revision,
        "as_of": as_of,
        "positions": list(positions.values()),
        "plans": plans,
        "fills": fills,
        "adjustments": adjustments,
        "cash_income": _money(inventory.net_cash(adjustments)),
        "daily": daily,
        "cost": _money(cost),
        "realized": _money(realized),
        "unrealized": unrealized,
        "fees_missing": sum(1 for f in fills if f["fee"] is None),
    }
    if change:
        after_confirmation(
            db,
            owner,
            result,
            touched=change.event.seq if isinstance(change.event, Review) else None,
            day=change.event.day if isinstance(change.event, Daily) else None,
        )
    return result
