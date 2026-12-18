"""09:25 Call-Auction Matrix, Outcomes, History & Trace Routes (/api/v1/auction)."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, require_admin
from app.config import Settings, get_settings
from app.domains.admin.command_results import finish_manual
from app.domains.auction import (
    get_auction_dates_payload,
    get_auction_matrix_payload,
    get_auction_outcomes_summary,
    get_auction_trace_detail,
    get_sector_auction_history_payload,
    get_stock_auction_history_payload,
    run_0925_auction_pipeline,
)
from app.domains.auction.pipeline_service import _resolve_target_trade_date
from app.domains.auction.time_rules import now_cn, require_run_day
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.infra.redis_client import get_redis_runtime
from app.infra.worker_commands import dispatch
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/auction", tags=["auction"])


class AuctionRunRequest(BaseModel):
    trade_date: str | None = Field(default=None, max_length=12)
    is_frozen: bool = True
    run_dual_ai: bool = True
    samples: int = Field(default=3, ge=1, le=5)


def _auction_reader(db: DuckDBClient = Depends(get_db)) -> DuckDBClient:
    # A publication may arrive less than a second after a queued read of the old file.
    # Check its signature once per auction request, retaining the per-query throttle.
    if db.read_only:
        getattr(db, "olap", db).check_published_snapshot(force=True)
    return db


@router.get("/matrix")
def auction_matrix(
    trade_date: str | None = Query(default=None, max_length=12),
    strategy: str = Query(default="all", max_length=32),
    sector: str | None = Query(default=None, max_length=64),
    include_preview: bool = Query(default=True),
    db: DuckDBClient = Depends(_auction_reader),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Unified 09:25 call-auction sector board, 4-strategy matrix, live gain overlay & sector leads."""
    return get_auction_matrix_payload(
        db,
        trade_date=trade_date,
        strategy=strategy,
        sector=sector,
        include_preview=include_preview,
        settings=settings,
    )


@router.get("/dates")
def auction_dates(
    limit: int = Query(default=60, ge=5, le=120),
    db: DuckDBClient = Depends(_auction_reader),
) -> dict[str, Any]:
    """Available historical 09:25 call-auction trading dates for replay calendar."""
    return get_auction_dates_payload(db, limit=limit)


@router.get("/stock-history/{symbol}")
def auction_stock_history(
    symbol: str,
    trade_date: str | None = Query(default=None, max_length=12),
    days: int = Query(default=10, ge=3, le=30),
    db: DuckDBClient = Depends(_auction_reader),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Dual-dimension stock auction history: micro 09:15-09:25 ticks + macro N-day evolution."""
    return get_stock_auction_history_payload(
        db,
        symbol,
        trade_date=trade_date,
        days=days,
        settings=settings,
    )


@router.get("/sector-history/{theme_code}")
def auction_sector_history(
    theme_code: str,
    trade_date: str | None = Query(default=None, max_length=12),
    days: int = Query(default=10, ge=3, le=30),
    db: DuckDBClient = Depends(_auction_reader),
) -> dict[str, Any]:
    """N-day concept sector auction strength, strong count, net amount & post-auction premium."""
    return get_sector_auction_history_payload(
        db,
        theme_code,
        trade_date=trade_date,
        days=days,
    )


@router.post("/run")
def admin_run_auction_pipeline(
    body: AuctionRunRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Admin RBAC: Manually trigger 09:25 call-auction pipeline (offloads to worker when read-only)."""
    td = _resolve_target_trade_date(db, settings, body.trade_date)
    require_run_day(td, body.is_frozen, now_cn())
    t0=time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    if getattr(db, "read_only", False):
        queued = dispatch(get_redis_runtime(settings),
            "auction_run",
            {
                "trade_date": td,
                "is_frozen": body.is_frozen,
                "run_dual_ai": body.run_dual_ai,
                "samples": body.samples,
            },
        )
        res: dict[str, Any] = {
            "ok": bool(queued),
            "command":queued,
            "queued": bool(queued),
            "trade_date": td,
            "message": "已排队，等待后台计算" if queued else "后台队列暂不可用",
        }
    else:
        res = run_0925_auction_pipeline(
            db,
            settings=settings,
            trade_date=td,
            is_frozen=body.is_frozen,
            run_dual_ai=body.run_dual_ai,
            samples=body.samples,
        )
    finish_manual(get_redis_runtime(settings), "auction_run", res, t0)
    write_audit_log(
        db,
        category="admin_action",
        action="admin.auction.run",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="auction_matrix",
        resource_id=str(res.get("trade_date") or ""),
        ip_address=ctx["ip_address"],
        after=res,
    )
    return res


@router.get("/outcomes")
def auction_outcomes(
    days: int = Query(default=30, ge=5, le=120),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Recent settled T+0/T+1 call-auction outcomes and calibration bands."""
    return get_auction_outcomes_summary(db, days=days)


@router.get("/traces/{symbol}")
def auction_trace_detail(
    symbol: str,
    trade_date: str | None = Query(default=None, max_length=12),
    _user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(_auction_reader),
) -> dict[str, Any]:
    """Authenticated user trace inspection (8-dim brief, few-shot cases, pro/risk samples)."""
    trace = get_auction_trace_detail(db, symbol, trade_date=trade_date)
    if not trace:
        raise HTTPException(status_code=404, detail="未找到该标的竞价研判轨迹")
    return trace
