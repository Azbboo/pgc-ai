"""Personal notebooks. Only separately authored title/summary fields leave the owner's view."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field

from app.domains.account import research_shares, theses
from app.domains.account.research_shares import ShareDraft as ShareDraft
from app.domains.account.research_shares import ShareRequest as ShareRequest
from app.domains.account.theses import NoteDraft as NoteDraft
from app.domains.account.theses import Payload
from app.domains.audit.logger import write_audit_log
from app.storage.duckdb_client import DuckDBClient


class TrackRequest(Payload):
    active: bool = Field(strict=True)


def _utc(value: datetime) -> str:
    return value.replace(tzinfo=UTC).isoformat()


def _private(row: dict[str, Any]) -> dict[str, Any]:
    version = json.loads(row["payload"]) if row["payload"] else {}
    return {
        "revision": row["revision"] or 1,
        "state": row["state"] or "new",
        "updated_at": _utc(row["recorded_at"] or row["created_at"]),
        "opposing": version.get("draft", {}).get("opposing", ""),
        "references": version.get("draft", {}).get("references", []),
        "sources": version.get("sources", []),
        "id": row["note_id"],
        "symbol": row["symbol"],
        "title": row["title"],
        "thesis": row["thesis"],
        "counter": row["counter_evidence"],
        "evidence": row["evidence"],
        "deadline": row["deadline"],
        "horizon": row["horizon"] or "general",
        "history_count": row["check_count"] or int(bool(row["track_date"] and row["track_evidence"])),
        "last_attempt": {
            "checked_at": _utc(row["checked_at"]),
            "as_of": row["check_day"],
            "issue": row["check_issue"],
        }
        if row["checked_at"]
        else None,
        "created_at": _utc(row["created_at"]),
        "shared": {"title": row["share_title"], "summary": row["share_summary"]} if row["share_id"] else None,
        "share_id": row["share_id"],
        "share_members": row["direct_handles"] or [],
        "tracking": {
            "active": row["tracking"],
            "status": row["track_status"],
            "as_of": row["track_date"],
            "evidence": row["track_evidence"] or "",
        }
        if row["tracking"] is not None
        else None,
    }


def notebook(db: DuckDBClient, owner: str, *, include_shared: bool = True) -> dict[str, Any]:
    notes = db.fetchall_dicts(
        """SELECT n.note_id,symbol,title,thesis,counter_evidence,evidence,deadline,created_at,horizon,
                  COALESCE(share_id,direct_share_id) AS share_id,
                  COALESCE(share_title,direct_title) AS share_title,
                  COALESCE(share_summary,direct_summary) AS share_summary,direct_handles,
                  tracking,track_status,track_date,track_evidence,
                  check_day,checked_at,check_issue,check_count,
                  v.state,v.payload,v.revision,v.recorded_at
           FROM user_research_notes n LEFT JOIN (
                  SELECT *,ROW_NUMBER() OVER(PARTITION BY note_id ORDER BY revision DESC) AS pos
                  FROM user_thesis_versions WHERE user_id=?
           ) v ON n.user_id=v.user_id AND n.note_id=v.note_id AND v.pos=1
           WHERE n.user_id = ? ORDER BY COALESCE(v.recorded_at,n.created_at) DESC,n.note_id""",
        [owner, owner],
    )
    # Current labels are useful for navigation only. Never change a historical citation or a share.
    names = {}
    if notes:
        symbols = sorted({n["symbol"] for n in notes})
        names = dict(db.fetchall_tuples(
            "SELECT symbol,name FROM stock_directory WHERE symbol IN (SELECT unnest(?::VARCHAR[]))",
            [symbols],
        ))
    # Separate projection. A shared entry never carries a private note key, symbol or author.
    circle = research_shares.visible(db, owner) if include_shared else []
    return {
        "notes": [{**_private(row), "current_name": names.get(row["symbol"])} for row in notes],
        "shared": [
            {
                "id": row["share_id"],
                "title": row["share_title"],
                "summary": row["share_summary"],
                "shared_at": _utc(row["shared_at"]),
                "mine": bool(row["mine"]),
            }
            for row in circle
        ],
    }


def _after(
    db: DuckDBClient, owner: str, note_id: str, action: str, *, include_shared: bool = True
) -> dict[str, Any]:
    write_audit_log(
        db,
        category="user_action",
        action="research_note_" + action,
        actor_user_id=owner,
        resource_type="research_note",
        resource_id=note_id,
    )
    return notebook(db, owner, include_shared=include_shared)


def create_note(
    db: DuckDBClient, owner: str, draft: NoteDraft, *, include_shared: bool = True
) -> dict[str, Any]:
    note_id = str(uuid4())
    now = datetime.now(UTC).replace(tzinfo=None)
    sources = theses.references(db, owner, draft)
    with db.oltp_transaction() as tx:
        theses.append(tx, owner, note_id, draft, now, sources=sources)
        tx.execute(
            """
        INSERT INTO user_research_notes
            (note_id,user_id,symbol,title,thesis,counter_evidence,evidence,deadline,created_at,horizon)
        VALUES (?,?,?,?,?,?,?,?,?,?)
        """,
            [
                note_id,
                owner,
                draft.symbol,
                draft.title,
                draft.thesis,
                draft.counter,
                draft.evidence,
                draft.deadline,
                now,
                draft.horizon,
            ],
        )
    return _after(db, owner, note_id, "create", include_shared=include_shared)


def set_share(
    db: DuckDBClient, owner: str, note_id: str, request: ShareRequest, *, include_shared: bool = True
) -> dict[str, Any]:
    research_shares.change(db, owner, note_id, request)
    return _after(db, owner, note_id, "share" if request.draft else "revoke", include_shared=include_shared)


def set_tracking(
    db: DuckDBClient, owner: str, note_id: str, request: TrackRequest, *, include_shared: bool = True
) -> dict[str, Any]:
    row = db.execute_returning_one(
        """
        UPDATE user_research_notes
        SET news_checked_at=CASE WHEN tracking THEN news_checked_at ELSE NULL END,
            tracking_since = CASE WHEN NOT ? THEN NULL WHEN tracking THEN COALESCE(tracking_since,?)
                    ELSE ? END, tracking = ?, track_generation = COALESCE(track_generation, 0) + 1,
        track_status = CASE
          WHEN NOT ? THEN 'stopped'
          WHEN tracking THEN track_status
          ELSE 'waiting' END
        WHERE note_id = ? AND user_id = ? RETURNING note_id
        """,
        [request.active, theses.utcnow(), theses.utcnow(), request.active, request.active, note_id, owner],
    )
    if not row:
        raise HTTPException(404, "未找到该研究档案")
    return _after(db, owner, note_id, "start" if request.active else "stop", include_shared=include_shared)


def update_note(
    db: DuckDBClient, owner: str, note_id: str, change: theses.Revision, *, include_shared: bool = True
) -> dict[str, Any]:
    theses.revise(db, owner, note_id, change)
    return _after(db, owner, note_id, "revise", include_shared=include_shared)
