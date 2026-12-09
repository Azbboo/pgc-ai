"""Panoramic Hardware Anatomy & Custom Concept Track Factory routes (split from deduction.py)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, get_optional_user, require_admin
from app.config import Settings, get_settings
from app.domains.copilot.service import enforce_copilot_quota
from app.domains.review.panoramic.ai_track_factory import generate_dynamic_track_draft
from app.domains.review.panoramic.anatomy_service import build_hardware_anatomy_payload
from app.domains.review.panoramic.custom_tracks_store import (
    delete_public_track,
    delete_user_track,
    publish_public_track,
    save_user_track,
)
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(tags=["deduction"])


class PanoramicTrackGenerateRequest(BaseModel):
    concept_name: str = Field(..., min_length=1, max_length=36)
    catalyst_note: str = Field(default="", max_length=300)
    preferred_kind: str = Field(default="auto", max_length=16)
    trade_date: str | None = Field(default=None, max_length=12)


class PanoramicTrackSaveRequest(BaseModel):
    track: dict[str, Any] = Field(...)


@router.get("/review/hardware-anatomy")
def get_review_hardware_anatomy(
    track: str | None = Query(default=None, max_length=48),
    theme: str | None = Query(default=None, max_length=64),
    trade_date: str | None = Query(default=None, max_length=12),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Panoramic Structural, Geo-Event & Theme Teardown (21 curated + public + user-private + emerging radar)."""
    return build_hardware_anatomy_payload(
        db,
        track_key=track,
        theme_hint=theme,
        trade_date=trade_date,
        user_id=user.user_id if user else None,
    )


@router.post("/review/panoramic-tracks/generate")
async def generate_panoramic_track(
    body: PanoramicTrackGenerateRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """AI + Live-Verified A-Share Concept Track Factory (with deterministic offline quant fallback)."""
    enforce_copilot_quota(request, user, settings, db=db, agent_role="atlas_factory", symbol=body.concept_name)
    return await generate_dynamic_track_draft(
        db,
        user.user_id,
        concept_name=body.concept_name,
        catalyst_note=body.catalyst_note,
        preferred_kind=body.preferred_kind,
        trade_date=body.trade_date,
        settings=settings,
    )


@router.post("/review/panoramic-tracks")
def save_private_panoramic_track(
    body: PanoramicTrackSaveRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Persist a verified custom panoramic track into the logged-in user's isolated private library."""
    cleaned, discarded = save_user_track(db, user.user_id, body.track)
    return {
        "track_key": cleaned["track_key"],
        "source": "user",
        "track": cleaned,
        "discarded_names": discarded,
    }


@router.delete("/review/panoramic-tracks/{track_key}")
def remove_private_panoramic_track(
    track_key: str,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Delete a custom panoramic track from the logged-in user's private library."""
    removed = delete_user_track(db, user.user_id, track_key)
    if not removed:
        raise HTTPException(status_code=404, detail="未找到该个人自建图谱")
    return {"deleted": True, "track_key": track_key}


@router.post("/review/panoramic-tracks/publish")
def publish_platform_panoramic_track(
    body: PanoramicTrackSaveRequest,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Admin RBAC: Promote a verified custom track into the platform-wide shared panoramic catalog."""
    cleaned, discarded = publish_public_track(db, admin.user_id, body.track)
    return {
        "track_key": cleaned["track_key"],
        "source": "public",
        "track": cleaned,
        "discarded_names": discarded,
    }


@router.delete("/review/panoramic-tracks/public/{track_key}")
def remove_platform_panoramic_track(
    track_key: str,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Admin RBAC: Unpublish a dynamically promoted track from the platform-wide shared catalog."""
    removed = delete_public_track(db, admin.user_id, track_key)
    if not removed:
        raise HTTPException(status_code=404, detail="未找到该全站公共动态图谱")
    return {"deleted": True, "track_key": track_key}
