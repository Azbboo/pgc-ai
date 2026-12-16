"""Admin Operations, Settings, AI Usage & US Universe Mount Router (zero raw SQL)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from app.auth.security import AuthUser, require_admin
from app.config import Settings, get_settings
from app.domains.admin.ai_usage_service import get_ai_usage_dashboard
from app.domains.admin.ops_alerts import (
    OpsAlertConfigUpdateRequest,
    OpsAlertOverviewResponse,
    OpsAlertTestResponse,
    ops_alert_overview,
    send_test_alert,
    update_ops_alerts,
)
from app.domains.admin.ops_service import (
    admin_delete_us_universe,
    admin_list_us_universe,
    admin_patch_us_universe,
    admin_upsert_us_universe,
    get_admin_ai_metering_policy,
    get_admin_ops_overview,
    get_admin_settings,
    update_admin_ai_metering_policy,
    update_admin_settings,
)
from app.domains.admin.schemas_ops import (
    AdminAiUsageResponse,
    AdminOpsOverviewResponse,
    AdminSettingsResponse,
    AdminSettingsUpdateRequest,
    AdminUsUniverseResponse,
    AiMeteringPolicyResponse,
    AiMeteringPolicyUpdateRequest,
)
from app.domains.audit.client_errors import ClientErrorListResponse, list_client_errors
from app.domains.audit.logger import extract_client_context
from app.domains.us_options.schemas import (
    UsUniverseCreateRequest,
    UsUniverseDeleteResponse,
    UsUniversePatchRequest,
    UsUniverseSymbolItem,
)
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/admin", tags=["admin-ops"])


@router.get("/ai-usage", response_model=AdminAiUsageResponse)
def admin_ai_usage_dashboard(
    days: int = Query(default=14, ge=1, le=90),
    agent_role: str | None = Query(default=None, max_length=32),
    top_limit: int = Query(default=10, ge=1, le=50),
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return get_ai_usage_dashboard(db, days=days, agent_role=agent_role, top_limit=top_limit)


@router.get("/ai-metering/policy", response_model=AiMeteringPolicyResponse)
def admin_get_ai_metering_policy(
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_admin_ai_metering_policy(db, settings)


@router.put("/ai-metering/policy", response_model=AiMeteringPolicyResponse)
def admin_put_ai_metering_policy(
    body: AiMeteringPolicyUpdateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return update_admin_ai_metering_policy(
        db,
        settings,
        actor=admin,
        patch=body.model_dump(exclude_unset=True),
        ip_address=ctx["ip_address"],
    )


@router.get("/settings", response_model=AdminSettingsResponse)
def admin_get_settings(
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_admin_settings(db, settings)


@router.put("/settings", response_model=AdminSettingsResponse)
def admin_put_settings(
    body: AdminSettingsUpdateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    llm_payload = body.llm_config.model_dump(exclude_unset=True) if body.llm_config is not None else None
    return update_admin_settings(
        db,
        settings,
        actor=admin,
        registration_mode=body.registration_mode,
        allow_guest_workspace=body.allow_guest_workspace,
        us_market_enabled=body.us_market_enabled,
        audit_retention_days=body.audit_retention_days,
        llm_config=llm_payload,
        ip_address=ctx["ip_address"],
    )


@router.get("/ops/overview", response_model=AdminOpsOverviewResponse)
def admin_ops_overview(
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_admin_ops_overview(db, settings)


@router.get("/ops/alerts")
def admin_ops_alerts(
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> OpsAlertOverviewResponse:
    return ops_alert_overview(db, settings)


@router.put("/ops/alerts", responses={400: {"description": "接收地址无效"}})
def admin_update_ops_alerts(
    body: OpsAlertConfigUpdateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> OpsAlertOverviewResponse:
    ctx = extract_client_context(request, settings=settings)
    return update_ops_alerts(db, settings, admin, body, ctx["ip_address"])


@router.post("/ops/alerts/test", responses={400: {"description": "未配置接收地址"}})
def admin_test_ops_alerts(
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> OpsAlertTestResponse:
    return send_test_alert(db, settings)


@router.get("/ops/client-errors")
def admin_client_errors(
    limit: int = Query(default=30, ge=1, le=100),
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> ClientErrorListResponse:
    return list_client_errors(db, limit)


@router.get("/ops/us-universe", response_model=AdminUsUniverseResponse)
def admin_ops_us_universe_list(
    include_disabled: bool = Query(default=True),
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return admin_list_us_universe(db, include_disabled=include_disabled)


@router.post("/ops/us-universe", response_model=UsUniverseSymbolItem)
def admin_ops_us_universe_create(
    body: UsUniverseCreateRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return admin_upsert_us_universe(
        db,
        actor=admin,
        symbol=body.symbol,
        name_cn=body.name_cn,
        sector=body.sector,
        asset_class=body.asset_class,
        enabled=body.enabled,
        sort_order=body.sort_order,
        ip_address=ctx["ip_address"],
    )


@router.patch("/ops/us-universe/{symbol}", response_model=UsUniverseSymbolItem)
def admin_ops_us_universe_patch(
    symbol: str,
    body: UsUniversePatchRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return admin_patch_us_universe(
        db,
        actor=admin,
        symbol=symbol,
        fields=body.model_dump(exclude_unset=True),
        ip_address=ctx["ip_address"],
    )


@router.delete("/ops/us-universe/{symbol}", response_model=UsUniverseDeleteResponse)
def admin_ops_us_universe_delete(
    symbol: str,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    ctx = extract_client_context(request, settings=settings)
    return admin_delete_us_universe(
        db,
        actor=admin,
        symbol=symbol,
        ip_address=ctx["ip_address"],
    )
