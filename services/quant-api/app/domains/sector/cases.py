"""Append-only, owner-scoped sector cases. The client never supplies market facts."""
from __future__ import annotations

import json
from datetime import date
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.domains.audit.logger import write_audit_log
from app.domains.monitor.preferences import Row, stamp, utcnow
from app.domains.sector.audit import Level, audit
from app.storage.duckdb_client import DuckDBClient


class CaseEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    level: Level
    sector_code: str = Field(min_length=1, max_length=96)
    trade_date: date
    digest: str = Field(pattern="^[a-f0-9]{64}$")
    revision: int = Field(ge=0, le=100000)
    outcome: Literal["follow", "confirmed", "invalid", "miss", "false"]
    reason: Literal["coverage", "threshold", "rotation", "evidence", "other"]
    note: str = Field(max_length=600)


def cases(db: DuckDBClient, owner: str, level: Level | None = None, sector_code: str | None = None,
          trade_date: date | None = None, offset: int = 0) -> list[Row]:
    where = "user_id=?"
    params: list = [owner]
    for key, value in [("level", level), ("sector_code", sector_code), ("trade_date", trade_date)]:
        if value is not None:
            where += " AND " + key + "=?"
            params.append(value)
    rows = db.fetchall_dicts(
        f"""SELECT trade_date,level,sector_code,revision,outcome,reason,note,snapshot,recorded_at
            FROM user_sector_reviews WHERE {where}
            ORDER BY recorded_at DESC,revision DESC,trade_date,sector_code,level LIMIT 20 OFFSET ?""",
        [*params, offset],
    )
    return [
        {**r, "snapshot": json.loads(r["snapshot"]), "trade_date": str(r["trade_date"]),
         "recorded_at": stamp(r["recorded_at"])}
        for r in rows
    ]


def annotate(db: DuckDBClient, owner: str, request: CaseEntry) -> Row:
    past = cases(db, owner, request.level, request.sector_code, request.trade_date)
    current = past[0] if past else None
    if request.revision != (current["revision"] if current else 0):
        raise HTTPException(409, "这条记录已在别处更新，请核对后再保存")
    if request.outcome != "follow" and not request.note:
        raise HTTPException(422, "请写下核对依据")
    evidence = audit(db, request.level, request.sector_code, request.trade_date)
    if evidence["digest"] != request.digest:
        raise HTTPException(409, "板块依据有更新，请重新核对")
    stored = db.execute_returning_one(
        """INSERT INTO user_sector_reviews
           (user_id,trade_date,level,sector_code,revision,outcome,reason,note,snapshot,recorded_at)
           VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id,trade_date,level,sector_code,revision)
           DO NOTHING RETURNING revision""",
        [owner, request.trade_date, request.level, request.sector_code, request.revision + 1, request.outcome,
         request.reason, request.note, json.dumps(evidence, ensure_ascii=False, allow_nan=False), utcnow()],
    )
    if not stored:
        raise HTTPException(409, "其他窗口已更新复核，请重新核对")
    write_audit_log(db, category="user_action", action="sector_review", actor_user_id=owner,
                    resource_type="sector_review", resource_id=evidence["digest"][:32],
                    detail={"revision": stored["revision"]})
    return stored
