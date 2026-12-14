"""One bounded assessment at a time. Never re-send an ambiguous external attempt."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.auth.security import AuthUser
from app.domains.audit.logger import write_audit_log
from app.domains.monitor.preferences import Row, stamp, utcnow
from app.domains.strategy.experiments import Input
from app.storage.duckdb_client import DuckDBClient

from . import methods, suite
from .methods import AssessmentMethod
from .scoring import Issue, QualityScore, RoundResult, grade, summarize
from .suite import Docket

State = Literal["queued", "running", "complete", "cancelled", "expired"]


class MethodChoice(Input):
    key: str = Field(min_length=1, max_length=40)
    version: str = Field(pattern=r"^[0-9a-f]{64}$")


class StartAssessment(Input):
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    version: str = Field(pattern=r"^[0-9a-f]{64}$")
    methods: list[MethodChoice] = Field(min_length=2, max_length=2)
    confirmed: bool
    max_calls: int = Field(ge=0, le=16)


class AssessmentSet(BaseModel):
    docket: Docket
    methods: list[AssessmentMethod]
    results: list[RoundResult]


class RecentAssessment(BaseModel):
    run_id: str
    state: State
    submitted_at: str
    updated_at: str
    expires_at: str
    version: str
    methods: list[AssessmentMethod]
    processed: int
    total: int
    failed: int


class AssessmentReport(RecentAssessment):
    docket: Docket
    results: list[RoundResult]
    scores: list[QualityScore]


def _remaining(batch: AssessmentSet):
    written = {(result.case, result.method) for result in batch.results}
    for i in range(len(batch.docket.cases)):
        for side in (0, 1):
            if (i, side) not in written:
                yield i, side


def _finish(batch: AssessmentSet, issue: Issue) -> None:
    for i, side in _remaining(batch):
        batch.results.append(grade(batch.docket, i, side, issue=issue))


def _get(db: DuckDBClient, key: str) -> Row:
    row = db.fetchone_dict("SELECT * FROM admin_research_assessments WHERE run_id=?", [key])
    if not row:
        raise HTTPException(404, "未找到这次评测")
    return row


def _deadline(row: Row, now: datetime) -> Issue | None:
    if row["slot_id"] is None:
        return None
    if row["lease_until"] is not None and row["lease_until"] <= now:
        return "timeout"
    if row["expires_at"] <= now:
        return "expired"
    return None


def _report(row: Row) -> AssessmentReport:
    batch = AssessmentSet.model_validate_json(row["payload"])
    state = row["state"]
    if issue := _deadline(row, utcnow()):
        _finish(batch, issue)
        state = "expired"
    return AssessmentReport(
        run_id=row["run_id"],
        state=state,
        submitted_at=stamp(row["submitted_at"]),
        updated_at=stamp(row["updated_at"]),
        expires_at=stamp(row["expires_at"]),
        version=batch.docket.version,
        methods=batch.methods,
        processed=len(batch.results),
        total=len(batch.docket.cases) * 2,
        failed=sum(bool(r.issue) for r in batch.results),
        docket=batch.docket,
        results=batch.results,
        scores=[summarize(batch.docket, batch.results, side) for side in (0, 1)],
    )


def get_report(db: DuckDBClient, key: str) -> AssessmentReport:
    return _report(_get(db, key))


def recent(db: DuckDBClient) -> list[RecentAssessment]:
    rows = db.fetchall_dicts("""SELECT * FROM admin_research_assessments
         ORDER BY slot_id ASC NULLS LAST,submitted_at DESC LIMIT 30""")
    return [
        RecentAssessment.model_validate(_report(row).model_dump(include=set(RecentAssessment.model_fields)))
        for row in rows
    ]


def _save(db: DuckDBClient, row: Row, batch: AssessmentSet, state: State, now: datetime) -> bool:
    slot = 1 if state in ("running", "queued") else None
    return bool(
        db.execute_returning_one(
            """UPDATE admin_research_assessments
           SET state=?, version=version+1,slot_id=?,updated_at=?,lease_until=NULL,payload=?
           WHERE run_id=? AND version=? AND slot_id=1 RETURNING version""",
            [state, slot, now, batch.model_dump_json(), row["run_id"], row["version"]],
        )
    )


def _expire(db: DuckDBClient, now: datetime) -> bool:
    row = db.fetchone_dict(
        """SELECT * FROM admin_research_assessments WHERE slot_id=1
           AND (expires_at<=? OR lease_until<=?)""",
        [now, now],
    )
    if not row:
        return False
    batch = AssessmentSet.model_validate_json(row["payload"])
    _finish(batch, _deadline(row, now) or "expired")
    return _save(db, row, batch, "expired", now)


def _audit(tx: DuckDBClient, actor: AuthUser, ip: str, key: str, action: str, **detail) -> None:
    write_audit_log(
        tx,
        category="admin_action",
        action="research_evaluation." + action,
        resource_type="research_evaluation",
        resource_id=key,
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        ip_address=ip,
        detail=detail,
    )


def create(db: DuckDBClient, actor: AuthUser, ip: str, body: StartAssessment) -> AssessmentReport:
    if not body.confirmed:
        raise HTTPException(422, "请明确确认评测范围")
    docket = suite.packet()
    menu = {m.key: m for m in methods.menu(db)}
    choices = []
    for selected in body.methods:
        m = menu.get(selected.key)
        if not m or not m.available or m.version != selected.version or docket.version != body.version:
            raise HTTPException(409, "案例、模板或模型服务有变化，请重新核对")
        choices.append(m)
    if choices[0].version == choices[1].version:
        raise HTTPException(422, "两个方案使用相同模型和模板，请更换其中一个")
    calls = len(docket.cases) * sum(m.mode == "platform" for m in choices)
    if body.max_calls != calls:
        raise HTTPException(422, "请重新确认模型调用上限")
    batch = AssessmentSet(docket=docket, methods=choices, results=[])
    for i, side in _remaining(batch):
        if choices[side].mode == "rules":
            batch.results.append(methods.local_result(docket, i, side, choices[side]))
    now = utcnow()
    _expire(db, now)
    with db.oltp_transaction() as tx:
        inserted = tx.execute_returning_one(
            """INSERT INTO admin_research_assessments
             (run_id,actor_id,slot_id,state,submitted_at,expires_at,updated_at,payload) VALUES (?,?,?,?,?,?,?,?)
             ON CONFLICT DO NOTHING RETURNING run_id""",
            [
                body.run_id,
                actor.user_id,
                1 if calls else None,
                "queued" if calls else "complete",
                now,
                now + timedelta(minutes=15),
                now,
                batch.model_dump_json(),
            ],
        )
        if not inserted:
            same = tx.fetchone_dict(
                "SELECT actor_id,payload FROM admin_research_assessments WHERE run_id=?", [body.run_id]
            )
            if (
                not same
                or same["actor_id"] != actor.user_id
                or AssessmentSet.model_validate_json(same["payload"]).methods != choices
            ):
                raise HTTPException(409, "评测仍在执行或确认记录已变化，请刷新")
        else:
            _audit(
                tx,
                actor,
                ip,
                body.run_id,
                "start",
                versions=[m.version for m in choices],
                max_calls=calls,
                packet=docket.version,
            )
    return get_report(db, body.run_id)


def cancel(db: DuckDBClient, actor: AuthUser, ip: str, key: str) -> AssessmentReport:
    now = utcnow()
    _expire(db, now)
    with db.oltp_transaction() as tx:
        row = _get(tx, key)
        if row["slot_id"] is None:
            return _report(row)
        batch = AssessmentSet.model_validate_json(row["payload"])
        _finish(batch, "cancelled")
        if not _save(tx, row, batch, "cancelled", now):
            raise HTTPException(409, "进度有变化，请刷新")
        _audit(tx, actor, ip, key, "cancel")
    return get_report(db, key)


def run_once(db: DuckDBClient) -> bool:
    """Worker-only. Lower priority than live member research. One external call per lease."""
    now = utcnow()
    if _expire(db, now):
        return True
    row = db.fetchone_dict("SELECT * FROM admin_research_assessments WHERE slot_id=1 AND state='queued'")
    if not row:
        return False
    changed = db.execute_returning_one(
        """UPDATE admin_research_assessments SET state='running',version=version+1,updated_at=?,lease_until=?
           WHERE run_id=? AND version=? AND state='queued' AND slot_id=1 AND expires_at>?
           RETURNING version""",
        [now, now + timedelta(seconds=90), row["run_id"], row["version"], now],
    )
    if not changed:
        return False
    row["version"] = changed["version"]
    row["lease_until"] = now + timedelta(seconds=90)
    batch = AssessmentSet.model_validate_json(row["payload"])
    if not db.fetch_scalar(
        """SELECT COUNT(*) FROM users u JOIN admin_research_assessments a
          ON a.actor_id=u.user_id WHERE a.run_id=? AND a.version=? AND u.role='admin' AND u.status='active'""",
        [row["run_id"], row["version"]],
    ):
        _finish(batch, "permission")
    elif row["expires_at"] <= now + timedelta(seconds=50):
        _finish(batch, "expired")
    else:
        i, side = next(_remaining(batch))
        try:
            result = methods.platform_result(db, batch.docket, i, side, batch.methods[side])
        except Exception:
            result = grade(batch.docket, i, side, issue="service")
        batch.results.append(result)
        if result.issue in ("budget", "changed", "service"):
            _finish(batch, result.issue)
    end = utcnow()
    state: State = "queued" if any(_remaining(batch)) else "complete"
    if reason := _deadline(row, end):
        _finish(batch, reason)
        state = "expired"
    _save(db, row, batch, state, end)
    return True
