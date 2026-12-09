"""Pydantic v2 schemas for M4 Admin Ops, Settings, AI Usage & US Universe Mount."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.domains.us_options.schemas import UsUniverseSymbolItem


class AiUsageDailyPoint(BaseModel):
    date: str
    total: int = 0
    ok: int = 0
    rate_limited: int = 0
    error: int = 0
    llm_calls: int = 0
    fallback_calls: int = 0


class AiUsageRoleBreakdown(BaseModel):
    agent_role: str
    label: str
    count: int = 0
    ok_count: int = 0
    rate_limited_count: int = 0
    error_count: int = 0
    share_pct: float = 0.0


class AiUsageEngineBreakdown(BaseModel):
    engine_mode: str
    label: str
    count: int = 0
    share_pct: float = 0.0


class AiUsageTopUserItem(BaseModel):
    user_id: str
    username: str
    display_name: str
    plan_code: str = "free"
    total_calls: int = 0
    ok_calls: int = 0
    rate_limited_calls: int = 0
    avg_latency_ms: float = 0.0
    last_call_at: str | None = None


class AdminAiUsageResponse(BaseModel):
    days: int = 14
    total_calls: int = 0
    ok_calls: int = 0
    rate_limited_calls: int = 0
    error_calls: int = 0
    llm_calls: int = 0
    fallback_calls: int = 0
    avg_latency_ms: float = 0.0
    daily_trend: list[AiUsageDailyPoint] = Field(default_factory=list)
    by_role: list[AiUsageRoleBreakdown] = Field(default_factory=list)
    by_engine: list[AiUsageEngineBreakdown] = Field(default_factory=list)
    top_users: list[AiUsageTopUserItem] = Field(default_factory=list)


class AdminSettingsLlmConfig(BaseModel):
    llm_configured: bool = False
    base_url: str = ""
    model: str = ""
    pro_model: str = ""
    risk_model: str = ""
    engine_mode: str = ""


class AdminSettingsResponse(BaseModel):
    registration_mode: str = "open"
    audit_retention_days: int = 90
    llm_config: AdminSettingsLlmConfig
    updated_at: str | None = None


class AdminLlmConfigUpdate(BaseModel):
    base_url: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=80)
    pro_model: str | None = Field(default=None, max_length=80)
    risk_model: str | None = Field(default=None, max_length=80)
    api_key: str | None = Field(default=None, max_length=256)


class AdminSettingsUpdateRequest(BaseModel):
    registration_mode: Literal["open", "invite_only", "closed"] | None = None
    audit_retention_days: int | None = Field(default=None, ge=30, le=3650)
    llm_config: AdminLlmConfigUpdate | None = None

    @field_validator("audit_retention_days", mode="before")
    @classmethod
    def _reject_bool_retention(cls, val: Any) -> Any:
        if isinstance(val, bool):
            raise ValueError("audit_retention_days 必须为整数，不能为布尔值")
        return val


class AdminOpsOverviewResponse(BaseModel):
    meoz: dict[str, Any] = Field(default_factory=dict)
    duckdb_path: str = ""
    table_counts: dict[str, int] = Field(default_factory=dict)
    recent_jobs: list[dict[str, Any]] = Field(default_factory=list)
    redis_enabled: bool = False
    oltp_backend: str = "duckdb"
    us_universe_total: int = 0
    us_universe_enabled: int = 0
    strategy_pending_proposals: int = 0
    strategy_active_versions: int = 0
    strategy_shadow_versions: int = 0
    settings: AdminSettingsResponse


class AdminUsUniverseResponse(BaseModel):
    items: list[UsUniverseSymbolItem] = Field(default_factory=list)
    symbols: list[UsUniverseSymbolItem] = Field(default_factory=list)
    total: int = 0
