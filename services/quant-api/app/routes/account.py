"""Self-service Account Routes (/api/v1/account/*) with zero raw SQL."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from app.auth.owner import Owner
from app.auth.security import AuthUser, extract_current_session_id, get_current_user, set_auth_cookies
from app.config import Settings, get_settings
from app.domains.account.service import (
    change_account_password,
    get_account_membership_summary,
    get_account_profile,
    kick_account_session,
    list_account_sessions,
    update_account_profile,
)
from app.domains.audit.logger import extract_client_context
from app.domains.membership.activation import CodePreview
from app.domains.membership.codes_service import preview, redeem_membership_code
from app.domains.research import connections, usage
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/account", tags=["account"])


class AccountProfileUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=128)
    phone: str | None = Field(default=None, max_length=32)


class AccountPasswordChangeRequest(BaseModel):
    old_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128)


class CodeRequest(BaseModel):
    code: str = Field(..., max_length=64, repr=False)


class AccountRedeemRequest(CodeRequest):
    receipt: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    queue: bool = Field(False, strict=True)


class AccountProfileResponse(BaseModel):
    user_id: str
    username: str
    display_name: str
    role: str
    status: str
    must_change_password: bool = False
    email: str | None = None
    phone: str | None = None
    plan_code: str = "free"
    created_at: str | None = None
    last_login_at: str | None = None
    last_active_at: str | None = None


class AccountPasswordChangeResponse(BaseModel):
    access_token: str
    status: str
    message: str
    must_change_password: bool = False


class AccountSessionItem(BaseModel):
    session_id: str
    ip_address: str = ""
    device_label: str = ""
    user_agent: str = ""
    last_seen_at: str | None = None
    created_at: str | None = None
    expires_at: str | None = None
    is_current: bool = False


class AccountSessionsResponse(BaseModel):
    items: list[AccountSessionItem]
    sessions: list[AccountSessionItem]


class AccountSessionKickResponse(BaseModel):
    status: str
    session_id: str
    revoked: bool = True


class AccountUsageSnapshot(BaseModel):
    ai_calls_hour_used: int = 0
    ai_calls_day_used: int = 0
    watchlist_used: int = 0
    monitor_rules_used: int = 0
    research_pool_month_used: int = 0
    clips_month_used: int = 0


class MembershipLedgerItem(BaseModel):
    ledger_id: str
    action: str
    from_plan: str | None = None
    to_plan: str
    delta_days: int = 0
    expires_after: str | None = None
    source: str = ""
    ref_code_id: str | None = None
    note: str = ""
    created_at: str | None = None


class AccountPlan(BaseModel):
    plan_code: str
    name: str
    description: str
    tier_rank: int
    quotas: dict[str, int]
    features: dict[str, bool]


class ScheduledPlan(BaseModel):
    plan_code: str
    plan_name: str
    starts_at: str
    expires_at: str | None = None


class AccountMembershipResponse(BaseModel):
    plan_code: str
    plan_name: str
    tier_rank: int
    status: str
    starts_at: str | None = None
    expires_at: str | None = None
    source: str = "DEFAULT"
    is_expiring_soon: bool = False
    is_admin_bypass: bool = False
    quotas: dict[str, int]
    features: dict[str, bool]
    overrides: list[dict[str, Any]]
    usage: AccountUsageSnapshot
    ledger: list[MembershipLedgerItem]
    recent_ledger: list[MembershipLedgerItem]
    available_plans: list[AccountPlan] = Field(default_factory=list)
    scheduled_plans: list[ScheduledPlan] = Field(default_factory=list)


class AccountRedeemResponse(BaseModel):
    status: str
    action: str
    plan_code: str
    plan_name: str
    delta_days: int
    expires_at: str
    membership: dict[str, Any]


@router.get("/profile", response_model=AccountProfileResponse)
def get_profile(
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_account_profile(db, user.user_id)


@router.patch("/profile", response_model=AccountProfileResponse)
def patch_profile(
    body: AccountProfileUpdateRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return update_account_profile(
        db,
        user.user_id,
        display_name=body.display_name,
        email=body.email,
        phone=body.phone,
        ip_address=ctx["ip_address"],
    )


@router.post("/password", response_model=AccountPasswordChangeResponse)
def post_password(
    body: AccountPasswordChangeRequest,
    response: Response,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    current_sid = extract_current_session_id(request, settings)
    result, access, refresh = change_account_password(
        db,
        user,
        old_password=body.old_password,
        new_password=body.new_password,
        current_sid=current_sid,
        settings=settings,
        **ctx,
    )
    set_auth_cookies(response, access, refresh, settings)
    response.headers["Cache-Control"] = "private, no-store"
    return {**result, "access_token": access}


@router.get("/sessions", response_model=AccountSessionsResponse)
def get_sessions(
    request: Request,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    current_sid = extract_current_session_id(request, settings)
    return list_account_sessions(db, user.user_id, current_sid=current_sid)


@router.delete("/sessions/{session_id}", response_model=AccountSessionKickResponse)
def delete_session(
    session_id: str,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return kick_account_session(
        db,
        user.user_id,
        session_id,
        ip_address=ctx["ip_address"],
        settings=settings,
    )


@router.get("/research-usage")
def research_statement(owner: Owner, db: DuckDBClient = Depends(get_db)) -> usage.ResearchStatement:
    return usage.statement(db, owner)


@router.get("/personal-service")
def get_personal_connection(owner: Owner, db: DuckDBClient = Depends(get_db)) -> connections.ServiceAccess:
    return connections.status(db, owner)


@router.put("/personal-service")
def update_personal_connection(
    body: connections.Permission, owner: Owner, db: DuckDBClient = Depends(get_db)
) -> connections.ServiceAccess:
    return connections.update(db, owner, body)


@router.get("/membership", response_model=AccountMembershipResponse)
def get_membership(
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_account_membership_summary(db, user.user_id, role=user.role)


@router.post("/redeem/preview")
def check_redemption(body: CodeRequest, user: Owner, db: DuckDBClient = Depends(get_db)) -> CodePreview:
    return preview(db, user, body.code)


@router.post("/redeem", response_model=AccountRedeemResponse)
def post_redeem(
    body: AccountRedeemRequest,
    request: Request,
    user: Owner,
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return redeem_membership_code(
        db,
        user,
        body.code,
        receipt=body.receipt,
        queue=body.queue,
        ip_address=ctx["ip_address"],
    )
