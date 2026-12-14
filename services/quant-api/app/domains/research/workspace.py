"""Concurrent transitions use one compare-and-swap and a matching history record."""

from __future__ import annotations

import json
from datetime import datetime

from fastapi import HTTPException

from app.domains.monitor.preferences import Row, stamp
from app.domains.research.spec import Task
from app.storage.duckdb_client import DuckDBClient

FINAL = {"cancelled", "completed", "expired"}


def conflict() -> HTTPException:
    return HTTPException(409, "任务已变化，请重新核对执行记录")


def get(db: DuckDBClient, owner: str, key: str) -> Row:
    row = db.fetchone_dict("SELECT * FROM user_research_jobs WHERE user_id=? AND job_id=?", [owner, key])
    if not row:
        raise HTTPException(404, "未找到本人研究任务")
    return row


def present(r: Row) -> Row:
    return {
        "key": r["job_id"],
        "revision": r["revision"],
        "status": r["status"],
        "issue": r["issue"],
        "proposal": json.loads(r["spec"]),
        "finished": r["finished"],
        "spent": r["spent"],
        "cost": r["authorized_cost"],
        "scheduled_at": stamp(r["scheduled_at"]),
        "expires_at": stamp(r["expires_at"]),
        "updated_at": stamp(r["updated_at"]),
        "created_at": stamp(r["created_at"]),
    }


def change(tx: DuckDBClient, row: Row, action: str, now: datetime, **patch) -> Row:
    saved = {
        **row,
        "attempt_id": None,
        "lease_until": None,
        "issue": None,
        **patch,
        "updated_at": now,
        "revision": row["revision"] + 1,
    }
    fields = (
        "status",
        "priority",
        "scheduled_at",
        "expires_at",
        "lease_until",
        "attempt_id",
        "issue",
        "finished",
        "spent",
        "spec",
        "digest",
        "authorized_cost",
        "updated_at",
        "revision",
    )
    args = [saved[k] for k in fields] + [row["user_id"], row["job_id"]]
    if row["revision"]:
        result = tx.execute_returning_one(
            "UPDATE user_research_jobs SET "
            + ",".join(k + "=?" for k in fields)
            + " WHERE user_id=? AND job_id=? AND revision=? RETURNING revision",
            [*args, row["revision"]],
        )
    else:
        result = tx.execute_returning_one(
            "INSERT INTO user_research_jobs ("
            + ",".join(fields)
            + ",user_id,job_id,created_at) VALUES ("
            + ",".join("?" for _ in range(len(args) + 1))
            + ") ON CONFLICT DO NOTHING RETURNING revision",
            [*args, now],
        )
    if not result:
        raise conflict()
    history = {
        "scheduled_at": stamp(saved["scheduled_at"]),
        "finished": saved["finished"],
        "spent": saved["spent"],
        "cost": saved["authorized_cost"],
    }
    if action in ("create", "edit", "resume", "retry"):
        history["proposal"] = json.loads(saved["spec"])
    tx.execute(
        """INSERT INTO user_research_actions(user_id,job_id,revision,action,status,issue,payload,recorded_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        [
            row["user_id"],
            row["job_id"],
            saved["revision"],
            action,
            saved["status"],
            saved["issue"],
            json.dumps(history, ensure_ascii=False),
            now,
        ],
    )
    return saved


def listing(db: DuckDBClient, owner: str, offset: int = 0) -> list[Row]:
    result = db.fetchall_dicts(
        "SELECT * FROM user_research_jobs WHERE user_id=? ORDER BY updated_at DESC,job_id LIMIT 40 OFFSET ?",
        [owner, offset],
    )
    return [present(r) for r in result]


def recent(db: DuckDBClient, owner: str) -> list[Row]:
    rows = db.fetchall_dicts(
        """SELECT job_id,status,spec,finished,updated_at FROM user_research_jobs
           WHERE user_id=? AND status NOT IN ('cancelled','expired')
           ORDER BY updated_at DESC,job_id LIMIT 80""",
        [owner],
    )
    result = []
    for row in rows:
        scope = json.loads(row["spec"])["scope"]
        result.append(
            {
                "key": row["job_id"],
                "symbols": scope["symbols"],
                "question": scope["question"][:90],
                "status": row["status"],
                "finished": row["finished"],
                "at": stamp(row["updated_at"]),
            }
        )
    return result


def details(db: DuckDBClient, owner: str, key: str, before: int | None = None) -> Row:
    job = get(db, owner, key)
    actions = db.fetchall_dicts(
        """SELECT revision,action,status,issue,recorded_at,payload FROM user_research_actions
             WHERE user_id=? AND job_id=? AND revision<? ORDER BY revision DESC LIMIT 60""",
        [owner, key, before or 2147483647],
    )
    bills = db.fetchall_dicts(
        """SELECT provider,status,issue,reserved,settled,created_at,updated_at FROM user_research_billing
            WHERE user_id=? AND job_id=? ORDER BY created_at DESC LIMIT 365""",
        [owner, key],
    )
    return {
        **present(job),
        "actions": [
            {
                "revision": a["revision"],
                "action": a["action"],
                "status": a["status"],
                "issue": a["issue"],
                "at": stamp(a["recorded_at"]),
                **json.loads(a["payload"]),
            }
            for a in actions
        ],
        "bills": [
            {**r, "created_at": stamp(r["created_at"]), "updated_at": stamp(r["updated_at"])} for r in bills
        ],
    }


def report(db: DuckDBClient, owner: str, key: str, revision: int | None = None) -> Row:
    result = db.fetchone_dict(
        """SELECT revision,payload,cost,provider,captured_at,recorded_at FROM user_research_reports
           WHERE user_id=? AND job_id=? """
        + ("AND revision=? " if revision else "")
        + "ORDER BY revision DESC LIMIT 1",
        [owner, key, revision] if revision else [owner, key],
    )
    if not result:
        raise HTTPException(404, "没有可用的报告版本")
    return {
        "key": key,
        "revision": result["revision"],
        "cost": result["cost"],
        "provider": result["provider"],
        "captured_at": stamp(result["captured_at"]),
        "recorded_at": stamp(result["recorded_at"]),
        **json.loads(result["payload"]),
    }


def proposal(row: Row) -> Task:
    return Task.model_validate_json(row["spec"])
