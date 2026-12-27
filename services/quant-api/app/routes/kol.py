"""Notable Trader / KOL Stock Reviews & Whitelist Routes (/api/v1/kol)."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, get_optional_user, require_admin
from app.config import Settings, get_settings
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.domains.kol.collector_service import publish_admin_public_clip, sync_kol_public_reviews
from app.domains.kol.leaderboard_service import (
    get_batch_kol_badges,
    get_kol_author_detail,
    get_recent_kol_reviews,
)
from app.domains.kol.rankings_service import get_kol_hot_rankings
from app.domains.kol.repository import (
    delete_author,
    get_author,
    get_scorecards_map,
    list_active_review_counts_by_author,
    list_authors,
    upsert_author,
)
from app.domains.kol.review_queries import RECENT_REVIEWS_MAX
from app.domains.kol.review_service import get_stock_kol_reviews, refresh_or_analyze_stock_kol
from app.domains.kol.scorecard_service import backfill_kol_outcomes_and_scorecards
from app.domains.kol.seed_authors import ensure_seed_kol_authors
from app.infra.redis_client import get_redis_runtime
from app.infra.worker_commands import dispatch
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/kol", tags=["kol"])


class KolAuthorCreateRequest(BaseModel):
    display_name: str = Field(..., min_length=1, max_length=64)
    tier: str = Field(default="A", max_length=8)
    school_tag: str = Field(default="", max_length=48)
    platform_handles: dict[str, str] = Field(default_factory=dict)
    bio: str = Field(default="", max_length=400)
    is_active: bool = True


class KolAuthorUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=64)
    tier: str | None = Field(default=None, max_length=8)
    school_tag: str | None = Field(default=None, max_length=48)
    platform_handles: dict[str, str] | None = None
    bio: str | None = Field(default=None, max_length=400)
    is_active: bool | None = None


class KolPublicClipRequest(BaseModel):
    source_platform: str = Field(default="私域投研摘录", max_length=32)
    author_name: str = Field(..., min_length=1, max_length=64)
    title: str = Field(default="", max_length=160)
    raw_text: str = Field(..., min_length=4, max_length=12000)
    source_url: str = Field(default="", max_length=512)
    trade_date: str | None = Field(default=None, max_length=12)


class KolBatchBadgesRequest(BaseModel):
    symbols: list[str] = Field(default_factory=list, max_length=100)
    days: int = Field(default=7, ge=1, le=30)


@router.get("/stocks/{symbol}/reviews")
def get_kol_reviews_for_stock(
    symbol: str,
    days: int = Query(default=7, ge=1, le=30),
    include_ai: bool = Query(default=True),
    _user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Read-only per-stock KOL commentary view (open to guests & logged-in users)."""
    return get_stock_kol_reviews(db, symbol, days=days, include_ai=include_ai, settings=settings)


