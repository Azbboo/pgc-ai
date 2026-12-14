"""Snapshots are immutable. A case can clear only on a new, successful inspection."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from app.auth.security import AuthUser
from app.domains.audit.logger import write_audit_log
from app.storage.duckdb_client import DuckDBClient

from .models import OpenCase, QualityCase, QualityCheck, QualityHistory, QualityReport, QualityRun

CONFLICT = "记录已更新，请刷新后重试"


def _utc(at: datetime) -> datetime:
    return at.astimezone(UTC).replace(tzinfo=None)


def _audit(tx: Any, actor: AuthUser, ip: str, action: str, id_: str, **detail) -> None:
    write_audit_log(
        tx,
        category="admin_action",
        action="quality." + action,
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        ip_address=ip,
        resource_type="data_quality",
        resource_id=id_,
        detail=detail,
    )


def _save(tx: Any, actor: AuthUser, report: QualityReport) -> QualityReport:
    item = report.model_copy(deep=True, update={"run_id": str(uuid4())})
    tx.execute(
        """INSERT INTO admin_quality_runs(run_id,actor_id,captured_at,payload)
           VALUES (?,?,?,?)""",
        [item.run_id, actor.user_id, _utc(item.captured_at), item.model_dump_json()],
    )
    return item


def capture(db: DuckDBClient, actor: AuthUser, ip: str, report: QualityReport) -> QualityReport:
    with db.oltp_transaction() as tx:
        item = _save(tx, actor, report)
        _audit(tx, actor, ip, "capture", item.run_id, counts=dict(Counter(c.state for c in item.checks)))
        return item


def report_by_id(db: DuckDBClient, run_id: str) -> QualityReport:
    raw = db.fetch_scalar("SELECT payload FROM admin_quality_runs WHERE run_id=?", [run_id])
    if not raw:
        raise HTTPException(404, "找不到这次检查")
    return QualityReport.model_validate_json(raw)


def _check(report: QualityReport, key: str) -> QualityCheck:
    for c in report.checks:
        if c.key == key:
            return c
    raise HTTPException(404, "这份报告没有该项检查")


def _cases(db: DuckDBClient, case_id: str | None = None) -> list[QualityCase]:
    condition = "WHERE c.case_id=?" if case_id else ""
    rows = db.fetchall_dicts(
        f"""SELECT c.case_id,c.check_key,c.opened_at,c.reviewed_at,c.revision,c.state,c.first_run,c.last_run,
        a.payload AS first_payload,b.payload AS last_payload
        FROM admin_quality_cases c JOIN admin_quality_runs a ON a.run_id=c.first_run
        JOIN admin_quality_runs b ON b.run_id=c.last_run {condition}
        ORDER BY CASE WHEN c.state='open' THEN 0 ELSE 1 END,coalesce(c.reviewed_at,c.opened_at) DESC LIMIT 32""",
        [case_id] if case_id else [],
    )
    result = []
    for r in rows:
        for field in ("opened_at", "reviewed_at"):
            if r[field]:
                r[field] = r[field].replace(tzinfo=UTC)
        result.append(
            QualityCase(
                initial=_check(QualityReport.model_validate_json(r.pop("first_payload")), r["check_key"]),
                latest=_check(QualityReport.model_validate_json(r.pop("last_payload")), r["check_key"]),
                **r,
            )
        )
    return result


def history(db: DuckDBClient) -> QualityHistory:
    rows = db.fetchall_dicts("SELECT payload FROM admin_quality_runs ORDER BY captured_at DESC LIMIT 30")
    runs = []
    for r in rows:
        report = QualityReport.model_validate_json(r["payload"])
        runs.append(
            QualityRun(
                run_id=report.run_id,
                captured_at=report.captured_at,
                counts=dict(Counter(c.state for c in report.checks)),
            )
        )
    return QualityHistory(runs=runs, cases=_cases(db))


def track(db: DuckDBClient, actor: AuthUser, ip: str, request: OpenCase) -> QualityCase:
    with db.oltp_transaction() as tx:
        first = report_by_id(tx, request.run_id)
        check = _check(first, request.check_key)
        if check.state in ("idle", "pass"):
            raise HTTPException(422, "仅可跟踪异常或缺少依据的项目")
        case_id = str(uuid4())
        created = tx.execute_returning_one(
            """INSERT INTO admin_quality_cases
            (case_id,check_key,first_run,last_run,opened_by,opened_at,state,active_key)
            VALUES (?,?,?,?,?,?,'open',?) ON CONFLICT (active_key) DO NOTHING RETURNING case_id""",
            [
                case_id,
                request.check_key,
                first.run_id,
                first.run_id,
                actor.user_id,
                _utc(datetime.now(UTC)),
                check.key,
            ],
        )
        if not created:
            raise HTTPException(409, "该项已在跟踪中，请刷新查看")
        _audit(tx, actor, ip, "track", case_id, check_key=check.key, run_id=first.run_id)
        return _cases(tx, case_id)[0]


def recheck(
    db: DuckDBClient, actor: AuthUser, ip: str, case_id: str, revision: int, report: QualityReport
) -> QualityCase:
    with db.oltp_transaction() as tx:
        existing = _cases(tx, case_id)
        if not existing:
            raise HTTPException(404, "找不到这项跟踪")
        case = existing[0]
        if case.state != "open" or case.revision != revision:
            raise HTTPException(409, CONFLICT)
        check = _check(report, case.check_key)
        updated = _save(tx, actor, report)
        # No manual dismissal: stale, missing and out-of-session evidence cannot imply recovery.
        current_day = not case.initial.day or (check.day and check.day >= case.initial.day)
        resolved = bool(current_day and check.state == "pass")
        state = "resolved" if resolved else "open"
        saved = tx.execute_returning_one(
            """UPDATE admin_quality_cases
            SET state=?,last_run=?,reviewed_by=?,reviewed_at=?,revision=revision+1,active_key=?
            WHERE case_id=? AND revision=? AND state='open' RETURNING revision""",
            [
                state,
                updated.run_id,
                actor.user_id,
                _utc(updated.captured_at),
                None if resolved else check.key,
                case.case_id,
                case.revision,
            ],
        )
        if not saved:
            raise HTTPException(409, CONFLICT)
        _audit(
            tx,
            actor,
            ip,
            "recheck",
            case_id,
            check_key=check.key,
            run_id=updated.run_id,
            state=state,
            revision=saved["revision"],
        )
        return _cases(tx, case.case_id)[0]
