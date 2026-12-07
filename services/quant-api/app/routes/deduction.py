"""Post-Market Review Summary, Auction Judge, User-Isolated Risk Book, 5-Slot Tracker & Mirror Ledger routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, get_optional_user, require_admin
from app.domains.review.auction_service import (
    compute_live_auction_factors,
    evaluate_auction_scenario,
)
from app.domains.review.daily_summary_service import build_daily_review_summary
from app.domains.review.diffusion_ai_service import run_diffusion_ai_deepdive
from app.domains.review.panoramic.ai_track_factory import generate_dynamic_track_draft
from app.domains.review.panoramic.anatomy_service import build_hardware_anatomy_payload
from app.domains.review.panoramic.custom_tracks_store import (
    delete_public_track,
    delete_user_track,
    publish_public_track,
    save_user_track,
)
from app.domains.review.risk_book_service import (
    load_risk_book,
    save_risk_book,
    settle_slot_to_trade_log,
)
from app.schemas import (
    AuctionJudgeRequest,
    AuctionJudgeResponse,
    ConvertSlotToLogRequest,
    RiskBookPayload,
)
from app.services.creative_analytics_service import get_seat_dossier
from app.services.hotmoney_review_service import get_hotmoney_panoramic_review
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(tags=["deduction"])


@router.post("/deduction/auction-judge", response_model=AuctionJudgeResponse)
def auction_judge(body: AuctionJudgeRequest) -> AuctionJudgeResponse:
    """09:25 Call Auction 3-factor deterministic scenario matching (A/B/C)."""
    return evaluate_auction_scenario(body)


@router.get("/deduction/auction-live-factors")
def auction_live_factors(
    dragon_symbol: str | None = Query(default=None, max_length=24),
    core_symbol: str | None = Query(default=None, max_length=24),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Auto-read 09:25 real call-auction strength for Space Dragon & Capacity Core and pre-select scenario."""
    return compute_live_auction_factors(db, dragon_symbol=dragon_symbol, core_symbol=core_symbol)


class DiffusionDeepDiveRequest(BaseModel):
    theme_name: str = Field(..., min_length=1, max_length=64)
    trade_date: str | None = Field(default=None, max_length=12)
    lens: str = Field(default="relative_lag", max_length=24)


@router.post("/review/diffusion-ai-deepdive")
async def review_diffusion_ai_deepdive(
    body: DiffusionDeepDiveRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Optional AI deep-dive explaining mainline -> sub-segment diffusion & low-position ambush rules."""
    return await run_diffusion_ai_deepdive(
        db,
        user.user_id,
        theme_name=body.theme_name,
        trade_date=body.trade_date,
        lens=body.lens,
    )


@router.get("/user/risk-book")
def get_user_risk_book(
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return load_risk_book(db, user.user_id)


@router.put("/user/risk-book")
def update_user_risk_book(
    body: RiskBookPayload,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return save_risk_book(db, user.user_id, body)


@router.post("/user/slots/{slot_idx}/convert-log")
def convert_slot_to_trade_log(
    slot_idx: int,
    body: ConvertSlotToLogRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """One-click settle a tracked conditional slot into the behavioral discipline trade ledger."""
    return settle_slot_to_trade_log(db, user.user_id, slot_idx, body)


@router.get("/review/daily-summary")
def get_daily_review_summary(
    trade_date: str | None = Query(default=None),
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Post-Market Daily Review Bundle: Selected-date top themes + user watchlist & research-pool performance."""
    return build_daily_review_summary(
        db,
        trade_date=trade_date,
        user_id=user.user_id if user else "",
    )


@router.get("/review/hotmoney-panoramic")
def get_review_hotmoney_panoramic(
    trade_date: str | None = Query(default=None),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Veteran Hot-Money Panoramic Post-Market Review (Emotion Cycle / Mainlines / Height / Dragon-Tiger / Noodles / Script)."""
    return get_hotmoney_panoramic_review(db, trade_date=trade_date)


@router.get("/review/seat-dossier")
def get_review_seat_dossier(
    trader: str = Query(..., min_length=1, max_length=64),
    trade_date: str | None = Query(default=None),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Hot-Money Seat Dossier with multi-day real appearances & next-day open/close premium stats."""
    return get_seat_dossier(db, trader_name=trader, trade_date=trade_date)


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
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """AI + Live-Verified A-Share Concept Track Factory (with deterministic offline quant fallback)."""
    return await generate_dynamic_track_draft(
        db,
        user.user_id,
        concept_name=body.concept_name,
        catalyst_note=body.catalyst_note,
        preferred_kind=body.preferred_kind,
        trade_date=body.trade_date,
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
