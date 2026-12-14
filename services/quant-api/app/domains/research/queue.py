"""Worker-only claim and settlement. No long transaction spans a data read or model call."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException

from app.domains.account.research_events import boundary, local_day
from app.domains.monitor.history import record_alert
from app.domains.monitor.preferences import Row, utcnow
from app.domains.research import billing, evidence, interpret, jobs, roles, workspace
from app.domains.research.spec import Task, moment
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

LEASE = timedelta(minutes=4)


def eligible(db: DuckDBClient, now: datetime, *, urgent: bool = False, limit: int = 10) -> list[Row]:
    # Re-evaluate urgency when work becomes due, not just when the member authorized it.
    # A backlog from one member should not occupy both lanes while peers of equal priority wait.
    return db.fetchall_dicts(
        """WITH due AS (
               SELECT j.user_id, j.job_id, j.scheduled_at, j.expires_at,
                      CASE WHEN j.priority=0 THEN 0 WHEN j.expires_at<=? THEN 1
                           ELSE j.priority END AS urgency
                 FROM user_research_jobs j JOIN users u ON u.user_id=j.user_id AND u.status='active'
                WHERE j.status='queued' AND j.scheduled_at<=? AND j.expires_at>?
                  AND j.user_id<>'user-demo-trader'
           ), served AS (
               SELECT user_id, max(recorded_at) AS last_start FROM user_research_actions
                WHERE user_id IN (SELECT user_id FROM due) AND action='start' AND recorded_at>=?
                GROUP BY user_id
           ), turns AS (
               SELECT d.*, row_number() OVER (
                   PARTITION BY d.user_id, d.urgency ORDER BY d.expires_at, d.scheduled_at, d.job_id
               ) AS position_in_queue
                 FROM due d WHERE d.urgency<=?
           )
           SELECT j.* FROM turns t
             JOIN user_research_jobs j ON j.user_id=t.user_id AND j.job_id=t.job_id
             LEFT JOIN served s ON s.user_id=t.user_id
            ORDER BY t.urgency, t.position_in_queue, s.last_start NULLS FIRST,
                     t.expires_at, t.scheduled_at, t.job_id LIMIT ?""",
        [now + timedelta(hours=2), now, now, now - timedelta(minutes=15), 2 if urgent else 4, limit],
    )


def _note(tx: DuckDBClient, row: Row, spec: Task, now: datetime, reason: str = "") -> None:
    if spec.notify != "inbox":
        return
    label = "研究任务需处理" if reason else f"研究报告 · 第 {row['finished']} 版"
    payload = {
        "source": "research_job",
        "rule_type": "research_output",
        "subject": row["job_id"] + "." + str(row["revision"]),
        "priority": 4,
        "symbol": spec.scope.symbols[0],
        "name": label,
        "job_id": row["job_id"],
        "report_revision": None if reason else row["finished"],
        "message": spec.scope.question[:90].strip()
        + ("　请查看未完成原因。" if reason else "　查看依据及缺口。"),
    }
    record_alert(tx, row["user_id"], "CN_A", payload, at=now.replace(tzinfo=UTC))


def stop(db: DuckDBClient, row: Row, status: str, issue: str, now: datetime) -> bool:
    try:
        with db.oltp_transaction() as tx:
            updated = workspace.change(tx, row, status, now, status=status, issue=issue)
            billing.refund(tx, row, issue, now)
            if status in ("failed", "blocked") and issue != "inactive":
                _note(tx, updated, workspace.proposal(row), now, issue)
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        return False
    if row.get("attempt_id"):
        billing.reconcile(db, row["attempt_id"])
    return True


def sweep(db: DuckDBClient, now: datetime | None = None) -> int:
    now = now or utcnow()
    billing.reconcile(db)
    rows = db.fetchall_dicts(
        """SELECT j.*,u.status AS member_state FROM user_research_jobs j LEFT JOIN users u ON u.user_id=j.user_id
            WHERE j.status IN ('queued','running','paused','blocked','failed')
              AND (j.expires_at<=? OR (j.status='running' AND j.lease_until<=?)
                  OR (j.status IN ('queued','running') AND (u.status IS NULL OR u.status<>'active')))
            ORDER BY j.expires_at LIMIT 200""",
        [now, now],
    )
    for r in rows:
        if r["expires_at"] <= now:
            stop(db, r, "expired", "deadline", now)
        elif r["member_state"] != "active":
            stop(db, r, "blocked", "inactive", now)
        else:
            stop(db, r, "failed", "lease", now)
    return len(rows)


def _close_ready(db: DuckDBClient, row: Row, spec: Task, now: datetime) -> bool:
    if spec.frequency != "close":
        return True
    # A previously queued job can become due on a holiday after downtime. Check again at claim time.
    current = jobs.schedule(spec, now)
    later = current
    if current == now:
        if evidence.has_close(db, spec.scope.symbols, local_day(now)):
            return True
        later = now + timedelta(minutes=15)
        if later > boundary(local_day(now), 18):
            later = _following(spec, now)
    if later is None:
        stop(db, row, "blocked", "calendar", now)
        return False
    with db.oltp_transaction() as tx:
        workspace.change(tx, row, "defer", now, scheduled_at=later, issue="waiting_close")
    return False


def claim(db: DuckDBClient, row: Row, now: datetime) -> Row | None:
    spec = workspace.proposal(row)
    if row["status"] != "queued" or not row["scheduled_at"] <= now < row["expires_at"]:
        return None
    try:
        if not _close_ready(db, row, spec, now):
            return None
        if row["spent"] + row["authorized_cost"] > spec.budget:
            stop(db, row, "blocked", "budget", now)
            return None
        token = uuid4().hex
        with db.oltp_transaction() as tx:
            updated = workspace.change(
                tx, row, "start", now, attempt_id=token, status="running", lease_until=now + LEASE
            )
            billing.start(tx, updated, token, spec.scope.provider, now)
        return updated
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        return None


def _following(spec: Task, now: datetime) -> datetime | None:
    if spec.frequency == "close":
        return jobs.schedule(spec, boundary(local_day(now) + timedelta(days=1), 0))
    return now + {"hourly": timedelta(hours=1), "weekly": timedelta(days=7)}.get(
        spec.frequency, timedelta(days=1)
    )


def _ending(row: Row, spec: Task, payload: Row, later: datetime | None) -> str | None:
    data = payload["evidence"]
    if spec.stop == "new_event" and any(moment(e["first_seen"]) >= row["created_at"] for e in data["events"]):
        return "new_event"
    if spec.stop == "matched" and data["hits"]:
        return "matched"
    if spec.stop == "data_gap" and payload["analysis"]["gaps"]:
        return "data_gap"
    if row["finished"] + 1 >= spec.limit:
        return "limit"
    if later is None:
        return "calendar"
    if later >= row["expires_at"]:
        return "deadline"
    if row["spent"] + 2 * row["authorized_cost"] > spec.budget:
        return "budget"
    return None


def deliver(db: DuckDBClient, row: Row, payload: Row, usage: Row, captured: datetime, now: datetime) -> bool:
    spec = workspace.proposal(row)
    if now >= row["expires_at"] or now >= row["lease_until"]:
        expired = now >= row["expires_at"]
        stop(db, row, "expired" if expired else "failed", "deadline" if expired else "lease", now)
        return False
    later = _following(spec, now)
    end = _ending(row, spec, payload, later)
    owner = row["user_id"]
    cost = row["authorized_cost"]
    try:
        with db.oltp_transaction() as tx:
            if tx.fetch_scalar("SELECT status FROM users WHERE user_id=?", [owner]) != "active":
                raise HTTPException(403, "账户已暂停")
            if spec.scope.basis != "frozen":
                live = evidence.personal(tx, owner, spec.scope)
                if any(live[k] != payload["evidence"][k] for k in live):
                    raise HTTPException(422, "研究授权变化")
            updated = workspace.change(
                tx,
                row,
                "deliver",
                now,
                status="blocked" if end == "calendar" else "completed" if end else "queued",
                finished=row["finished"] + 1,
                spent=row["spent"] + cost,
                issue=end,
                scheduled_at=later or now,
            )
            total = billing.settle(tx, row, spec.scope, usage, now)
            tx.execute(
                """INSERT INTO user_research_reports
                   (user_id,job_id,revision,attempt_id,digest,cost,provider,captured_at,recorded_at,payload)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                [
                    owner,
                    row["job_id"],
                    updated["finished"],
                    row["attempt_id"],
                    payload["digest"],
                    cost,
                    spec.scope.provider,
                    captured,
                    now,
                    json.dumps(payload, ensure_ascii=False, allow_nan=False),
                ],
            )
            _note(tx, updated, spec, now)
    except HTTPException as exc:
        if exc.status_code == 409:
            stop(db, row, "blocked", "source_changed", now)
            return False
        raise
    if spec.scope.provider == "platform":
        get_redis_runtime().record_ai_budget_spend(
            str(now.date()), cost_cny=total, total_tokens=usage["sent"] + usage["received"]
        )
    return True