@router.post("/stocks/{symbol}/refresh")
async def refresh_kol_reviews_for_stock(
    symbol: str,
    request: Request,
    force: bool = Query(default=False),
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """On-demand cold-stock live fetch or AI school fallback (login required; 2h shared cache)."""
    return await refresh_or_analyze_stock_kol(
        db,
        symbol,
        request=request,
        user=user,
        settings=settings,
        force=force,
    )


@router.get("/authors")
def get_kol_authors(
    active_only: bool = Query(default=True),
    has_reviews_only: bool = Query(default=False),
    _user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """List curated KOL authors with rolling 30-day scorecards."""
    ensure_seed_kol_authors(db)
    authors = list_authors(db, active_only=active_only)
    cards = get_scorecards_map(db)
    review_counts = list_active_review_counts_by_author(db)
    enriched: list[dict[str, Any]] = []
    for a in authors:
        aid = str(a["author_id"])
        a["scorecard"] = cards.get(aid)
        a["review_count"] = review_counts.get(aid, 0)
        if has_reviews_only and a["review_count"] <= 0 and a["scorecard"] is None:
            continue
        enriched.append(a)
    return {"authors": enriched, "total": len(enriched)}


@router.get("/authors/{author_id}")
def get_kol_author_profile(
    author_id: str,
    limit: int = Query(default=30, ge=1, le=100),
    _user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Read-only KOL author profile, 30-day scorecard & recent stock calls."""
    detail = get_kol_author_detail(db, author_id, limit=limit)
    if detail is None:
        raise HTTPException(status_code=404, detail="未找到该选手档案")
    return detail


@router.post("/stocks/batch-badges")
def get_kol_batch_stock_badges(
    body: KolBatchBadgesRequest,
    _user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Batch read-only lightweight KOL review counts for screener result rows."""
    badges = get_batch_kol_badges(db, body.symbols, days=body.days, settings=settings)
    return {"badges": badges}


@router.get("/reviews/recent")
def get_recent_reviews_feed(
    limit: int = Query(default=60, ge=1, le=RECENT_REVIEWS_MAX),
    include_ai: bool = Query(default=False),
    _user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Read-only feed of latest persisted real community/KOL commentary across stocks."""
    return get_recent_kol_reviews(db, limit=limit, include_ai=include_ai)


@router.get("/rankings")
def get_kol_rankings(
    days: int = Query(default=3, ge=1, le=7),
    hide_high_risk: bool = Query(default=False),
    limit_stocks: int = Query(default=30, ge=5, le=80),
    limit_themes: int = Query(default=20, ge=5, le=50),
    _user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Read-only ranked hot directions and stocks discussed by notable traders/essence posts."""
    return get_kol_hot_rankings(
        db,
        days=days,
        hide_high_risk=hide_high_risk,
        limit_stocks=limit_stocks,
        limit_themes=limit_themes,
        settings=settings,
    )


@router.post("/authors")
def create_kol_author(
    body: KolAuthorCreateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    author = upsert_author(
        db,
        display_name=body.display_name,
        tier=body.tier,
        school_tag=body.school_tag,
        platform_handles=body.platform_handles,
        bio=body.bio,
        is_active=body.is_active,
    )
    write_audit_log(
        db,
        category="admin_action",
        action="kol_author_create",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="kol_author",
        resource_id=str(author.get("author_id") or ""),
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        after=author,
    )
    return author


@router.patch("/authors/{author_id}")
def update_kol_author(
    author_id: str,
    body: KolAuthorUpdateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    before = get_author(db, author_id)
    if not before:
        raise HTTPException(status_code=404, detail="未找到该选手记录")
    updated = upsert_author(
        db,
        author_id=author_id,
        display_name=body.display_name if body.display_name is not None else before["display_name"],
        tier=body.tier if body.tier is not None else before["tier"],
        school_tag=body.school_tag if body.school_tag is not None else before["school_tag"],
        platform_handles=(
            body.platform_handles if body.platform_handles is not None else before.get("platform_handles")
        ),
        bio=body.bio if body.bio is not None else before["bio"],
        is_active=body.is_active if body.is_active is not None else bool(before["is_active"]),
    )
    write_audit_log(
        db,
        category="admin_action",
        action="kol_author_update",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="kol_author",
        resource_id=author_id,
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before=before,
        after=updated,
    )
    return updated


@router.delete("/authors/{author_id}")
def remove_kol_author(
    author_id: str,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    before = get_author(db, author_id)
    if not before:
        raise HTTPException(status_code=404, detail="未找到该选手记录")
    deleted = delete_author(db, author_id)
    write_audit_log(
        db,
        category="admin_action",
        action="kol_author_delete",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="kol_author",
        resource_id=author_id,
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before=before,
    )
    return {"deleted": deleted, "author_id": author_id}


@router.post("/clips/public")
async def admin_publish_public_kol_clip(
    body: KolPublicClipRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Admin bridge publishing a pasted private/paid note into public stock KOL reviews."""
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    try:
        res = await publish_admin_public_clip(
            db,
            source_platform=body.source_platform,
            author_name=body.author_name,
            title=body.title,
            raw_text=body.raw_text,
            source_url=body.source_url,
            trade_date=body.trade_date,
            settings=settings,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    write_audit_log(
        db,
        category="admin_action",
        action="kol_public_clip_publish",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="stock_kol_reviews",
        resource_id=body.author_name,
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        after=res,
    )
    return res


@router.post("/sync")
def trigger_kol_sync(
    request: Request,
    max_symbols: int = Query(default=25, ge=1, le=50),
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    if getattr(db, "read_only", False):
        cmd = dispatch(get_redis_runtime(settings), "kol_sync", {"max_symbols": max_symbols})
        res: dict[str, Any] = {"synced": False, "queued": True, "action": "kol_sync", "command": cmd}
    else:
        res = sync_kol_public_reviews(db, max_symbols=max_symbols, settings=settings)
    write_audit_log(
        db,
        category="admin_action",
        action="kol_sync",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="stock_kol_reviews",
        resource_id="batch",
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        after=res,
    )
    return res


@router.post("/backfill-scorecards")
def trigger_kol_scorecard_backfill(
    request: Request,
    window_days: int = Query(default=30, ge=7, le=90),
    recompute_all: bool = Query(default=False),
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    if getattr(db, "read_only", False):
        cmd = dispatch(get_redis_runtime(settings),
            "kol_backfill", {"window_days": window_days, "recompute_all": recompute_all}
        )
        res: dict[str, Any] = {"synced": False, "queued": True, "action": "kol_backfill", "command": cmd}
    else:
        res = backfill_kol_outcomes_and_scorecards(
            db, window_days=window_days, recompute_all=recompute_all
        )
    write_audit_log(
        db,
        category="admin_action",
        action="kol_backfill_scorecards",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="kol_scorecards",
        resource_id="all",
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        after=res,
    )
    return res
