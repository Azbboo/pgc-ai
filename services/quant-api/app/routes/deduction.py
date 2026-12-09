"""Post-Market Review Summary, Auction Judge, User-Isolated Risk Book, 5-Slot Tracker & Mirror Ledger routes."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, get_optional_user, require_admin
from app.config import Settings, get_settings
from app.domains.audit.logger import extract_client_context, write_audit_log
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
from app.domains.review.seat_analytics_service import (
    backfill_lhb_seat_history,
    get_emerging_untagged_seats,
    get_seat_leaderboard,
)
from app.domains.review.seat_holdings_service import (
    get_single_stock_hotmoney_holdings,
    get_single_trader_hotmoney_holdings,
    get_stock_hotmoney_holdings_ranking,
    get_trader_hotmoney_holdings_ranking,
)
from app.domains.review.seat_registry import (
    delete_seat_alias,
    ensure_seed_seat_aliases,
    get_seat_alias,
    list_seat_aliases,
    upsert_seat_alias,
)
from app.infra.redis_client import get_redis_runtime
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
    days: int = Query(default=30, ge=5, le=90),
    verified_only: bool = Query(default=False),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Hot-Money Seat Dossier with multi-day real appearances & T+1/T+3 performance stats."""
    return get_seat_dossier(db, trader_name=trader, trade_date=trade_date, days=days, verified_only=verified_only)


class SeatAliasCreateRequest(BaseModel):
    seat_pattern: str = Field(..., min_length=3, max_length=128)
    trader_name: str = Field(..., min_length=1, max_length=64)
    tier: str = Field(default="A", max_length=8)
    style_tag: str = Field(default="", max_length=48)
    min_wan: float = Field(default=1000.0, ge=100.0, le=100000.0)
    typical_wan: float = Field(default=2500.0, ge=100.0, le=200000.0)
    shared_branch_risk: bool = False
    note: str = Field(default="", max_length=300)


class SeatAliasUpdateRequest(BaseModel):
    seat_pattern: str | None = Field(default=None, min_length=3, max_length=128)
    trader_name: str | None = Field(default=None, min_length=1, max_length=64)
    tier: str | None = Field(default=None, max_length=8)
    style_tag: str | None = Field(default=None, max_length=48)
    min_wan: float | None = Field(default=None, ge=100.0, le=100000.0)
    typical_wan: float | None = Field(default=None, ge=100.0, le=200000.0)
    shared_branch_risk: bool | None = None
    is_active: bool | None = None
    note: str | None = Field(default=None, max_length=300)


