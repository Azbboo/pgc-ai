"""Independent, member-confirmed versions of a stock thesis. No publication side effects."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.domains.audit.logger import write_audit_log
from app.domains.monitor.preferences import Row, stamp, utcnow
from app.storage.duckdb_client import DuckDBClient

Horizon = Literal["general", "short", "trend"]
State = Literal["new", "supported", "stronger", "diverged", "weaker", "refuted", "unresolved"]
Style = Literal["general", "fast", "leader", "trend", "industry", "quant", "risk", "custom"]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NoteDraft(Payload):
    symbol: str = Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")
    title: str = Field(min_length=1, max_length=80)
    thesis: str = Field(min_length=1, max_length=2000)
    counter: str = Field(default="", max_length=2000)
    evidence: str = Field(default="", max_length=2000)
    opposing: str = Field(default="", max_length=2000)
    deadline: date | None = None
    horizon: Horizon = "general"
    references: list[Annotated[str, Field(min_length=39, max_length=39)]] = Field(
        default_factory=list, max_length=12
    )


class Revision(Payload):
    from_revision: int | None = Field(default=None, ge=1, lt=2**31 - 1, strict=True)
    revision: int = Field(ge=1, lt=2**31 - 1, strict=True)
    state: State
    reason: str = Field(min_length=1, max_length=500)
    draft: NoteDraft


class Preferences(Payload):
    revision: int = Field(default=0, ge=0, lt=2**31 - 1, strict=True)
    horizon: Horizon = "general"
    style: Style = "general"
    framework: str = Field(default="", max_length=600)
    depth: Literal["auto", "quick", "standard", "deep"] = "auto"
    memory: bool = Field(default=False, strict=True)
    discipline: bool = Field(default=False, strict=True)


def conflict() -> HTTPException:
    return HTTPException(409, "记录已变化，请重新核对最新版本")


def preferences(db: DuckDBClient, owner: str) -> Preferences:
    row = db.fetchone_dict(
        """SELECT payload FROM user_research_preferences WHERE user_id=?
            ORDER BY revision DESC LIMIT 1""",
        [owner],
    )
    return Preferences.model_validate_json(row["payload"]) if row else Preferences()


def set_preferences(db: DuckDBClient, owner: str, change: Preferences) -> Preferences:
    if change.style == "custom" and not change.framework:
        raise HTTPException(422, "请先填写自定义研究框架")
    if preferences(db, owner).revision != change.revision:
        raise conflict()
    updated = change.model_copy(update={"revision": change.revision + 1})
    if not db.execute_returning_one(
        """INSERT INTO user_research_preferences(user_id,revision,payload,recorded_at)
           VALUES (?,?,?,?) ON CONFLICT DO NOTHING RETURNING revision""",
        [owner, updated.revision, updated.model_dump_json(), utcnow()],
    ):
        raise conflict()
    write_audit_log(db, category="user_action", action="research_defaults", actor_user_id=owner)
    return updated


def _base(db: DuckDBClient, owner: str, note_id: str) -> Row:
    row = db.fetchone_dict(
        """SELECT symbol,horizon,title,thesis,evidence,counter_evidence,deadline,created_at
             FROM user_research_notes WHERE user_id=? AND note_id=?""",
        [owner, note_id],
    )
    if not row:
        raise HTTPException(404, "未找到该研究档案")
    return row


def original(row: Row) -> Row:
    return {
        "revision": 1,
        "reason": "首次记录",
        "state": "new",
        "recorded_at": stamp(row["created_at"]),
        "draft": NoteDraft(
            symbol=row["symbol"],
            horizon=row["horizon"] or "general",
            title=row["title"],
            thesis=row["thesis"],
            evidence=row["evidence"] or "",
            counter=row["counter_evidence"] or "",
            deadline=row["deadline"],
        ).model_dump(mode="json"),
        "sources": [],
    }


def versions(db: DuckDBClient, owner: str, note_id: str, before: int | None) -> list[Row]:
    base = _base(db, owner, note_id)
    rows = db.fetchall_dicts(
        """SELECT revision,state,reason,recorded_at,payload FROM user_thesis_versions
            WHERE user_id=? AND note_id=? AND revision<? ORDER BY revision DESC LIMIT 20""",
        [owner, note_id, before or 2**31 - 1],
    )
    if not rows:
        return [original(base)] if before is None or before > 1 else []
    return [
        {
            "revision": r["revision"],
            "state": r["state"],
            "reason": r["reason"],
            "recorded_at": stamp(r["recorded_at"]),
            **json.loads(r["payload"]),
        }
        for r in rows
    ]


def append(
    db: DuckDBClient,
    owner: str,
    note_id: str,
    draft: NoteDraft,
    at: datetime,
    revision: int = 1,
    state: str = "new",
    reason: str = "首次记录",
    sources: list[Row] | None = None,
) -> None:
    payload = json.dumps(
        {"draft": draft.model_dump(mode="json"), "sources": sources or []}, ensure_ascii=False
    )
    if not db.execute_returning_one(
        """INSERT INTO user_thesis_versions(user_id,note_id,revision,state,reason,recorded_at,payload)
           VALUES (?,?,?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING revision""",
        [owner, note_id, revision, state, reason, at, payload],
    ):
        raise conflict()


def revise(db: DuckDBClient, owner: str, note_id: str, change: Revision) -> None:
    d = change.draft
    old = _base(db, owner, note_id)
    if d.symbol != old["symbol"] or d.horizon != (old["horizon"] or "general"):
        raise HTTPException(422, "不能改变原档案的股票或研究周期")
    from app.domains.account.research_events import resolve

    if change.from_revision and change.from_revision > change.revision:
        raise conflict()
    prior = versions(db, owner, note_id, (change.from_revision or change.revision) + 1)[0]
    sources = resolve(db, owner, d.symbol, d.references, prior["sources"])
    with db.oltp_transaction() as tx:
        current = tx.fetch_scalar(
            "SELECT MAX(revision) FROM user_thesis_versions WHERE user_id=? AND note_id=?",
            [owner, note_id],
        )
        if change.revision != (current or 1):
            raise conflict()
        if current is None:
            # Import a pre-versioning note exactly once, preserving its creation time.
            append(tx, owner, note_id, NoteDraft(**original(old)["draft"]), old["created_at"])
        append(tx, owner, note_id, d, utcnow(), change.revision + 1, change.state, change.reason, sources)
        tx.execute(
            """UPDATE user_research_notes
                  SET title=?, thesis=?, counter_evidence=?, evidence=?, deadline=?,
                      track_generation=COALESCE(track_generation,0)+1,check_read_count=0,
                      track_status=CASE WHEN tracking THEN 'waiting' ELSE track_status END
                WHERE user_id=? AND note_id=?""",
            [d.title, d.thesis, d.counter, d.evidence, d.deadline, owner, note_id],
        )


def references(db: DuckDBClient, owner: str, draft: NoteDraft) -> list[Row]:
    if not draft.references:
        return []
    from app.domains.account.research_events import resolve

    return resolve(db, owner, draft.symbol, draft.references)
