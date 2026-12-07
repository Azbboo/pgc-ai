"""Announcements & In-App Notification HTTP Routes (User + Admin, zero raw SQL)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request

from app.auth.security import AuthUser, get_current_user, get_optional_user, require_admin
from app.config import Settings, get_settings
from app.domains.announcements.schemas import (
    ActiveAnnouncementsResponse,
    AdminAnnouncementItem,
    AdminAnnouncementsListResponse,
    AnnouncementCreateRequest,
    AnnouncementDeleteResponse,
    AnnouncementReadResponse,
    AnnouncementUpdateRequest,
)
from app.domains.announcements.service import (
    admin_create_announcement,
    admin_delete_announcement,
    admin_list_announcements,
    admin_update_announcement,
    list_active_announcements,
    mark_announcement_read,
)
from app.domains.audit.logger import extract_client_context
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(tags=["announcements"])


@router.get("/announcements/active", response_model=ActiveAnnouncementsResponse)
def get_active_announcements(
    kind: Literal["BANNER", "INBOX"] | None = Query(default=None),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return list_active_announcements(db, user=user, kind=kind)


@router.post("/announcements/{announcement_id}/read", response_model=AnnouncementReadResponse)
def post_mark_announcement_read(
    announcement_id: str,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return mark_announcement_read(db, user_id=user.user_id, announcement_id=announcement_id)


@router.get("/admin/announcements", response_model=AdminAnnouncementsListResponse)
def get_admin_announcements(
    status: str | None = Query(default=None, max_length=24),
    kind: str | None = Query(default=None, max_length=24),
    q: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return admin_list_announcements(
        db,
        status_filter=status,
        kind=kind,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.post("/admin/announcements", response_model=AdminAnnouncementItem)
def post_admin_announcement(
    body: AnnouncementCreateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return admin_create_announcement(
        db,
        actor=admin,
        title=body.title,
        content=body.content,
        kind=body.kind,
        severity=body.severity,
        target_plans=body.target_plans,
        ann_status=body.status,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        ip_address=ctx["ip_address"],
    )


@router.patch("/admin/announcements/{announcement_id}", response_model=AdminAnnouncementItem)
def patch_admin_announcement(
    announcement_id: str,
    body: AnnouncementUpdateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return admin_update_announcement(
        db,
        actor=admin,
        announcement_id=announcement_id,
        fields=body.model_dump(exclude_unset=True),
        ip_address=ctx["ip_address"],
    )


@router.delete("/admin/announcements/{announcement_id}", response_model=AnnouncementDeleteResponse)
def delete_admin_announcement_route(
    announcement_id: str,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return admin_delete_announcement(
        db,
        actor=admin,
        announcement_id=announcement_id,
        ip_address=ctx["ip_address"],
    )
