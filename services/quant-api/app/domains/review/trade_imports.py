"""Reconcile and append a confirmed journal import as an indivisible set of normal events."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import uuid4

from duckdb import ConstraintException
from fastapi import HTTPException
from pydantic import Field, model_validator
from sqlalchemy.exc import IntegrityError

from app.domains.audit.logger import write_audit_log
from app.domains.monitor.discipline import after_confirmation
from app.domains.review import personal_trades as journal
from app.domains.review.import_parsing import MappedFill, Row, directory, execution_key, parse_line
from app.storage.duckdb_client import DuckDBClient

MAX_LINES = 200
Index = Annotated[int, Field(ge=1, le=MAX_LINES, strict=True)]


class ImportRequest(journal.Event):
    account: journal.Account
    book_id: journal.BookId | None = None
    revision: int = Field(ge=0, strict=True)
    action: Literal["preview", "commit"]
    rows: list[MappedFill] = Field(default_factory=list, max_length=MAX_LINES)
    skip: list[Index] = Field(default_factory=list, max_length=MAX_LINES)
    undo_batch: str = Field(default="", pattern=r"^(|[0-9a-f]{32})$")
    receipt: str = Field(default="", pattern=r"^(|[0-9a-f]{64})$")
    confirmed: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if bool(self.rows) == bool(self.undo_batch):
            raise ValueError("一次只能导入或撤销一批记录")
        if len(set(self.skip)) != len(self.skip) or any(i > len(self.rows) for i in self.skip):
            raise ValueError("跳过的行号无效")
        if self.action == "commit" and (not self.confirmed or not self.receipt):
            raise ValueError("请先核对结果并确认")
        if self.action == "preview" and (self.confirmed or self.receipt):
            raise ValueError("本次只预览，不写入")
        return self


def _digest(data: Any) -> str:
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _read_rows(
    db: DuckDBClient, owner: str, request: ImportRequest, active: dict[int, Row]
) -> tuple[list[Row], list[Row]]:
    stocks = directory(db, request.rows)
    lines: list[Row] = []
    events: list[Row] = []
    seen: dict[tuple[Any, ...], list[tuple[str, str]]] = {}
    ids: set[str] = set()
    for item in active.values():
        key = execution_key(item)
        ref = item.get("reference_hash", "")
        seen.setdefault(key, []).append((ref, "账本已有相同成交"))
        if ref:
            ids.add(ref)
    for i, raw in enumerate(request.rows, start=1):
        event, errors = parse_line(raw, stocks)
        line: Row = {"row": i, "skipped": i in request.skip, "issues": errors, "fill": None}
        lines.append(line)
        if not event:
            continue
        line["fill"] = _details(event)
        key = execution_key(event)
        ref = _digest([owner, request.account, event["at"][:10], raw.reference]) if raw.reference else ""
        matches = seen.get(key, [])
        # Distinct broker execution references allow legitimate split executions with identical terms.
        if ref and ref in ids:
            errors.append("当日成交编号重复")
        elif matches and (not ref or any(not old_ref for old_ref, _ in matches)):
            errors.append(matches[0][1])
        if errors or line["skipped"]:
            continue
        seen.setdefault(key, []).append((ref, f"与本批第 {i} 笔重复"))
        if ref:
            ids.add(ref)
            event["reference_hash"] = ref
        event.update(source_row=i, plan_snapshot=None, book_id=request.book_id or "main")
        events.append(event)
    return lines, events


def _details(fill: Row) -> Row:
    return {k: fill[k] for k in ("symbol", "name", "at", "side", "price", "quantity", "fee", "reason")}


def _reversal(batch: str, active: dict[int, Row]) -> tuple[list[Row], list[Row]]:
    originals = [f for f in active.values() if f.get("batch") == batch]
    if not originals:
        raise HTTPException(409, "没有可撤销的记录，请重新核对账本")
    lines = [{"row": f["source_row"], "skipped": False, "issues": [], "fill": _details(f)} for f in originals]
    return lines, [{"kind": "void", "seq": f["seq"], "undo_batch": batch} for f in originals]


def _totals(active: dict[int, Row], adjustments: dict[int, Row]) -> Row:
    ordered = sorted((f.copy() for f in active.values()), key=lambda f: (f["at"], f["seq"]))
    positions, realized = journal._positions(ordered, adjustments.values())
    return {
        "count": len(active),
        "positions": len(positions),
        "cost": journal._money(sum((p["cost"] for p in positions.values()), Decimal(0))),
        "realized": journal._money(realized),
        "missing": sum(f["fee"] is None for f in ordered),
    }


def _reconcile(
    active: dict[int, Row], events: list[Row], revision: int, adjustments: dict[int, Row]
) -> tuple[Row | None, str]:
    projected = active.copy()
    for seq, event in enumerate(events, start=revision + 1):
        journal._apply(projected, {}, seq, event.copy())
    try:
        return _totals(projected, adjustments), ""
    except HTTPException as exc:
        if exc.status_code != 400:
            raise
        return None, str(exc.detail)


def _append(db: DuckDBClient, owner: str, request: ImportRequest, events: list[Row]) -> str:
    # One multi-row statement, no per-row conflict skipping. The first PK collision rejects every row.
    batch = request.undo_batch or uuid4().hex
    params: list[Any] = []
    recorded = datetime.now(UTC).replace(tzinfo=None)
    for seq, event in enumerate(events, start=request.revision + 1):
        payload = event if request.undo_batch else {**event, "batch": batch}
        params.extend(
            [owner, request.account, seq, json.dumps(payload, ensure_ascii=False, allow_nan=False), recorded]
        )
    values = ",".join("(?, ?, ?, ?, ?)" for _ in events)
    try:
        db.execute(
            f"INSERT INTO user_trade_journal (user_id, account, seq, payload, recorded_at) VALUES {values}",
            params,
        )
    except (ConstraintException, IntegrityError):
        raise HTTPException(409, "账本已变化，整批未写入，请重新预览") from None
    write_audit_log(
        db,
        category="user_action",
        action="trade_import_undo" if request.undo_batch else "trade_import",
        actor_user_id=owner,
        resource_type="trade_journal",
        resource_id=batch,
        detail={"account": request.account, "count": len(events)},
    )
    return batch


def handle_import(db: DuckDBClient, owner: str, request: ImportRequest) -> Row:
    revision, active, _, adjustments = journal.active_records(
        db, owner, request.account, request.book_id or "main"
    )
    if request.revision != revision:
        raise HTTPException(409, "账本已更新，请重新核对本批记录")
    if request.undo_batch:
        lines, events = _reversal(request.undo_batch, active)
    else:
        lines, events = _read_rows(db, owner, request, active)

    before = _totals(active, adjustments)
    after, problem = None, ""
    if any(line["issues"] and not line["skipped"] for line in lines):
        problem = "请更正或跳过有问题的记录后再核对"
    elif not events:
        problem = "至少保留一笔成交"
    else:
        after, problem = _reconcile(active, events, revision, adjustments)
    receipt = (
        _digest([owner, request.account, request.book_id or "main", revision, lines, events, after])
        if after
        else ""
    )
    result = {
        "lines": lines,
        "before": before,
        "after": after,
        "problem": problem,
        "receipt": receipt,
        "count": len(events),
        "committed": False,
    }
    if request.action == "commit":
        if problem or not receipt or not hmac.compare_digest(request.receipt, receipt):
            raise HTTPException(409, "核对内容已变化，请重新预览")
        batch = _append(db, owner, request, events)
        result.update(
            committed=True,
            batch=batch,
            journal=journal.load_journal(db, owner, request.account, book_id=request.book_id),
        )
        after_confirmation(
            db,
            owner,
            result["journal"],
        )
    return result
