"""Pydantic v2 Request & Response Schemas for US Market & Options Domain."""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from .position_schemas import (
    UsOptionType as UsOptionType,
)
from .position_schemas import (
    UsPortfolioGreeks as UsPortfolioGreeks,
)
from .position_schemas import (
    UsPositionCloseRequest as UsPositionCloseRequest,
)
from .position_schemas import (
    UsPositionCreateRequest as UsPositionCreateRequest,
)
from .position_schemas import (
    UsPositionItem as UsPositionItem,
)
from .position_schemas import (
    UsPositionLegInput as UsPositionLegInput,
)
from .position_schemas import (
    UsPositionPatchRequest as UsPositionPatchRequest,
)
from .position_schemas import (
    UsPositionsCreateResponse as UsPositionsCreateResponse,
)
from .position_schemas import (
    UsPositionsListResponse as UsPositionsListResponse,
)
from .position_schemas import (
    UsSide as UsSide,
)

UsAssetClass = Literal["EQUITY", "ETF"]
UsOptionAssetClass = Literal["EQUITY", "ETF", "OPTION"]
UsRuleType = Literal[
    "STOCK_PRICE_ABOVE",
    "STOCK_PRICE_BELOW",
    "OPTION_PRICE_ABOVE",
    "OPTION_PRICE_BELOW",
    "OPTION_IV_ABOVE",
    "OPTION_IV_BELOW",
    "GEX_WALL_TOUCH",
    "ZERO_GAMMA_CROSS",
]


def _ensure_finite(value: float | None) -> float | None:
    if value is None:
        return None
    if math.isnan(value) or math.isinf(value):
        raise ValueError("数值必须为有限实数")
    return float(value)


class UsUniverseSymbolItem(BaseModel):
    symbol: str
    name_cn: str
    sector: str = ""
    asset_class: str = "EQUITY"
    enabled: bool = True
    sort_order: int = 100
    updated_at: str | None = None


class UsUniverseCreateRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=16)
    name_cn: str = Field(..., min_length=1, max_length=64)
    sector: str = Field(default="", max_length=64)
    asset_class: UsAssetClass = "EQUITY"
    enabled: bool = True
    sort_order: int = Field(default=100, ge=0, le=9999)


class UsUniversePatchRequest(BaseModel):
    name_cn: str | None = Field(default=None, min_length=1, max_length=64)
    sector: str | None = Field(default=None, max_length=64)
    asset_class: UsAssetClass | None = None
    enabled: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=9999)


class UsUniverseDeleteResponse(BaseModel):
    deleted: bool
    symbol: str


class UsBarItem(BaseModel):
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: int = 0
    vwap: float | None = None
    transactions: int = 0


class UsQuoteBundleResponse(BaseModel):
    symbol: str
    name_cn: str = ""
    asset_class: str = "EQUITY"
    price: float
    prev_close: float | None = None
    change: float | None = None
    pct_chg: float | None = None
    trade_date: str = ""
    bid: float | None = None
    ask: float | None = None
    volume: int = 0
    timestamp_et: str = ""
    updated_ts_ms: int = 0
    is_delayed: bool = True
    delay_minutes: int = 15
    source_mode: str = "starter_delayed"
    unavailable_reason: str | None = None
    session: str = ""
    bars: list[UsBarItem] = Field(default_factory=list)


class UsExpirationItem(BaseModel):
    expiration: str
    dte: int
    is_0dte: bool = False
    is_weekly: bool = False
    is_monthly: bool = False
    contract_count: int = 0
    cycle_type: str = "WEEKLY"


class UsExpirationsResponse(BaseModel):
    underlying: str
    expirations: list[UsExpirationItem] = Field(default_factory=list)


class UsOptionContractItem(BaseModel):
    occ_symbol: str
    underlying: str
    expiration: str
    contract_type: UsOptionType
    option_type: UsOptionType
    strike: float
    bid: float | None = None
    ask: float | None = None
    mid: float | None = None
    last: float | None = None
    volume: int | None = None
    open_interest: int | None = None
    quoted_at: str = ""
    traded_at: str = ""
    implied_volatility: float | None = None
    iv: float | None = None
    delta: float | None = None
    gamma: float | None = None
    theta: float | None = None
    vega: float | None = None
    break_even: float | None = None
    is_delayed: bool = True
    delay_minutes: int = 15


