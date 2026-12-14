"""Isolate personal book edits across tabs. Never round-trip unrelated slots or trades."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from math import isfinite
from typing import Annotated, Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.auth.provisioning import default_empty_slots, ensure_user_risk_book
from app.domains.audit.logger import write_audit_log
from app.domains.review.risk_book_service import _plan_terms, load_risk_book
from app.domains.screener.pool_records import check_reference
from app.domains.trading_agent.profile_service import get_trading_profile, lock_member
from app.schemas import PositionSlot, TradeMirrorEntry
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_pct_change

Row = dict[str, Any]
Ticker = Annotated[str, Field(min_length=6, max_length=12)]


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Picks(Change):
    kind: Literal["picks"]
    add: list[Ticker] = Field(default_factory=list, max_length=200)
    remove: list[Ticker] = Field(default_factory=list, max_length=200)


class Notes(Change):
    kind: Literal["notes"]
    previous_regime: str
    previous_theme: str
    regime: str = Field(max_length=128)
    theme: str = Field(max_length=128)
    add: list[Ticker] = Field(default_factory=list, max_length=200)
    remove: list[Ticker] = Field(default_factory=list, max_length=200)


class ScenarioBasis(Change):
    profile_revision: int | None = Field(default=None, ge=0)
    pool_id: str | None = Field(default=None, min_length=1, max_length=64)
    version: str | None = Field(default=None, pattern=r"^[a-f0-9]{24}$")


class Slot(Change):
    kind: Literal["slot"]
    index: int = Field(ge=0, le=4)
    expected_symbol: str = Field(max_length=16)
    expected_locked_at: str | None = Field(max_length=64)
    value: PositionSlot | None
    basis: ScenarioBasis | None = None


class AddRecord(Change):
    kind: Literal["add_log"]
    entry: TradeMirrorEntry


class RemoveRecord(Change):
    kind: Literal["remove_log"]
    id: str = Field(min_length=1, max_length=128)


BookChange = Annotated[Picks | Notes | Slot | AddRecord | RemoveRecord, Field(discriminator="kind")]


def _read(raw: Any) -> list:
    return (json.loads(raw) if isinstance(raw, str) else raw) or []


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _ticker(raw: str) -> str:
    ticker = normalize_symbol(raw)
    if len(ticker) != 9 or not ticker[:6].isdigit() or normalize_symbol(ticker[:6]) != ticker:
        raise HTTPException(422, "请核对股票代码")
    return ticker


def _picks(row: Row, add: list[str], remove: list[str]) -> str:
    added = [_ticker(v) for v in add]
    removed = {_ticker(v) for v in remove}
    if removed.intersection(added):
        raise HTTPException(422, "请勿同时加入和移除同一只股票")
    old = [normalize_symbol(v) for v in _read(row["sop_picks_json"])]
    return _dump(list(dict.fromkeys(v for v in [*old, *added] if v and v not in removed)))


def _edit_slot(db: DuckDBClient, row: Row, op: Slot, now: datetime) -> dict:
    slots = _read(row["slots_json"])
    empty = default_empty_slots()
    slots = (slots + empty[len(slots) :])[:5]
    old = slots[op.index] or {}
    if str(old.get("symbol") or "").upper() != op.expected_symbol.upper() or (
        old.get("locked_at") or None
    ) != (op.expected_locked_at or None):
        raise HTTPException(409, "该格计划已在其他页面变动，请刷新后再操作")
    patch = {}
    if op.value is None:
        slots[op.index] = empty[op.index]
    else:
        new = op.value.model_dump(
            include={"symbol", "name", "theme", "note", "trig", "stop", "target", "planned_pct"}
        )
        sym = new["symbol"] = _ticker(new["symbol"])
        if op.value.slot_idx != op.index or not all(
            isfinite(new[k]) for k in ("stop", "trig", "target", "planned_pct")
        ):
            raise HTTPException(422, "请核对计划编号、价位和比例")
        if not (0 < new["stop"] < new["trig"] < new["target"] and 0 <= new["planned_pct"] <= 100):
            raise HTTPException(422, "请确认防守价低于观察价，目标价高于观察价，仓位在 0 至 100% 之间")
        if any(i != op.index and (s or {}).get("symbol") == sym for i, s in enumerate(slots)):
            raise HTTPException(409, "已有该股票的盯盘计划，请刷新后再操作")
        if db.fetch_scalar(
            """SELECT COUNT(*) FROM stock_selection_pool
                  WHERE UPPER(symbol)=? AND pool_role IN ('WATCH_META','REJECT')""",
            [sym],
        ):
            raise HTTPException(422, "这只股票已被列为观察反例，暂不能加入五格计划")
        same = _plan_terms(old) == _plan_terms(new)
        new.update(
            slot_idx=op.index,
            status="WAITING",
            locked_at=old.get("locked_at") if same else now.replace(tzinfo=UTC).isoformat(),
        )
        slots[op.index] = new
        patch["sop_picks_json"] = _picks(row, [sym], [])
    patch["slots_json"] = _dump(slots)
    return patch


def _edit_logs(row: Row, op: AddRecord | RemoveRecord) -> str:
    logs = _read(row["trade_logs_json"])
    if isinstance(op, RemoveRecord):
        return _dump([item for item in logs if item.get("id") != op.id])
    item = op.entry.model_dump()
    item["symbol"] = _ticker(item["symbol"])
    try:
        item["trade_date"] = date.fromisoformat(item["trade_date"]).isoformat()
    except ValueError as exc:
        raise HTTPException(422, "请核对成交日期") from exc
    if not 1 <= len(item["id"]) <= 128:
        raise HTTPException(422, "请核对日志编号")
    for key in ("entry_price", "exit_price"):
        if not isfinite(item[key]) or round(item[key], 2) <= 0:
            raise HTTPException(422, "请核对两笔成交价")
        item[key] = round(item[key], 2)
    item["pnl_pct"] = safe_pct_change(item["exit_price"], item["entry_price"], 0)
    existing = next((v for v in logs if v.get("id") == item["id"]), None)
    if existing and existing != item:
        raise HTTPException(409, "相同编号的日志已存在，请先核对")
    if not existing:
        logs.append(item)
    return _dump(logs)


def apply_change(db: DuckDBClient, owner: str, op: BookChange) -> Row:
    if not owner or owner == "user-demo-trader":
        raise HTTPException(403, "请先登录个人账户")
    with db.oltp_transaction() as tx:
        if isinstance(op, Slot) and op.basis is not None:
            basis = op.basis
            if not op.value:
                raise HTTPException(422, "请核对试算计划")
            lock_member(tx, owner)
            if (
                basis.profile_revision is not None
                and get_trading_profile(tx, owner)["revision"] != basis.profile_revision
            ):
                raise HTTPException(409, "个人设置已更新，请重新核对单只仓位上限")
            if basis.pool_id or basis.version:
                check_reference(
                    tx,
                    owner,
                    basis.pool_id,
                    basis.version,
                    _ticker(op.value.symbol),
                    op.value.trig,
                    op.value.stop,
                    op.value.target,
                )
        ensure_user_risk_book(tx, owner)
        lock = " FOR UPDATE" if hasattr(tx, "oltp") else ""
        row = tx.fetchone_dict("SELECT * FROM user_risk_book WHERE user_id=?" + lock, [owner])
        if not row:
            raise HTTPException(404, "未找到个人计划")
        now = datetime.now(UTC).replace(tzinfo=None)
        if isinstance(op, (Picks, Notes)):
            patch = {"sop_picks_json": _picks(row, op.add, op.remove)}
            if isinstance(op, Notes):
                if (row["sop_regime"] or "") != op.previous_regime or (
                    row["sop_theme"] or ""
                ) != op.previous_theme:
                    raise HTTPException(409, "另一窗口已保存新计划，请先复制本页笔记再刷新核对")
                patch.update(sop_regime=op.regime, sop_theme=op.theme)
        elif isinstance(op, Slot):
            patch = _edit_slot(tx, row, op, now)
        else:
            patch = {"trade_logs_json": _edit_logs(row, op)}
        # Field names come exclusively from the branches above.
        columns = ",".join(f"{key}=?" for key in patch)
        tx.execute(
            f"UPDATE user_risk_book SET {columns},updated_at=?,revision=revision+1 WHERE user_id=?",
            [*patch.values(), now, owner],
        )
    write_audit_log(
        db,
        category="user_action",
        action="risk_book_save",
        actor_user_id=owner,
        resource_type="risk_book",
        resource_id=owner,
        detail={"op": op.kind},
    )
    return load_risk_book(db, owner)
