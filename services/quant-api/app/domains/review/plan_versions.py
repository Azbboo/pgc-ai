"""Private, append-only scenario plans. Changes never create fills or orders."""

from __future__ import annotations

import hashlib
import json
import math
from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Self

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.audit.logger import write_audit_log
from app.domains.market import completed
from app.storage.duckdb_client import DuckDBClient

from . import plan_entries, plan_reports
from . import preparation as close_prep
from .plan_measurements import AlertAssessment, measure

Row = dict[str, Any]
Id = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Symbol = Annotated[str, Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")]
Price = Annotated[float, Field(gt=0, le=999999, allow_inf_nan=False, strict=True)]
Condition = Annotated[str, Field(min_length=1, max_length=120)]
Verdict = Literal["yes", "no", "unknown"]


class PlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PlanScenario(PlanInput):
    label: str = Field(min_length=1, max_length=30)
    conditions: list[Condition] = Field(min_length=1, max_length=6)
    response: str = Field(min_length=1, max_length=300)
    low: Price | None = None
    high: Price | None = None
    stop: Price | None = None
    target: Price | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if len(set(self.conditions)) != len(self.conditions):
            raise ValueError("请合并相同的核验条件")
        if (self.low is None) != (self.high is None):
            raise ValueError("请完整填写观察区间")
        if self.low and self.high and self.low > self.high:
            raise ValueError("区间下沿不能高于上沿")
        if self.stop and (self.low or self.target) and self.stop >= (self.low or self.target):
            raise ValueError("防守价必须低于观察区间或目标价")
        if self.target and self.high and self.target <= self.high:
            raise ValueError("目标价必须高于观察区间")
        return self


class PlanTerms(PlanInput):
    symbol: Symbol
    goal: str = Field(min_length=1, max_length=500)
    invalidation: str = Field(min_length=1, max_length=400)
    horizon: Literal["short", "trend", "general"] = "general"
    scenarios: list[PlanScenario] = Field(min_length=1, max_length=4)
    primary: int = Field(ge=0, le=3, strict=True)
    note_id: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def unique_scenarios(self) -> Self:
        if self.primary >= len(self.scenarios):
            raise ValueError("请选择本次跟踪的情景")
        if len({s.label for s in self.scenarios}) != len(self.scenarios):
            raise ValueError("请为每个情景使用不同名称")
        return self


class PlanCommit(PlanInput):
    plan_id: Id
    revision: int = Field(ge=0, strict=True)
    confirmed: bool = Field(strict=True)


class SaveTerms(PlanCommit):
    action: Literal["save"]
    preparation: close_prep.PreparationRef | None = None
    report: plan_reports.PlanReportRef | None = None
    terms: PlanTerms
    origin: str | None = Field(default=None, max_length=80, pattern=r"^(slot:[0-4]|pool:[\w-]+)$")
    origin_version: Id | None = None
    share_origin: bool = Field(default=False, strict=True)


class PlanEntry(PlanInput):
    id: str = Field(max_length=80, pattern=r"^(slot:[0-4]|pool:[\w-]+)$")
    version: Id


class ConnectTerms(PlanCommit):
    action: Literal["connect"]
    entries: list[PlanEntry] = Field(max_length=8)


class CheckTerms(PlanCommit):
    alert: AlertAssessment | None = None
    action: Literal["check"]
    scenario: int = Field(ge=0, le=3, strict=True)
    results: list[Verdict] = Field(min_length=1, max_length=6)
    memo: str = Field(default="", max_length=300)


class ArchiveTerms(PlanCommit):
    action: Literal["archive"]


class RestoreTerms(PlanCommit):
    action: Literal["restore"]
    from_revision: int = Field(ge=1, strict=True)


class ChangePlan(PlanInput):
    event: SaveTerms | ArchiveTerms | RestoreTerms | CheckTerms | ConnectTerms = Field(discriminator="action")


def _snapshot(row: Row) -> Row:
    return {
        **json.loads(row["payload"]),
        "revision": row["revision"],
        "plan_id": row["plan_id"],
        "action": row["action"],
        "recorded_at": row["recorded_at"].replace(tzinfo=UTC).isoformat(),
    }


def _record(db: DuckDBClient, owner: str, plan_id: str, revision: int | None = None) -> Row | None:
    clause = "" if revision is None else "AND revision = ?"
    result = db.fetchone_dict(
        f"""SELECT * FROM user_plan_versions WHERE user_id = ? AND plan_id = ? {clause}
            ORDER BY revision DESC LIMIT 1""",
        [owner, plan_id] if revision is None else [owner, plan_id, revision],
    )
    return _snapshot(result) if result else None


def plan_history(db: DuckDBClient, owner: str, plan_id: str, before: int | None) -> list[Row]:
    rows = db.fetchall_dicts(
        """SELECT * FROM user_plan_versions WHERE user_id = ? AND plan_id = ? AND revision < ?
           ORDER BY revision DESC LIMIT 30""",
        [owner, plan_id, before if before is not None else 2**63 - 1],
    )
    return [_snapshot(r) for r in rows]


def close_quotes(db: DuckDBClient, symbols: list[str]) -> dict[str, Row]:
    """One common, completed trading date. Never fill missing prices with earlier days."""
    if not symbols:
        return {}
    day = completed.latest(db)
    if not day:
        return {}
    params = ",".join("?" for _ in symbols)
    rows = db.fetchall_dicts(
        f"SELECT symbol, close FROM screener_daily_snapshot WHERE trade_date = ? AND symbol IN ({params})",
        [day, *symbols],
    )
    return {
        r["symbol"]: {"day": str(day)[:10], "price": r["close"]}
        for r in rows
        if r["close"] and math.isfinite(r["close"]) and r["close"] > 0
    }


def _status(scenario: Row, quote: Row | None) -> str:
    if not quote:
        return "待核价"
    price = quote["price"]
    if scenario["stop"] and price <= scenario["stop"]:
        return "收盘不高于防守价"
    if scenario["target"] and price >= scenario["target"]:
        return "收盘已达目标价"
    if scenario["low"] and scenario["low"] <= price <= scenario["high"]:
        return "收盘在区间内"
    return "观察中"


def list_versions(db: DuckDBClient, owner: str, archived: bool = False) -> list[Row]:
    rows = db.fetchall_dicts(
        """SELECT * FROM (
            SELECT v.*, ROW_NUMBER() OVER (PARTITION BY plan_id ORDER BY revision DESC) AS pos
            FROM user_plan_versions v WHERE user_id = ?
           ) AS ranked WHERE pos = 1 AND (action = 'archive') = ?
           ORDER BY recorded_at DESC,plan_id""",
        [owner, archived],
    )
    quotes = {} if archived else close_quotes(db, sorted({r["symbol"] for r in rows}))
    result = []
    for r in rows:
        book = _snapshot(r)
        terms = book["terms"]
        main = terms["scenarios"][terms["primary"]]
        quote = quotes.get(r["symbol"])
        result.append(
            {
                "id": "book:" + r["plan_id"],
                "symbol": r["symbol"],
                "name": book["name"],
                "status": "已归档" if archived else _status(main, quote),
                "source": "预案 · " + main["label"],
                "goal": terms["goal"],
                "version": book["version"],
                "book": book,
                "quote": quote,
                **{k: main[k] for k in ("low", "high", "stop", "target")},
            }
        )
    return result


def _terms_snapshot(db: DuckDBClient, owner: str, event: SaveTerms, previous: Row | None) -> Row:
    terms = event.terms
    if previous and (previous["terms"]["symbol"] != terms.symbol or event.origin):
        raise HTTPException(400, "请另建计划以更换股票或原始来源")
    name = db.fetch_scalar("SELECT name FROM stock_directory WHERE symbol = ?", [terms.symbol])
    if not name and not previous:
        raise HTTPException(400, "证券名录中没有该股票，请重新选择")
    origin = previous.get("origin") if previous else None
    if event.origin or event.origin_version:
        from app.domains.review.trade_plans import capture_plan, legacy_plans

        if not event.origin or not event.origin_version:
            raise HTTPException(400, "请核对原计划及其版本")
        origin = capture_plan(legacy_plans(db, owner), terms.symbol, event.origin, event.origin_version)
    note = None
    if terms.note_id:
        note = db.fetchone_dict(
            """SELECT note_id,title,thesis,counter_evidence,horizon FROM user_research_notes
               WHERE user_id = ? AND symbol = ? AND note_id = ?""",
            [owner, terms.symbol, terms.note_id],
        )
        if not note:
            raise HTTPException(400, "研究档案与计划不匹配")
    return {
        "terms": terms.model_dump(mode="json"),
        "name": name or previous["name"],
        "origin": origin,
        "note": note,
    }


def commit_plan(db: DuckDBClient, owner: str, change: ChangePlan, *, in_transaction: bool = False) -> Row:
    """Use an existing transaction when the confirmation and its plan share a receipt."""
    event = change.event
    if not event.confirmed:
        raise HTTPException(400, "请先核对并确认")
    previous = _record(db, owner, event.plan_id)
    conflict = HTTPException(409, "计划已有更新，请重新核对最新版本")
    if (previous["revision"] if previous else 0) != event.revision:
        raise conflict
    if not previous and not isinstance(event, SaveTerms):
        raise HTTPException(404, "计划不存在")
    if previous and previous["action"] == "archive" and not isinstance(event, RestoreTerms):
        raise HTTPException(409, "已归档，请先恢复计划")
    if isinstance(event, SaveTerms):
        payload = _terms_snapshot(db, owner, event, previous)
        if event.report:
            payload["report"] = plan_reports.extract(db, owner, event.terms.symbol, event.report).model_dump(
                mode="json"
            )
        if event.preparation:
            ref = "book:" + event.plan_id if previous else event.origin
            payload["preparation"] = close_prep.capture(db, owner, event.terms.symbol, event.preparation, ref)
    elif isinstance(event, RestoreTerms):
        source = _record(db, owner, event.plan_id, event.from_revision)
        if not source or source["action"] not in {"save", "restore"}:
            raise HTTPException(400, "请选择已确认的计划版本")
        payload = {k: source[k] for k in ("terms", "name", "origin", "note")}
        payload["restored_from"] = event.from_revision
        payload["preparation"] = source.get("preparation")
        payload["report"] = source.get("report")
    else:
        assert previous is not None
        payload = {
            k: previous[k] for k in ("terms", "name", "origin", "note", "generation", "version", "checks")
        }
        payload["challenge"] = previous.get("challenge")
        payload["preparation"] = previous.get("preparation")
        payload["report"] = previous.get("report")
        if isinstance(event, CheckTerms):
            scenarios = payload["terms"]["scenarios"]
            i = event.scenario
            if i >= len(scenarios) or len(event.results) != len(scenarios[i]["conditions"]):
                raise HTTPException(400, "核验项目与当前情景不一致")
            symbol = payload["terms"]["symbol"]
            payload["checks"][str(i)] = {
                "results": event.results,
                "memo": event.memo,
                "quote": close_quotes(db, [symbol]).get(symbol),
                "checked_at": datetime.now(UTC).isoformat(),
            }
            payload["checked_scenario"] = i
    revision = event.revision + 1
    # An archived entry point may have been reassigned. Restoring terms never reclaims it.
    payload["entries"] = (previous.get("entries", []) if previous and previous["action"] != "archive" else [])
    requested = None
    if isinstance(event, ConnectTerms):
        requested = [(source.id, source.version) for source in event.entries]
    if isinstance(event, SaveTerms) and event.share_origin:
        if not event.origin or not event.origin_version or previous:
            raise HTTPException(400, "共用预案需要原入口及当时的版本")
        requested = [(event.origin, event.origin_version)]
    if isinstance(event, (SaveTerms, RestoreTerms)):
        from app.domains.research.challenge import check

        payload["challenge"] = check(db, owner, payload["terms"])
        digest = f"{event.plan_id}/{revision}"
        payload.update(
            generation=revision, version=hashlib.sha256(digest.encode()).hexdigest()[:32], checks={}
        )
    at = datetime.now(UTC).replace(tzinfo=None)
    if isinstance(event, (SaveTerms, RestoreTerms)):
        payload["terms_at"] = at.replace(tzinfo=UTC).isoformat()
    elif previous:
        original = previous.get("terms_at")
        if not original:
            source = _record(db, owner, event.plan_id, previous["generation"])
            original = source["recorded_at"] if source else None
        payload["terms_at"] = original
    with (nullcontext(db) if in_transaction else db.oltp_transaction()) as tx:
        if requested is not None:
            payload["entries"] = plan_entries.confirm_entries(tx, owner, event.plan_id, payload["terms"]["symbol"], requested)
        if isinstance(event, CheckTerms) and event.alert:
            payload["checks"][str(event.scenario)]["alert"] = event.alert.model_dump()
        inserted = tx.execute_returning_one(
            """INSERT INTO user_plan_versions (user_id, plan_id, revision, symbol, action, payload, recorded_at)
               VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (user_id,plan_id,revision) DO NOTHING RETURNING revision""",
            [
                owner,
                event.plan_id,
                revision,
                payload["terms"]["symbol"],
                event.action,
                json.dumps(payload, ensure_ascii=False, allow_nan=False),
                at,
            ],
        )
        if not inserted:
            raise conflict
        measure(
            tx,
            owner,
            event.plan_id,
            revision,
            payload,
            event.action,
            at,
            event.alert if isinstance(event, CheckTerms) else None,
        )
    write_audit_log(
        db,
        category="user_action",
        action="plan_" + event.action,
        actor_user_id=owner,
        resource_type="plan",
        resource_id=event.plan_id,
        detail={"revision": revision},
    )
    return {"plan_id": event.plan_id, "revision": revision}