class UsOptionChainResponse(BaseModel):
    underlying: str
    expiration: str
    spot_price: float
    as_of: str = ""
    snapshot_id: str = ""
    trade_date: str = ""
    is_delayed: bool = True
    delay_minutes: int = 15
    source_mode: str = "starter_delayed"
    unavailable_reason: str | None = None
    calls: list[UsOptionContractItem] = Field(default_factory=list)
    puts: list[UsOptionContractItem] = Field(default_factory=list)
    contracts: list[UsOptionContractItem] = Field(default_factory=list)


class UsGexStrikeItem(BaseModel):
    strike: float
    call_gex: float = 0.0
    put_gex: float = 0.0
    net_gex: float = 0.0
    call_oi: int = 0
    put_oi: int = 0


class UsGexStructureResponse(BaseModel):
    as_of: str = ""
    snapshot_id: str = ""
    trade_date: str = ""
    contracts_count: int = 0
    known_interest: int = 0
    unknown_gamma: int = 0
    estimated_gamma: int = 0
    has_gex: bool = False
    has_walls: bool = False
    incomplete: list[str] = Field(default_factory=list)
    underlying: str
    expiration: str | None = None
    spot: float
    spot_price: float
    per_strike: list[UsGexStrikeItem] = Field(default_factory=list)
    total_net_gex: float = 0.0
    zero_gamma_flip: float | None = None
    call_wall: float | None = None
    put_wall: float | None = None
    max_pain: float | None = None
    total_call_oi: int = 0
    total_put_oi: int = 0
    is_delayed: bool = True
    delay_minutes: int = 15
    source_mode: str = "starter_delayed"
    unavailable_reason: str | None = None


class UsFlowEventItem(BaseModel):
    event_id: str
    ts: str
    underlying: str
    option_symbol: str
    occ_symbol: str
    option_type: UsOptionType
    strike: float
    expiration: str
    dte: int
    last_price: float | None = None
    bid: float | None = None
    ask: float | None = None
    size: int
    notional_usd: float
    volume: int | None = None
    open_interest: int | None = None
    vol_oi_ratio: float | None = None
    vol_gt_oi: bool
    iv: float | None = None
    side_sentiment: str
    aggressor: str
    flow_tag: str
    is_delayed: bool = True
    source_mode: str = "unverified"
    delay_minutes: int = 0
    observations: Literal["snapshot", "prints", "unknown"] = "unknown"
    reference: Literal["mid", "last", "trade", "unknown"] = "unknown"
    interval_start: str | None = None
    previous_volume: int | None = None
    reported_at: str | None = None
    min_size: int | None = None
    min_notional: float | None = None


class UsFlowListResponse(BaseModel):
    events: list[UsFlowEventItem] = Field(default_factory=list)
    is_delayed: bool = True
    delay_minutes: int = 15
    source_mode: str = "starter_delayed"
    unavailable_reason: str | None = None


class UsLabLegInput(BaseModel):
    model_config = {"allow_inf_nan": False}
    occ_symbol: str = Field(default="", max_length=32)
    option_symbol: str = Field(default="", max_length=32)
    underlying: str = Field(default="", max_length=16)
    option_type: str | None = None
    contract_type: str | None = None
    side: UsSide = "BUY"
    strike: float | None = Field(default=None, gt=0.0)
    expiration: str = ""
    quantity: int | None = Field(default=None, ge=1, le=10000)
    contracts: int | None = Field(default=None, ge=1, le=10000)
    entry_price: float | None = Field(default=None, ge=0.0)
    iv: float | None = Field(default=None, ge=0.0, le=5.0)
    dte: float | None = Field(default=None, ge=0.0)


class UsLabSimulateRequest(BaseModel):
    underlying: str = Field(..., min_length=1, max_length=16)
    spot_price: float | None = Field(default=None, gt=0.0)
    iv_shift: float = Field(default=0.0, ge=-2.0, le=2.0)
    dte_offset: float = Field(default=0.0, ge=0.0, le=3650.0)
    r: float = Field(default=0.045, ge=-0.1, le=0.5)
    legs: list[UsLabLegInput] = Field(..., min_length=1, max_length=32)

    @field_validator("spot_price", "iv_shift", "dte_offset", "r")
    @classmethod
    def _validate_finite(cls, v: float | None) -> float | None:
        return _ensure_finite(v)


class UsLabAggregateGreeks(BaseModel):
    net_delta: float = 0.0
    net_gamma: float = 0.0
    net_theta: float = 0.0
    net_vega: float = 0.0
    net_rho: float = 0.0