@router.get("/review/seats/leaderboard")
def get_review_seat_leaderboard(
    days: int = Query(default=30, ge=5, le=90),
    group_by: str = Query(default="trader", max_length=16),
    verified_only: bool = Query(default=True),
    sort_by: str = Query(default="win_rate", max_length=16),
    search: str = Query(default="", max_length=64),
    limit: int = Query(default=60, ge=1, le=120),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Ranked Hot-Money Seat Leaderboard across T+1 open/close, T+3 & noodle rate."""
    return get_seat_leaderboard(
        db,
        days=days,
        group_by="branch" if group_by == "branch" else "trader",
        verified_only=verified_only,
        sort_by=sort_by,
        search=search,
        limit=limit,
    )


@router.get("/review/seats/emerging")
def get_review_emerging_seats(
    days: int = Query(default=30, ge=5, le=90),
    limit: int = Query(default=30, ge=1, le=60),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Discover active high-amount untagged brokerage branches for one-click tagging."""
    return get_emerging_untagged_seats(db, days=days, limit=limit)


@router.get("/review/seats/aliases")
def list_review_seat_aliases(
    active_only: bool = Query(default=False),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    ensure_seed_seat_aliases(db)
    items = list_seat_aliases(db, active_only=active_only)
    return {"aliases": items, "total": len(items)}


@router.post("/review/seats/aliases")
def create_review_seat_alias(
    body: SeatAliasCreateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    try:
        saved = upsert_seat_alias(
            db,
            seat_pattern=body.seat_pattern,
            trader_name=body.trader_name,
            tier=body.tier,
            style_tag=body.style_tag,
            min_wan=body.min_wan,
            typical_wan=body.typical_wan,
            shared_branch_risk=body.shared_branch_risk,
            is_active=True,
            source="ADMIN",
            note=body.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    write_audit_log(
        db,
        category="admin_action",
        action="seat_alias_upsert",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="lhb_seat_aliases",
        resource_id=str(saved.get("alias_id") or ""),
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        after=saved,
    )
    return saved


@router.patch("/review/seats/aliases/{alias_id}")
def update_review_seat_alias(
    alias_id: str,
    body: SeatAliasUpdateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    before = get_seat_alias(db, alias_id)
    if not before:
        raise HTTPException(status_code=404, detail="未找到该席位别名配置")
    saved = upsert_seat_alias(
        db,
        alias_id=alias_id,
        seat_pattern=body.seat_pattern if body.seat_pattern is not None else before["seat_pattern"],
        trader_name=body.trader_name if body.trader_name is not None else before["trader_name"],
        tier=body.tier if body.tier is not None else before["tier"],
        style_tag=body.style_tag if body.style_tag is not None else before["style_tag"],
        min_wan=body.min_wan if body.min_wan is not None else float(before["min_wan"]),
        typical_wan=body.typical_wan if body.typical_wan is not None else float(before["typical_wan"]),
        shared_branch_risk=(
            body.shared_branch_risk
            if body.shared_branch_risk is not None
            else bool(before["shared_branch_risk"])
        ),
        is_active=body.is_active if body.is_active is not None else bool(before["is_active"]),
        source="ADMIN",
        note=body.note if body.note is not None else before["note"],
    )
    write_audit_log(
        db,
        category="admin_action",
        action="seat_alias_update",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="lhb_seat_aliases",
        resource_id=alias_id,
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before=before,
        after=saved,
    )
    return saved


@router.delete("/review/seats/aliases/{alias_id}")
def remove_review_seat_alias(
    alias_id: str,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    before = get_seat_alias(db, alias_id)
    if not before:
        raise HTTPException(status_code=404, detail="未找到该席位别名配置")
    deleted = delete_seat_alias(db, alias_id)
    write_audit_log(
        db,
        category="admin_action",
        action="seat_alias_delete",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="lhb_seat_aliases",
        resource_id=alias_id,
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before=before,
    )
    return {"deleted": deleted, "alias_id": alias_id}


@router.post("/review/seats/backfill")
def trigger_review_seat_backfill(
    request: Request,
    days: int = Query(default=60, ge=10, le=90),
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    if getattr(db, "read_only", False):
        cmd = get_redis_runtime(settings).enqueue_worker_command("lhb_seat_backfill", {"days": days})
        res: dict[str, Any] = {
            "synced": True,
            "queued": True,
            "action": "lhb_seat_backfill",
            "command": cmd,
        }
    else:
        res = backfill_lhb_seat_history(db, settings=settings, target_days=days, max_fetch_per_run=30)
    write_audit_log(
        db,
        category="admin_action",
        action="lhb_seat_backfill",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="intel_lhb_seats",
        resource_id="history",
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        after=res,
    )
    return res


@router.get("/review/holdings/stocks")
def get_review_holdings_stocks(
    days: int = Query(default=20, ge=5, le=60),
    scope: str = Query(default="hotmoney", pattern="^(hotmoney|hotmoney_inst|all_active)$"),
    mode: str = Query(default="calibrated", pattern="^(calibrated|raw_net)$"),
    include_suspected_exit: bool = Query(default=False),
    search: str = Query(default="", max_length=64),
    limit: int = Query(default=60, ge=5, le=120),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Rank A-share stocks by estimated active hot-money holding value."""
    return get_stock_hotmoney_holdings_ranking(
        db,
        days=days,
        scope=scope,
        mode=mode,
        include_suspected_exit=include_suspected_exit,
        search=search,
        limit=limit,
        settings=settings,
    )


@router.get("/review/holdings/traders")
def get_review_holdings_traders(
    days: int = Query(default=20, ge=5, le=60),
    scope: str = Query(default="hotmoney", pattern="^(hotmoney|hotmoney_inst|all_active)$"),
    mode: str = Query(default="calibrated", pattern="^(calibrated|raw_net)$"),
    include_suspected_exit: bool = Query(default=False),
    search: str = Query(default="", max_length=64),
    limit: int = Query(default=60, ge=5, le=120),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Rank hot-money traders & active seats by total estimated current equity portfolio."""
    return get_trader_hotmoney_holdings_ranking(
        db,
        days=days,
        scope=scope,
        mode=mode,
        include_suspected_exit=include_suspected_exit,
        search=search,
        limit=limit,
        settings=settings,
    )


@router.get("/review/holdings/stock/{symbol}")
def get_review_holdings_single_stock(
    symbol: str,
    days: int = Query(default=20, ge=5, le=60),
    scope: str = Query(default="all_active", pattern="^(hotmoney|hotmoney_inst|all_active)$"),
    mode: str = Query(default="calibrated", pattern="^(calibrated|raw_net)$"),
    include_suspected_exit: bool = Query(default=True),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Inspect estimated active hot-money/seat holdings inside a single stock."""
    return get_single_stock_hotmoney_holdings(
        db,
        symbol=symbol,
        days=days,
        scope=scope,
        mode=mode,
        include_suspected_exit=include_suspected_exit,
        settings=settings,
    )


@router.get("/review/holdings/trader")
def get_review_holdings_single_trader(
    trader: str = Query(..., min_length=1, max_length=64),
    days: int = Query(default=20, ge=5, le=60),
    mode: str = Query(default="calibrated", pattern="^(calibrated|raw_net)$"),
    include_suspected_exit: bool = Query(default=True),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Inspect all currently held stocks estimated for a specific trader/seat."""
    return get_single_trader_hotmoney_holdings(
        db,
        trader_name=trader,
        days=days,
        mode=mode,
        include_suspected_exit=include_suspected_exit,
        settings=settings,
    )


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
