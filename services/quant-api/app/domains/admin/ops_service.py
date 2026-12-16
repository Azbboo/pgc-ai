"""Admin Ops, Platform Settings, US Universe Mount & Audit Helpers (Feature #26)."""

from __future__ import annotations

import copy
from datetime import datetime
from typing import Any

from fastapi import HTTPException, status

from app.auth.security import AuthUser
from app.config import Settings
from app.domains.admin.service import get_system_status_summary
from app.domains.admin.settings_store import (
    KEY_ALLOW_GUEST_WORKSPACE,
    KEY_AUDIT_RETENTION_DAYS,
    KEY_LLM_CONFIG,
    KEY_REGISTRATION_MODE,
    KEY_US_MARKET_ENABLED,
    get_audit_retention_days,
    get_registration_mode,
    guest_workspace_enabled,
    set_registration_mode,
    set_setting,
    set_us_market_enabled,
    us_market_enabled,
)
from app.domains.audit.logger import write_audit_log
from app.domains.audit.redaction import REDACTED_VALUE
from app.domains.us_options.universe_service import (
    delete_us_universe_symbol,
    list_us_universe,
    update_us_universe_symbol,
    upsert_us_universe_symbol,
)
from app.infra.redis_client import get_redis_runtime
from app.services.llm_config_service import get_redacted_llm_status, set_runtime_llm_config
from app.storage.duckdb_client import DuckDBClient


def _serialize_us_row(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {}
    return {
        **row,
        "updated_at": str(row["updated_at"]) if row.get("updated_at") else None,
    }


def get_us_universe_symbol_snapshot(db: DuckDBClient, symbol: str) -> dict[str, Any]:
    clean = (symbol or "").strip().upper()
    if not clean:
        return {}
    row = db.fetchone_dict(
        "SELECT symbol, name_cn, sector, asset_class, enabled, sort_order, updated_at "
        "FROM us_universe_symbols WHERE symbol = ?",
        [clean],
    )
    return _serialize_us_row(row)


def get_admin_settings(db: DuckDBClient, settings: Settings) -> dict[str, Any]:
    updated_val = db.fetch_scalar(
        f"""
        SELECT MAX(updated_at) FROM platform_settings
        WHERE setting_key IN ('{KEY_REGISTRATION_MODE}', '{KEY_ALLOW_GUEST_WORKSPACE}',
                              '{KEY_US_MARKET_ENABLED}', '{KEY_AUDIT_RETENTION_DAYS}', '{KEY_LLM_CONFIG}')
        """
    )
    updated_at = (
        updated_val.isoformat()
        if isinstance(updated_val, datetime)
        else (str(updated_val) if updated_val else None)
    )
    return {
        "registration_mode": get_registration_mode(db),
        "allow_guest_workspace": guest_workspace_enabled(db),
        "us_market_enabled": us_market_enabled(db, settings),
        "audit_retention_days": get_audit_retention_days(db),
        "llm_config": get_redacted_llm_status(settings=settings, db=db),
        "updated_at": updated_at,
    }


def _audit_settings_snapshot(
    state: dict[str, Any],
    *,
    supplied_api_key: str | None = None,
) -> dict[str, Any]:
    snap = copy.deepcopy(state)
    llm = snap.get("llm_config")
    if isinstance(llm, dict):
        if (supplied_api_key is not None and supplied_api_key.strip()) or llm.get("llm_configured"):
            llm["api_key"] = REDACTED_VALUE
    return snap


def update_admin_settings(
    db: DuckDBClient,
    settings: Settings,
    *,
    actor: AuthUser,
    registration_mode: str | None = None,
    allow_guest_workspace: bool | None = None,
    us_market_enabled: bool | None = None,
    audit_retention_days: int | None = None,
    llm_config: dict[str, Any] | None = None,
    ip_address: str = "",
) -> dict[str, Any]:
    before_state = get_admin_settings(db, settings)
    before_audit = _audit_settings_snapshot(before_state)

    if allow_guest_workspace is not None:
        set_setting(db, KEY_ALLOW_GUEST_WORKSPACE, allow_guest_workspace, updated_by=actor.user_id)

    if us_market_enabled is not None:
        set_us_market_enabled(db, us_market_enabled, updated_by=actor.user_id)

    if registration_mode is not None:
        set_registration_mode(db, registration_mode, updated_by=actor.user_id)

    if audit_retention_days is not None:
        if isinstance(audit_retention_days, bool) or not isinstance(audit_retention_days, int):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="audit_retention_days 必须为整数",
            )
        if audit_retention_days < 30 or audit_retention_days > 3650:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="audit_retention_days 必须在 30 到 3650 之间",
            )
        set_setting(
            db,
            KEY_AUDIT_RETENTION_DAYS,
            int(audit_retention_days),
            updated_by=actor.user_id,
        )

    supplied_key: str | None = None
    if llm_config is not None:
        raw_key = llm_config.get("api_key")
        if raw_key == REDACTED_VALUE:
            eff_key = None
        else:
            eff_key = raw_key
            if isinstance(raw_key, str) and raw_key.strip():
                supplied_key = raw_key
        set_runtime_llm_config(
            llm_config.get("base_url"),
            llm_config.get("model"),
            eff_key,
            pro_model=llm_config.get("pro_model"),
            risk_model=llm_config.get("risk_model"),
            db=db,
            updated_by=actor.user_id,
            settings=settings,
        )

    after_state = get_admin_settings(db, settings)
    after_audit = _audit_settings_snapshot(after_state, supplied_api_key=supplied_key)

    only_llm = (
        llm_config is not None
        and registration_mode is None
        and allow_guest_workspace is None
        and us_market_enabled is None
        and audit_retention_days is None
    )
    audit_action = "llm_config_update" if only_llm else "system_config_update"
    write_audit_log(
        db,
        category="admin_action",
        action=audit_action,
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="platform_settings",
        resource_id="global",
        ip_address=ip_address,
        before=before_audit,
        after=after_audit,
    )
    return after_state


