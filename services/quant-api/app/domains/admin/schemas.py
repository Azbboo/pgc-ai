"""Pydantic v2 request and response schemas for M3 Admin Core APIs."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class DailyActivityPoint(BaseModel):
    date: str
    dau: int = 0
    wau: int = 0
    mau: int = 0
    new_users: int = 0


class AdminOverviewResponse(BaseModel):
    online_count: int = 0
    total_users: int = 0
    new_today: int = 0
    dau: int = 0
    wau: int = 0
    mau: int = 0
    dormant_14d: int = 0
    dormant_30d: int = 0
    daily_activity: list[DailyActivityPoint] = Field(default_factory=list)
    plan_distribution: dict[str, int] = Field(default_factory=dict)
    today_ai_calls: int = 0
    today_ai_429: int = 0
    system_health: dict[str, Any] = Field(default_factory=dict)


class AdminUserSummary(BaseModel):
    user_id: str
    username: str
    display_name: str
    role: str = "trader"
    status: str = "active"
    email: str | None = None
    phone: str | None = None
    disabled_reason: str | None = None
    disabled_at: str | None = None
    token_version: int = 1
    must_change_password: bool = False
    last_login_at: str | None = None
    last_active_at: str | None = None
    created_at: str | None = None
    admin_note: str = ""
    is_test: bool = False
    plan_code: str = "free"
    plan_expires_at: str | None = None
    is_online: bool = False


class AdminUsersListResponse(BaseModel):
    items: list[AdminUserSummary]
    users: list[AdminUserSummary]
    total: int
    limit: int
    offset: int


class AdminUserCreateRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=32)
    role: Literal["trader", "admin"] = "trader"
    email: str | None = Field(default=None, max_length=128)
    phone: str | None = Field(default=None, max_length=32)
    plan_code: str | None = Field(default=None, max_length=32)
    duration_days: int | None = Field(default=None, ge=1, le=36500)
    must_change_password: bool = False
    admin_note: str = Field(default="", max_length=512)


class AdminUserPatchRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=128)
    phone: str | None = Field(default=None, max_length=32)
    role: Literal["trader", "admin"] | None = None
    admin_note: str | None = Field(default=None, max_length=512)
    is_test: bool | None = Field(default=None, strict=True)


class AdminUserStatusRequest(BaseModel):
    status: Literal["active", "disabled"]
    reason: str = Field(default="", max_length=256)


class ForceLogoutRequest(BaseModel):
    reason: str = Field(default="管理员强制下线，请重新登录", max_length=256)


class ForceLogoutResponse(BaseModel):
    status: str = "ok"
    user_id: str
    token_version: int
    revoked_sessions: int = 0


class AdminSessionKickResponse(BaseModel):
    status: str = "ok"
    user_id: str
    session_id: str
    revoked: bool = True


class ResetPasswordRequest(BaseModel):
    new_password: str | None = Field(default=None, max_length=128)


class ResetPasswordResponse(BaseModel):
    status: str = "ok"
    user_id: str
    must_change_password: bool = True
    generated_password: str | None = None


class AdminUserDetailResponse(AdminUserSummary):
    user: AdminUserSummary
    sessions: list[dict[str, Any]] = Field(default_factory=list)
    login_events: list[dict[str, Any]] = Field(default_factory=list)
    membership: dict[str, Any] = Field(default_factory=dict)
    quota_overrides: list[dict[str, Any]] = Field(default_factory=list)
    recent_audit_logs: list[dict[str, Any]] = Field(default_factory=list)
    membership_ledger: list[dict[str, Any]] = Field(default_factory=list)


class AdminPlanItem(BaseModel):
    plan_code: str
    name: str
    tier_rank: int
    description: str = ""
    quotas: dict[str, int]
    features: dict[str, bool]
    enabled: bool = True
    updated_at: str | None = None


class AdminPlansListResponse(BaseModel):
    items: list[AdminPlanItem]
    plans: list[AdminPlanItem]


class PlanUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    tier_rank: int | None = Field(default=None, ge=1, le=100)
    description: str | None = Field(default=None, max_length=256)
    quotas: dict[str, int] | None = None
    features: dict[str, bool] | None = None
    enabled: bool | None = None

    @field_validator("quotas", mode="before")
    @classmethod
    def _reject_bool_quotas(cls, val: Any) -> Any:
        if val is None:
            return None
        if isinstance(val, dict):
            for k, v in val.items():
                if isinstance(v, bool):
                    raise ValueError(f"配额项 {k} 必须为整数，不能为布尔值")
        return val


class MembershipGrantRequest(BaseModel):
    plan_code: str = Field(..., min_length=1, max_length=32)
    duration_days: int | None = Field(default=None, le=36500)
    action: Literal["grant", "extend", "upgrade", "downgrade", "revoke"] | None = None
    note: str = Field(default="", max_length=256)


class AdminMembershipGrantResponse(BaseModel):
    status: str = "ok"
    user_id: str
    action: str
    membership: dict[str, Any]


class QuotaOverrideItem(BaseModel):
    quota_key: str = Field(..., min_length=1, max_length=48)
    value: int | bool | None = None
    override_value: int | bool | None = None
    expires_at: str | None = None
    reason: str = Field(default="", max_length=256)

    @model_validator(mode="after")
    def _validate_value(self) -> QuotaOverrideItem:
        raw = self.value if self.value is not None else self.override_value
        if raw is None:
            raise ValueError("必须提供配额覆盖值 value")
        if isinstance(raw, bool):
            self.value = raw
            return self
        if isinstance(raw, int):
            if raw < 0:
                raise ValueError("配额覆盖数值不能为负数")
            self.value = raw
            return self
        raise ValueError("配额覆盖值仅支持非负整数或布尔值")


class QuotaOverridesRequest(BaseModel):
    overrides: list[QuotaOverrideItem] = Field(default_factory=list)


class AdminQuotaOverridesResponse(BaseModel):
    status: str = "ok"
    user_id: str
    overrides: list[dict[str, Any]]
    membership: dict[str, Any]


class AdminLedgerListResponse(BaseModel):
    items: list[dict[str, Any]]
    ledger: list[dict[str, Any]]
    total: int
    limit: int
    offset: int


class BatchCodeCreateRequest(BaseModel):
    code_type: Literal["INVITE", "MEMBERSHIP"]
    count: int = Field(default=1, ge=1, le=200)
    plan_code: str | None = Field(default=None, max_length=32)
    duration_days: int | None = None
    max_uses: int = Field(default=1, ge=1, le=10000)
    expires_at: str | None = None
    batch_no: str | None = Field(default=None, max_length=64)
    note: str = Field(default="", max_length=256)

    @field_validator("code_type", mode="before")
    @classmethod
    def _upper_code_type(cls, val: Any) -> Any:
        return val.strip().upper() if isinstance(val, str) else val


class AdminCodeItem(BaseModel):
    code_id: str
    code_prefix: str = ""
    code_display: str = ""
    code_type: str
    batch_no: str = ""
    plan_code: str | None = None
    duration_days: int | None = None
    max_uses: int = 1
    used_count: int = 0
    status: str
    expires_at: str | None = None
    created_by: str | None = None
    note: str = ""
    created_at: str | None = None


class AdminCodesListResponse(BaseModel):
    items: list[AdminCodeItem]
    codes: list[AdminCodeItem]
    total: int
    limit: int
    offset: int


class BatchCodeCreateResponse(BaseModel):
    batch_no: str
    code_type: str
    count: int
    codes: list[str]
    items: list[dict[str, Any]]


class AuditLogsListResponse(BaseModel):
    items: list[dict[str, Any]]
    logs: list[dict[str, Any]]
    total: int
    limit: int
    offset: int
