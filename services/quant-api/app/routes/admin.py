"""Admin Core APIs Router (/api/v1/admin/*) with strict RBAC and zero raw SQL."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response

from app.auth.security import AuthUser, require_admin
from app.config import Settings, get_settings
from app.domains.admin import cycles
from app.domains.admin.logs_service import export_audit_logs_csv, query_audit_logs
from app.domains.admin.membership_admin_service import (
    admin_grant_membership,
    admin_list_plans,
    admin_set_quota_overrides,
    admin_update_plan,
    create_batch_redemption_codes,
    list_membership_ledger,
    list_redemption_codes,
    void_redemption_code,
)
from app.domains.admin.overview_service import get_admin_overview
from app.domains.admin.schemas import (
    AdminCodeItem,
    AdminCodesListResponse,
    AdminLedgerListResponse,
    AdminMembershipGrantResponse,
    AdminOverviewResponse,
    AdminPlanItem,
    AdminPlansListResponse,
    AdminQuotaOverridesResponse,
    AdminSessionKickResponse,
    AdminUserCreateRequest,
    AdminUserDetailResponse,
    AdminUserPatchRequest,
    AdminUsersListResponse,
    AdminUserStatusRequest,
    AdminUserSummary,
    AuditLogsListResponse,
    BatchCodeCreateRequest,
    BatchCodeCreateResponse,
    ForceLogoutRequest,
    ForceLogoutResponse,
    MembershipGrantRequest,
    PlanUpdateRequest,
    QuotaOverridesRequest,
    ResetPasswordRequest,
    ResetPasswordResponse,
)
from app.domains.admin.users_service import (
    create_admin_user,
    force_logout_user,
    get_admin_user_detail,
    kick_user_session,
    list_admin_users,
    patch_admin_user,
    reset_user_password,
    set_admin_user_status,
)
from app.domains.audit.logger import extract_client_context
from app.domains.membership import trial
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/overview", response_model=AdminOverviewResponse)
def admin_overview(
    days: int = Query(default=14, ge=1, le=90),
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_admin_overview(db, settings, days=days)


@router.get("/research-cycles", response_model=cycles.MemberCycles)
def member_cycles(
    response: Response,
    weeks: int = Query(default=8, ge=1, le=13),
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> cycles.MemberCycles:
    response.headers["Cache-Control"] = "private, no-store"
    return cycles.report(db, weeks)


@router.get("/users", response_model=AdminUsersListResponse)
def admin_list_users(
    q: str | None = Query(default=None, max_length=128),
    status: str | None = Query(default=None, max_length=32),
    plan_code: str | None = Query(default=None, max_length=32),
    activity: str | None = Query(default=None, max_length=32),
    role: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return list_admin_users(
        db,
        q=q,
        status_filter=status,
        plan_code=plan_code,
        activity=activity,
        role=role,
        limit=limit,
        offset=offset,
        settings=settings,
    )


@router.post("/users", response_model=AdminUserSummary)
def admin_create_user(
    body: AdminUserCreateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return create_admin_user(
        db,
        actor=admin,
        username=body.username,
        password=body.password,
        display_name=body.display_name,
        role=body.role,
        email=body.email,
        phone=body.phone,
        plan_code=body.plan_code,
        duration_days=body.duration_days,
        must_change_password=body.must_change_password,
        admin_note=body.admin_note,
        ip_address=ctx["ip_address"],
        settings=settings,
    )


@router.get("/users/{user_id}", response_model=AdminUserDetailResponse)
def admin_get_user_detail(
    user_id: str,
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_admin_user_detail(db, user_id, settings=settings)


@router.patch("/users/{user_id}", response_model=AdminUserSummary)
def admin_patch_user(
    user_id: str,
    body: AdminUserPatchRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return patch_admin_user(
        db,
        actor=admin,
        user_id=user_id,
        display_name=body.display_name,
        email=body.email,
        phone=body.phone,
        role=body.role,
        admin_note=body.admin_note,
        is_test=body.is_test,
        ip_address=ctx["ip_address"],
        settings=settings,
    )


@router.post("/users/{user_id}/status", response_model=AdminUserSummary)
def admin_set_user_status(
    user_id: str,
    body: AdminUserStatusRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return set_admin_user_status(
        db,
        actor=admin,
        user_id=user_id,
        target_status=body.status,
        reason=body.reason,
        ip_address=ctx["ip_address"],
        settings=settings,
    )


@router.post("/users/{user_id}/force-logout", response_model=ForceLogoutResponse)
def admin_force_logout_user(
    user_id: str,
    request: Request,
    body: ForceLogoutRequest | None = None,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    reason = body.reason if body is not None else "管理员强制下线，请重新登录"
    return force_logout_user(
        db,
        actor=admin,
        user_id=user_id,
        reason=reason,
        ip_address=ctx["ip_address"],
        settings=settings,
    )


@router.delete("/users/{user_id}/sessions/{session_id}", response_model=AdminSessionKickResponse)
def admin_kick_user_session(
    user_id: str,
    session_id: str,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return kick_user_session(
        db,
        actor=admin,
        user_id=user_id,
        session_id=session_id,
        ip_address=ctx["ip_address"],
        settings=settings,
    )


@router.post("/users/{user_id}/reset-password", response_model=ResetPasswordResponse)
def admin_reset_user_password(
    user_id: str,
    request: Request,
    body: ResetPasswordRequest | None = None,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    new_pwd = body.new_password if body is not None else None
    return reset_user_password(
        db,
        actor=admin,
        user_id=user_id,
        new_password=new_pwd,
        ip_address=ctx["ip_address"],
        settings=settings,
    )


@router.get("/membership/trial")
def get_trial_policy(admin:AuthUser=Depends(require_admin),db:DuckDBClient=Depends(get_db))->trial.TrialStatus:
    return trial.status(db)


@router.put("/membership/trial")
def configure_trial(body:trial.TrialPolicy,admin:AuthUser=Depends(require_admin),db:DuckDBClient=Depends(get_db))->trial.TrialStatus:
    return trial.change(db,body,admin.user_id)


@router.get("/plans", response_model=AdminPlansListResponse)
def admin_get_plans(
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return admin_list_plans(db)


@router.put("/plans/{plan_code}", response_model=AdminPlanItem)
def admin_put_plan(
    plan_code: str,
    body: PlanUpdateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return admin_update_plan(
        db,
        actor=admin,
        plan_code=plan_code,
        name=body.name,
        tier_rank=body.tier_rank,
        description=body.description,
        quotas=body.quotas,
        features=body.features,
        enabled=body.enabled,
        ip_address=ctx["ip_address"],
    )


@router.post("/users/{user_id}/membership", response_model=AdminMembershipGrantResponse)
def admin_post_user_membership(
    user_id: str,
    body: MembershipGrantRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return admin_grant_membership(
        db,
        actor=admin,
        user_id=user_id,
        plan_code=body.plan_code,
        duration_days=body.duration_days,
        action=body.action,
        note=body.note,
        ip_address=ctx["ip_address"],
    )


@router.put("/users/{user_id}/quota-overrides", response_model=AdminQuotaOverridesResponse)
def admin_put_quota_overrides(
    user_id: str,
    body: QuotaOverridesRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return admin_set_quota_overrides(
        db,
        actor=admin,
        user_id=user_id,
        overrides=[item.model_dump() for item in body.overrides],
        ip_address=ctx["ip_address"],
    )


@router.get("/membership/ledger", response_model=AdminLedgerListResponse)
def admin_get_membership_ledger(
    user_id: str | None = Query(default=None, max_length=64),
    source: str | None = Query(default=None, max_length=32),
    action: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return list_membership_ledger(
        db,
        user_id=user_id,
        source=source,
        action=action,
        limit=limit,
        offset=offset,
    )


@router.get("/codes", response_model=AdminCodesListResponse)
def admin_get_codes(
    code_type: str | None = Query(default=None, max_length=32),
    status: str | None = Query(default=None, max_length=32),
    batch_no: str | None = Query(default=None, max_length=64),
    plan_code: str | None = Query(default=None, max_length=32),
    q: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return list_redemption_codes(
        db,
        code_type=code_type,
        status_filter=status,
        batch_no=batch_no,
        plan_code=plan_code,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.post("/codes/batch", response_model=BatchCodeCreateResponse)
def admin_create_batch_codes(
    body: BatchCodeCreateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return create_batch_redemption_codes(
        db,
        actor=admin,
        code_type=body.code_type,
        count=body.count,
        plan_code=body.plan_code,
        duration_days=body.duration_days,
        max_uses=body.max_uses,
        expires_at=body.expires_at,
        batch_no=body.batch_no,
        note=body.note,
        ip_address=ctx["ip_address"],
    )


@router.post("/codes/{code_id}/void", response_model=AdminCodeItem)
def admin_void_code(
    code_id: str,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return void_redemption_code(
        db,
        actor=admin,
        code_id=code_id,
        ip_address=ctx["ip_address"],
    )


@router.get("/logs", response_model=AuditLogsListResponse)
def admin_get_logs(
    category: str | None = Query(default=None, max_length=32),
    action: str | None = Query(default=None, max_length=64),
    actor: str | None = Query(default=None, max_length=64),
    actor_user_id: str | None = Query(default=None, max_length=64),
    target_user_id: str | None = Query(default=None, max_length=64),
    outcome: str | None = Query(default=None, max_length=32),
    q: str | None = Query(default=None, max_length=128),
    start_at: str | None = Query(default=None, max_length=64),
    end_at: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return query_audit_logs(
        db,
        category=category,
        action=action,
        actor=actor,
        actor_user_id=actor_user_id,
        target_user_id=target_user_id,
        outcome=outcome,
        q=q,
        start_at=start_at,
        end_at=end_at,
        limit=limit,
        offset=offset,
    )


@router.get("/logs/export")
def admin_export_logs(
    request: Request,
    category: str | None = Query(default=None, max_length=32),
    action: str | None = Query(default=None, max_length=64),
    actor: str | None = Query(default=None, max_length=64),
    actor_user_id: str | None = Query(default=None, max_length=64),
    target_user_id: str | None = Query(default=None, max_length=64),
    outcome: str | None = Query(default=None, max_length=32),
    q: str | None = Query(default=None, max_length=128),
    start_at: str | None = Query(default=None, max_length=64),
    end_at: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=5000, ge=1, le=20000),
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    ctx = extract_client_context(request, settings=settings)
    csv_bytes, filename = export_audit_logs_csv(
        db,
        actor=admin,
        category=category,
        action=action,
        actor_filter=actor,
        actor_user_id=actor_user_id,
        target_user_id=target_user_id,
        outcome=outcome,
        q=q,
        start_at=start_at,
        end_at=end_at,
        limit=limit,
        ip_address=ctx["ip_address"],
    )
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