def get_admin_ops_overview(db: DuckDBClient, settings: Settings) -> dict[str, Any]:
    summary = get_system_status_summary(db, settings)
    runtime = get_redis_runtime(settings)
    oltp_backend = "postgresql" if settings.database_url.strip() else "duckdb"

    list_us_universe(db, enabled_only=False)
    us_total = int(db.fetch_scalar("SELECT COUNT(*) FROM us_universe_symbols") or 0)
    us_enabled = int(
        db.fetch_scalar("SELECT COUNT(*) FROM us_universe_symbols WHERE enabled = TRUE") or 0
    )

    pending_props = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM strategy_evolution_proposals WHERE status = 'PROPOSED'"
        )
        or 0
    )
    active_vers = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM strategy_versions WHERE status = 'ACTIVE'"
        )
        or 0
    )
    shadow_vers = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM strategy_versions WHERE status = 'SHADOW'"
        )
        or 0
    )

    return {
        "meoz": summary.get("meoz") or {},
        "duckdb_path": str(summary.get("duckdb_path") or ""),
        "table_counts": summary.get("table_counts") or {},
        "recent_jobs": summary.get("recent_jobs") or [],
        "redis_enabled": bool(runtime.is_redis_enabled),
        "oltp_backend": oltp_backend,
        "us_universe_total": us_total,
        "us_universe_enabled": us_enabled,
        "strategy_pending_proposals": pending_props,
        "strategy_active_versions": active_vers,
        "strategy_shadow_versions": shadow_vers,
        "settings": get_admin_settings(db, settings),
    }


def admin_list_us_universe(db: DuckDBClient, *, include_disabled: bool = True) -> dict[str, Any]:
    rows = [_serialize_us_row(r) for r in list_us_universe(db, enabled_only=not include_disabled)]
    return {"items": rows, "symbols": rows, "total": len(rows)}


def admin_upsert_us_universe(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    symbol: str,
    name_cn: str,
    sector: str = "",
    asset_class: str = "EQUITY",
    enabled: bool = True,
    sort_order: int = 100,
    ip_address: str = "",
) -> dict[str, Any]:
    before = get_us_universe_symbol_snapshot(db, symbol)
    row = _serialize_us_row(
        upsert_us_universe_symbol(
            db,
            symbol=symbol,
            name_cn=name_cn,
            sector=sector,
            asset_class=asset_class,
            enabled=enabled,
            sort_order=sort_order,
        )
    )
    write_audit_log(
        db,
        category="admin_action",
        action="us_universe_upsert",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="us_universe",
        resource_id=str(row.get("symbol") or symbol),
        ip_address=ip_address,
        before=before,
        after=row,
    )
    return row


def admin_patch_us_universe(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    symbol: str,
    fields: dict[str, Any],
    ip_address: str = "",
) -> dict[str, Any]:
    before = get_us_universe_symbol_snapshot(db, symbol)
    row = _serialize_us_row(update_us_universe_symbol(db, symbol, **fields))
    write_audit_log(
        db,
        category="admin_action",
        action="us_universe_patch",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="us_universe",
        resource_id=str(row.get("symbol") or symbol),
        ip_address=ip_address,
        before=before,
        after=row,
    )
    return row


def admin_delete_us_universe(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    symbol: str,
    ip_address: str = "",
) -> dict[str, Any]:
    before = get_us_universe_symbol_snapshot(db, symbol)
    res = delete_us_universe_symbol(db, symbol)
    write_audit_log(
        db,
        category="admin_action",
        action="us_universe_delete",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="us_universe",
        resource_id=str(res.get("symbol") or symbol),
        ip_address=ip_address,
        before=before,
        after={},
    )
    return res


def get_admin_ai_metering_policy(db: DuckDBClient, settings: Settings) -> dict[str, Any]:
    from app.domains.copilot.metering import get_ai_metering_policy, get_daily_budget_status

    policy = get_ai_metering_policy(db)
    return {
        **policy,
        "budget_status": get_daily_budget_status(db, settings=settings),
    }


def update_admin_ai_metering_policy(
    db: DuckDBClient,
    settings: Settings,
    *,
    actor: AuthUser,
    patch: dict[str, Any],
    ip_address: str = "",
) -> dict[str, Any]:
    from app.domains.copilot.metering import (
        get_ai_metering_policy,
        get_daily_budget_status,
        update_ai_metering_policy,
    )

    before = get_ai_metering_policy(db)
    after = update_ai_metering_policy(db, patch, updated_by=actor.user_id)
    write_audit_log(
        db,
        category="admin_action",
        action="ai_metering_policy_update",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="platform_settings",
        resource_id="ai_metering_policy",
        ip_address=ip_address,
        before=before,
        after=after,
    )
    return {
        **after,
        "budget_status": get_daily_budget_status(db, settings=settings),
    }
