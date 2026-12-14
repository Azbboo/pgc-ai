"""Private research notes, revocable share copies and opt-in tracking."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.auth.owner import Owner
from app.auth.security import AuthUser, get_current_user, get_optional_user
from app.domains.account import (
    decision_log,
    research_events,
    research_history,
    research_receipts,
    research_shares,
    theses,
)
from app.domains.account import research_notes as service
from app.domains.account import response_schemas as responses
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/user/research-notes", tags=["research-notes"])


def _owner(response: Response, user: AuthUser = Depends(get_current_user)) -> str:
    response.headers["Cache-Control"] = "private, no-store"
    if user.user_id == "user-demo-trader":
        raise HTTPException(403, "请登录个人账户后查看研究档案")
    return user.user_id


@router.get("", response_model=responses.ResearchNotebook, response_model_exclude_unset=True)
def list_notes(
    owner: str = Depends(_owner), db: DuckDBClient = Depends(get_db), include_shared: bool = True
) -> dict[str, Any]:
    return service.notebook(db, owner, include_shared=include_shared)


@router.post("", response_model=responses.ResearchNotebook, response_model_exclude_unset=True)
def save_note(
    body: service.NoteDraft,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
    include_shared: bool = True,
) -> dict[str, Any]:
    return service.create_note(db, owner, body, include_shared=include_shared)


@router.get("/updates")
def research_updates(
    count_only: bool = False, owner: str = Depends(_owner), db: DuckDBClient = Depends(get_db)
) -> research_receipts.Updates:
    return research_receipts.pending(db, owner, count_only=count_only)


@router.post("/updates/read", response_model=responses.UpdateReceipt, response_model_exclude_unset=True)
def read_research_updates(
    body: research_receipts.Receipt, owner: str = Depends(_owner), db: DuckDBClient = Depends(get_db)
) -> dict[str, int]:
    return research_receipts.acknowledge(db, owner, body)


@router.post("/{note_id}/share", response_model=responses.ResearchNotebook, response_model_exclude_unset=True)
def share_note(
    note_id: str,
    body: service.ShareRequest,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
    include_shared: bool = True,
) -> dict[str, Any]:
    return service.set_share(db, owner, note_id, body, include_shared=include_shared)


@router.post("/{note_id}/track", response_model=responses.ResearchNotebook, response_model_exclude_unset=True)
def track_note(
    note_id: str,
    body: service.TrackRequest,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
    include_shared: bool = True,
) -> dict[str, Any]:
    return service.set_tracking(db, owner, note_id, body, include_shared=include_shared)


@router.get("/{note_id}/checks")
def list_checks(
    note_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=10, ge=1, le=60),
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> research_history.CheckHistory:
    return research_history.history(db, owner, note_id, offset, limit)


@router.get("/shares/feed")
def received_shares(
    owner: Owner,
    audience: research_shares.FeedFilter = "all",
    offset: int = Query(default=0, ge=0, le=1000000),
    limit: int = Query(default=20, ge=1, le=50),
    db: DuckDBClient = Depends(get_db),
) -> research_shares.SummaryFeed:
    return research_shares.feed(db, owner, audience, offset, limit)


@router.get("/shares/history")
def share_history(
    owner: str = Depends(_owner), db: DuckDBClient = Depends(get_db)
) -> research_shares.ShareHistory:
    return research_shares.history(db, owner)


@router.get("/preferences")
def defaults(owner: Owner, db: DuckDBClient = Depends(get_db)) -> theses.Preferences:
    return theses.preferences(db, owner)


@router.put("/preferences")
def update_defaults(
    owner: Owner, body: theses.Preferences, db: DuckDBClient = Depends(get_db)
) -> theses.Preferences:
    return theses.set_preferences(db, owner, body)


@router.get("/{note_id}/versions", response_model=list[responses.NoteVersion], response_model_exclude_unset=True)
def versions(
    owner: Owner,
    note_id: str,
    before: int | None = Query(default=None, ge=1, le=2147483647),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return theses.versions(db, owner, note_id, before)


@router.post("/{note_id}/versions", response_model=responses.ResearchNotebook, response_model_exclude_unset=True)
def revise(
    owner: Owner,
    note_id: str,
    body: theses.Revision,
    db: DuckDBClient = Depends(get_db),
    include_shared: bool = True,
) -> dict[str, Any]:
    return service.update_note(db, owner, note_id, body, include_shared=include_shared)


@router.get("/decisions")
def decisions(
    symbol: str = Query(pattern=r"^\d{6}\.(SH|SZ|BJ)$"),
    day: date | None = None,
    through: datetime | None = None,
    kind: decision_log.Kind | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(32, ge=1, le=64),
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> decision_log.DecisionLog:
    return decision_log.read_log(
        db, owner, symbol, day=day, through=through, kind=kind, offset=offset, limit=limit
    )


@router.get("/events", response_model=responses.EventTimeline, response_model_exclude_unset=True)
def events(
    response: Response,
    since: date,
    symbol: str = Query(pattern=r"^\d{6}\.(SH|SZ|BJ)$"),
    day: date | None = None,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"
    return research_events.timeline(db, user.user_id if user else None, symbol, since, day)
