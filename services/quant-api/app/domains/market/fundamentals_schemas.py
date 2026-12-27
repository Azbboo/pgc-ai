"""Typed OpenAPI schemas for stock fundamentals, chip/capital flow snapshots & deterministic risk checklist."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat

RiskItemStatus = Literal["pass", "warn", "danger", "unknown"]


class FundamentalsForecast(BaseModel):
    ann_date: str = ""
    type: str = ""
    p_change_min: FiniteFloat | None = None
    p_change_max: FiniteFloat | None = None
    summary: str = ""


class FundamentalsAnnouncement(BaseModel):
    date: str = ""
    title: str


class IntradayFlowPoint(BaseModel):
    time: str = ""
    price: FiniteFloat = 0.0
    main_net_wan: FiniteFloat = 0.0
    super_net_wan: FiniteFloat = 0.0


class AuctionTickPoint(BaseModel):
    time: str = ""
    price: FiniteFloat = 0.0
    m_price: FiniteFloat = 0.0
    auc_pct_chg: FiniteFloat = 0.0
    vol: int = 0
    auc_amt_wan: FiniteFloat = 0.0
    unmatched_vol: int = 0
    um_side: str = ""
    auc_to_pre_vol_pct: FiniteFloat = 0.0


class ChipHoldersSummary(BaseModel):
    as_of_date: str | None = None
    holder_num: int | None = None
    holder_num_chg_pct: FiniteFloat | None = None
    next_disclosure_date: str | None = None
    disclosure_days_left: int | None = None
    report_period: str | None = None
    source: str = "fundamental_snapshot"


class CapitalFlowDayPoint(BaseModel):
    trade_date: str
    main_net_yi: FiniteFloat | None = None
    super_large_net_yi: FiniteFloat | None = None
    large_net_yi: FiniteFloat | None = None
    main_net_pct: FiniteFloat | None = None
    northbound_hold_yi: FiniteFloat | None = None
    northbound_net_yi: FiniteFloat | None = None
    margin_balance_yi: FiniteFloat | None = None
    margin_net_buy_yi: FiniteFloat | None = None
    sanitized: bool = False


class CapitalFlow5dSummary(BaseModel):
    days: list[CapitalFlowDayPoint] = Field(default_factory=list)
    main_net_5d_yi: FiniteFloat | None = None
    margin_net_5d_yi: FiniteFloat | None = None
    northbound_chg_5d: FiniteFloat | None = None
    sanitized_days: int = 0
    trade_date_latest: str | None = None


class RiskCheckItem(BaseModel):
    key: str
    label: str
    status: RiskItemStatus
    value_text: str
    detail_text: str


class StockFundamentalsResponse(BaseModel):
    symbol: str
    trade_date: str
    as_of: str | None = None
    is_st: bool = False
    is_suspended: bool = False
    suspend_reason: str = ""
    up_limit_price: FiniteFloat | None = None
    down_limit_price: FiniteFloat | None = None
    pe_ttm: FiniteFloat | None = None
    pb: FiniteFloat | None = None
    roe: FiniteFloat | None = None
    rev_yoy: FiniteFloat | None = None
    net_profit_yoy: FiniteFloat | None = None
    latest_forecast: FundamentalsForecast | None = None
    recent_announcements: list[FundamentalsAnnouncement] = Field(default_factory=list)
    risk_alerts: list[str] = Field(default_factory=list)
    source: str = "offline"
    flow_5m: list[IntradayFlowPoint] = Field(default_factory=list)
    auction_ticks: list[AuctionTickPoint] = Field(default_factory=list)
    chip_holders: ChipHoldersSummary | None = None
    capital_flow_5d: CapitalFlow5dSummary | None = None
    risk_items: list[RiskCheckItem] = Field(default_factory=list)
    latest_turnover_yi: FiniteFloat | None = None
    latest_turnover_date: str | None = None
