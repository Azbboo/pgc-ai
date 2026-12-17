"""Platform-wide key-value settings persisted in OLTP `platform_settings`."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.storage.duckdb_client import DuckDBClient

KEY_ALLOW_GUEST_WORKSPACE = "allow_guest_workspace"
KEY_SESSION_NOT_BEFORE = "session_not_before"
KEY_US_MARKET_ENABLED = "us_market_enabled"
KEY_BARRAGE_ENABLED = "barrage_enabled"
KEY_BARRAGE_STRATEGY_SIGNALS_ENABLED = "barrage_strategy_signals_enabled"
KEY_REGISTRATION_MODE = "registration_mode"
KEY_AUDIT_RETENTION_DAYS = "audit_retention_days"
KEY_LLM_CONFIG = "llm_config"
KEY_INTEL_SEARCH_CONFIG = "intel_search_config"
KEY_AGENT_POLICY = "intel_agent_policy"
KEY_AI_METERING_POLICY = "ai_metering_policy"
KEY_OPS_ALERT_CONFIG = "ops_alert_config"
KEY_OPS_ALERT_LAST_EVENT = "ops_alert_last_event"

VALID_REGISTRATION_MODES: tuple[str, ...] = ("open", "invite_only", "closed")
RegistrationMode = Literal["open", "invite_only", "closed"]


def get_setting(db: DuckDBClient, key: str, default: Any = None) -> Any:
    row = db.fetchone_dict(
        "SELECT value_json FROM platform_settings WHERE setting_key = ?",
        [key],
    )
    if not row or row.get("value_json") is None:
        return default
    raw = row["value_json"]
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except Exception:
        return raw


def set_setting(
    db: DuckDBClient,
    key: str,
    value: Any,
    *,
    updated_by: str | None = None,
) -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    raw = json.dumps(value, ensure_ascii=False)
    db.execute(
        """
        INSERT OR REPLACE INTO platform_settings (setting_key, value_json, updated_by, updated_at)
        VALUES (?, ?, ?, ?)
        """,
        [key, raw, updated_by, now],
    )


def get_session_not_before(db: DuckDBClient) -> int:
    """Latest restore time in whole UTC seconds, or zero before the first restore."""
    value = get_setting(db, KEY_SESSION_NOT_BEFORE, 0)
    try:
        return max(0, int(value))
    except (TypeError, ValueError, OverflowError):
        return 0


def get_registration_mode(db: DuckDBClient) -> RegistrationMode:
    val = get_setting(db, KEY_REGISTRATION_MODE, get_settings().default_registration_mode)
    mode = str(val or "invite_only").strip().lower()
    if mode == "invite_only":
        return "invite_only"
    if mode == "closed":
        return "closed"
    return "open" if mode == "open" else "invite_only"


def guest_workspace_enabled(db: DuckDBClient) -> bool:
    """Changes made by an admin take precedence over the deployment fallback."""
    return get_setting(db, KEY_ALLOW_GUEST_WORKSPACE, get_settings().allow_guest_workspace) is True


def us_market_enabled(db: DuckDBClient, settings: Settings | None = None) -> bool:
    """Workspace visibility only. An explicit platform setting wins over deployment defaults."""
    value = get_setting(db, KEY_US_MARKET_ENABLED, None)
    if isinstance(value, bool):
        return value
    cfg = settings or get_settings()
    if isinstance(cfg.default_us_market_enabled, bool):
        return cfg.default_us_market_enabled
    return bool(cfg.massive_api_key and cfg.massive_api_key.get_secret_value().strip())


def set_us_market_enabled(db: DuckDBClient, enabled: bool, *, updated_by: str | None = None) -> bool:
    set_setting(db, KEY_US_MARKET_ENABLED, enabled, updated_by=updated_by)
    return enabled


def barrage_enabled(db: DuckDBClient) -> bool:
    return get_setting(db, KEY_BARRAGE_ENABLED, True) is True


def set_barrage_enabled(db: DuckDBClient, enabled: bool, *, updated_by: str | None = None) -> bool:
    set_setting(db, KEY_BARRAGE_ENABLED, enabled, updated_by=updated_by)
    return enabled


def barrage_strategy_signals_enabled(db: DuckDBClient) -> bool:
    return get_setting(db, KEY_BARRAGE_STRATEGY_SIGNALS_ENABLED, True) is True


def set_barrage_strategy_signals_enabled(
    db: DuckDBClient, enabled: bool, *, updated_by: str | None = None
) -> bool:
    set_setting(db, KEY_BARRAGE_STRATEGY_SIGNALS_ENABLED, enabled, updated_by=updated_by)
    return enabled


def set_registration_mode(
    db: DuckDBClient,
    mode: str,
    *,
    updated_by: str | None = None,
) -> RegistrationMode:
    clean = (mode or "").strip().lower()
    if clean not in VALID_REGISTRATION_MODES:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的注册模式: {mode}（仅支持 open / invite_only / closed）",
        )
    set_setting(db, KEY_REGISTRATION_MODE, clean, updated_by=updated_by)
    return clean  # type: ignore[return-value]


def get_audit_retention_days(db: DuckDBClient) -> int:
    raw = get_setting(db, KEY_AUDIT_RETENTION_DAYS, 90)
    try:
        days = int(raw)
    except Exception:
        days = 90
    return max(30, min(3650, days))


def get_public_auth_config(db: DuckDBClient) -> dict[str, Any]:
    mode = get_registration_mode(db)
    return {
        "registration_mode": mode,
        "invite_required": mode == "invite_only",
        "allow_guest_workspace": guest_workspace_enabled(db),
        "us_market_enabled": us_market_enabled(db),
    }