def _active(db: DuckDBClient, row: Row) -> bool:
    return bool(
        db.fetch_scalar(
            """SELECT count(*) FROM user_research_jobs j JOIN users u ON j.user_id=u.user_id
            WHERE j.user_id=? AND j.job_id=? AND j.revision=? AND j.attempt_id=?
              AND j.status='running' AND u.status='active'""",
            [row["user_id"], row["job_id"], row["revision"], row["attempt_id"]],
        )
    )


def execute(db: DuckDBClient, row: Row) -> bool:
    owner = row["user_id"]
    scope = workspace.proposal(row).scope
    stage = "unavailable"
    try:
        if not _active(db, row):
            return False
        pricing = billing.tariff(db, owner, scope)
        issue = pricing["issue"]
        if pricing["cost"] != row["authorized_cost"] or jobs.digest(scope, pricing["route"]) != row["digest"]:
            issue = issue or "price_changed"
        if issue:
            stop(db, row, "blocked", issue, utcnow())
            return False
        stage = "source_changed"
        captured = utcnow()
        snapshot = evidence.gather(db, owner, scope, captured)
        result = roles.analysis(scope, snapshot)
        stage = "unavailable"
        if not _active(db, row):
            return False
        state = billing.hold(db, row, pricing)
        if state != "held":
            if state != "lost":
                stop(db, row, "blocked", state, utcnow())
            return False
        response, usage = None, {}
        if scope.provider != "rules":
            backend = billing.route(db, owner, scope)
            if not backend or backend.signature() != pricing["route"]:
                stop(db, row, "blocked", "price_changed", utcnow())
                return False
            if not _active(db, row):
                return False
            # Revalidate revocable sources at the last boundary before the external request.
            evidence.personal(db, owner, scope)
            stage = "inference"
            response, usage = asyncio.run(interpret.interpret(backend, scope, result, snapshot))
        stage = "delivery"
        payload = {
            "scope": scope.model_dump(),
            "depth": scope.level,
            "analysis": result,
            "evidence": snapshot,
            "model": response,
            "digest": jobs.source_digest(scope, snapshot, pricing["route"]),
        }
        return deliver(db, row, payload, usage, captured, utcnow())
    except HTTPException as exc:
        stop(db, row, "blocked", "inactive" if exc.status_code == 403 else "source_changed", utcnow())
    except Exception:
        stop(db, row, "failed", stage, utcnow())
    return False


def run_once(db: DuckDBClient, *, urgent: bool = False) -> bool:
    now = utcnow()
    for candidate in eligible(db, now, urgent=urgent):
        row = claim(db, candidate, now)
        if row:
            return execute(db, row)
    return False
