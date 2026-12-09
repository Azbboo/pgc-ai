"""09:25 Call-Auction Matrix, Outcomes & Trace Routes (/api/v1/auction)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, require_admin
from app.config import Settings, get_settings
from app.domains.auction import (
    get_auction_matrix_payload,
    get_auction_outcomes_summary,
    get_auction_trace_detail,
    run_0925_auction_pipeline,
)
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/auction", tags=["auction"])


class AuctionRunRequest(BaseModel):
    trade_date: str | None = Field(default=None, max_length=12)
    is_frozen: bool = True
    run_dual_ai: bool = True
    samples: int = Field(default=3, ge=1, le=5)


@router.get("/matrix")
def auction_matrix(
    trade_date: str | None = Query(default=None, max_length=12),
    strategy: str = Query(default="all", max_length=32),
    include_preview: bool = Query(default=True),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Unified 09:25 call-auction sector board, 4-strategy matrix & dual-channel scores."""
    return get_auction_matrix_payload(
        db,
        trade_date=trade_date,
        strategy=strategy,
        include_preview=include_preview,
        settings=settings,
    )


@router.post("/run")
def admin_run_auction_pipeline(
    body: AuctionRunRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Admin RBAC: Manually trigger 09:25 call-auction pipeline & dual-channel scoring."""
    ctx = extract_client_context(request, settings=settings)
    res = run_0925_auction_pipeline(
        db,
        settings=settings,
        trade_date=body.trade_date,
        is_frozen=body.is_frozen,
        run_dual_ai=body.run_dual_ai,
        samples=body.samples,
    )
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
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Authenticated user trace inspection (8-dim brief, few-shot cases, pro/risk samples)."""
    trace = get_auction_trace_detail(db, symbol, trade_date=trade_date)
    if not trace:
        raise HTTPException(status_code=404, detail="未找到该标的竞价研判轨迹")
    return trace