class UsLabSimulateResponse(BaseModel):
    mixed_expiry: bool = False
    note: str = ""
    inferred_iv: list[int] = Field(default_factory=list)
    modeled_premium: list[int] = Field(default_factory=list)
    spot_basis: str = "input"
    underlying: str
    spot_price: float
    spot_grid: list[float]
    expiration_payoff: list[float]
    t_plus_n_payoff: list[float]
    expiration_pnl: list[float]
    tn_pnl: list[float]
    breakevens: list[float]
    max_profit: float | None = None
    max_loss: float | None = None
    grid_max_profit: float
    grid_max_loss: float
    aggregate_greeks: UsLabAggregateGreeks
    net_entry_cost: float


class UsStrategyCreateRequest(BaseModel):
    underlying: str = Field(..., min_length=1, max_length=16)
    strategy_name: str = Field(..., min_length=1, max_length=64)
    strategy_type: str = Field(default="CUSTOM", max_length=32)
    legs: list[UsLabLegInput] = Field(default_factory=list)
    notes: str = Field(default="", max_length=512)


class UsStrategyItem(BaseModel):
    strategy_id: str
    user_id: str
    underlying: str
    strategy_name: str
    strategy_type: str
    legs: list[dict[str, Any]] = Field(default_factory=list)
    notes: str = ""
    created_at: str
    updated_at: str


class UsMonitorRuleCreateRequest(BaseModel):
    confirmed_plan: bool = Field(default=False, strict=True)
    symbol: str = Field(..., min_length=1, max_length=32)
    underlying_symbol: str = Field(default="", max_length=16)
    asset_class: UsOptionAssetClass = "OPTION"
    name: str = Field(default="", max_length=32)
    rule_type: UsRuleType
    threshold: float = Field(..., gt=0.0)
    note: str = Field(default="", max_length=256)
    meta_json: dict[str, Any] | str | None = None

    @field_validator("threshold")
    @classmethod
    def _validate_threshold(cls, v: float) -> float:
        res = _ensure_finite(v)
        assert res is not None and res > 0.0
        return res


class UsMonitorRulePatchRequest(BaseModel):
    confirmed_plan: bool | None = Field(default=None, strict=True)
    enabled: bool | None = None
    threshold: float | None = Field(default=None, gt=0.0)
    note: str | None = Field(default=None, max_length=256)


class UsMonitorRuleItem(BaseModel):
    confirmed_plan: bool = False
    rule_id: str
    user_id: str
    market: str = "US"
    asset_class: str = "OPTION"
    symbol: str
    underlying_symbol: str = ""
    name: str
    rule_type: str
    rule_label: str
    threshold: float
    note: str = ""
    meta_json: str = ""
    enabled: bool = True
    over_limit_paused: bool = False
    last_triggered_at: str | None = None
    created_at: str = ""


class UsCopilotAnalyzeRequest(BaseModel):
    underlying: str = Field(..., min_length=1, max_length=32)
    question: str = Field(default="分析当前期权链结构、GEX墙位与潜在波动风险", max_length=400)


class UsCopilotAnalyzeResponse(BaseModel):
    agent: str = "美股期权结构副驾驶"
    underlying: str
    engine_mode: str
    is_delayed: bool = True
    delay_minutes: int = 15
    analysis: str
    summary: str
    context: dict[str, Any] = Field(default_factory=dict)


class UsCopilotDraftRequest(BaseModel):
    underlying: str = Field(..., min_length=1, max_length=32)
    prompt: str = Field(..., min_length=1, max_length=400)
    max_loss_usd: float | None = Field(default=None, gt=0.0)


class OptionStrategyLegDraft(BaseModel):
    reference: str = ""
    occ_symbol: str
    option_symbol: str
    underlying: str
    option_type: UsOptionType
    side: UsSide
    strike: float = Field(gt=0.0)
    expiration: str
    dte: int = Field(ge=0)
    quantity: int = Field(ge=1)
    contracts: int = Field(ge=1)
    entry_price: float = Field(ge=0.0)
    ref_price: float = Field(ge=0.0)
    iv: float = Field(ge=0.0)


class OptionStrategyDraft(BaseModel):
    as_of: str = ""
    source_mode: str = "unverified"
    snapshot_id: str = ""
    draft_id: str
    underlying: str
    underlying_symbol: str
    spot_price: float = Field(gt=0.0)
    strategy_name: str
    strategy_type: str
    market_view: str
    max_loss_usd: float | None = None
    max_loss_estimate: float | None = None
    max_profit_usd: float | None = None
    breakevens: list[float] = Field(default_factory=list)
    rationale: str
    risk_warnings: list[str] = Field(default_factory=list)
    legs: list[OptionStrategyLegDraft] = Field(..., min_length=1)
    is_delayed: bool = True
    delay_minutes: int = 15
    engine_mode: str = "内置量化策略引擎"
