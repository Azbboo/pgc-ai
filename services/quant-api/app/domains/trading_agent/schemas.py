"""Pydantic v2 request/response contracts for Unified Trading & Intelligence Agent."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

StyleMode = Literal["short_mainline", "trend_leader", "event_lurk"]
CapitalTier = Literal["SMALL", "MID", "LARGE"]
MarketCode = Literal["CN_A"]
ProposalType = Literal[
    "BATTLE_PLAN_UPSERT",
    "MONITOR_RULE_CREATE",
    "RISK_BOOK_PLAN",
    "STRATEGY_EVOLUTION",
]
SlotKind = Literal[
    "PREMARKET_0845",
    "AUCTION_0926",
    "INTRADAY_ALERT",
    "POSTMARKET_1525",
    "POSTMARKET_1730",
]


class MissionRunRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=400)
    style_mode: StyleMode = "short_mainline"
    market: MarketCode = "CN_A"
    include_web_search: bool = True
    include_personal_clips: bool = False
    max_picks: int = Field(default=6, ge=1, le=12)


AdvisorLens = Literal["balanced", "leader_relay", "trend_chan", "strict_risk"]


class AdvisorChatRequest(BaseModel):
    model_profile_id: str | None = Field(default=None, max_length=64)
    lens: AdvisorLens = "balanced"
    message: str = Field(..., min_length=1, max_length=800)
    session_id: str | None = Field(default=None, max_length=36)
    symbol: str | None = Field(default=None, max_length=32)
    market: MarketCode = "CN_A"
    deep_consult: bool = False


class ObserveStockRequest(BaseModel):
    action: Literal["ADD_RESEARCH_POOL", "ADD_WATCHLIST"]
    symbol: str = Field(min_length=6, max_length=12)


class PickActionRequest(BaseModel):
    action: Literal["ADD_RESEARCH_POOL", "ADD_WATCHLIST", "CONFIRM_PENDING", "DISMISS", "RESTORE"]
    group_name: str = Field(default="AI精选", max_length=32)
    planned_pct: int | None = Field(default=None, ge=0, le=100)


class ProposalResolveRequest(BaseModel):
    decision: Literal["ACCEPT", "MODIFY_ACCEPT", "REJECT", "UNDO"]
    payload_override: dict[str, Any] | None = None
    note: str = Field(default="", max_length=240)


class MemoryStatusRequest(BaseModel):
    is_active: bool | None = None
    weight: float | None = Field(default=None, ge=0.1, le=3.0)


class TradingProfileUpdateRequest(BaseModel):
    revision: int = Field(default=0, ge=0, lt=2**31 - 1, strict=True)
    sync_confirmed: bool = Field(default=False, strict=True)
    capital_tier: CapitalTier | None = None
    primary_style: str | None = Field(default=None, max_length=32)
    preferred_style: StyleMode | None = None
    max_single_pos_pct: float | None = Field(default=None, ge=0.0, le=50.0, allow_inf_nan=False)
    max_drawdown_alert_pct: float | None = Field(default=None, ge=3.0, le=30.0)
    enable_intraday_sentinel: bool | None = None
    enable_auction_check: bool | None = None
    auto_sync_enabled: bool | None = None
    sync_watchlist: bool | None = None
    sync_research_pool: bool | None = None
    sync_review_plan: bool | None = None
    watchlist_retention_days: int | None = Field(default=None, ge=1, le=7)


class LlmTierRoutePatch(BaseModel):
    base_url: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=80)
    api_key: str | None = Field(default=None, max_length=256)
    enabled: bool | None = None


class AdminAgentConfigUpdateRequest(BaseModel):
    fast_model: str | None = Field(default=None, max_length=80)
    reasoning_model: str | None = Field(default=None, max_length=80)
    pro_model: str | None = Field(default=None, max_length=80)
    risk_model: str | None = Field(default=None, max_length=80)
    tier_routes: dict[str, LlmTierRoutePatch | None] | None = None
    search_enabled: bool | None = None
    bocha_api_key: str | None = Field(default=None, max_length=256)
    tavily_api_key: str | None = Field(default=None, max_length=256)
    preferred_cn: Literal["bocha", "tavily"] | None = None
    preferred_global: Literal["tavily", "bocha"] | None = None
    max_daily_auto_picks: int | None = Field(default=None, ge=1, le=10)
    intraday_poll_minutes: int | None = Field(default=None, ge=5, le=60)
    enable_premarket: bool | None = None
    enable_auction: bool | None = None
    enable_intraday: bool | None = None
    enable_postmarket: bool | None = None


class AdminAgentTriggerRequest(BaseModel):
    slot_kind: SlotKind = "POSTMARKET_1730"
    trade_date: str | None = Field(default=None, max_length=12)
    style_mode: StyleMode = "short_mainline"
    offline_only: bool = False


class AdminAgentTriggerResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    slot_kind: SlotKind
    run_id: str | None
    status: Literal["QUEUED", "RUNNING", "FAILED", "COMPLETED", "DEGRADED", "BUDGET_CAPPED", "SKIPPED"]
    kind: Literal["AUTO", "MANUAL", "REPLAY"]
    published_at: str | None
    note: str
    asynchronous: bool
    reused: bool
    picks_count: int | None
    offline_only: bool
    trade_date: str | None = None
