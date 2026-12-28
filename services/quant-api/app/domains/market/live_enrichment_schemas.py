"""Typed Pydantic schemas for MeoZ Live Enrichment & Emotion Minute APIs (OpenAPI 3.1 strict)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

EnrichmentStatus = Literal["ok", "empty", "unavailable", "historical_unavailable"]
HolderTag = Literal["state", "institution", "individual", "other"]
ExRightsPhase = Literal["upcoming", "today", "past"]


class Top10FloatHolderItem(BaseModel):
    rank: int = Field(ge=1)
    holder_name: str
    holder_type: str | None = None
    nature: str | None = None
    hold_shares: float | None = None
    hold_ratio_pct: float | None = None
    change_shares: float | None = None
    change_label: str | None = None
    tag: HolderTag = "other"


class Top10HoldersSection(BaseModel):
    status: EnrichmentStatus = "unavailable"
    report_date: str | None = None
    announce_date: str | None = None
    total_ratio_pct: float | None = None
    items: list[Top10FloatHolderItem] = Field(default_factory=list)
    note: str | None = None


class InteractiveQaItem(BaseModel):
    qa_id: str
    question: str
    answer: str
    question_time: str | None = None
    answer_time: str | None = None
    event_date: str | None = None
    published_at: str | None = None
    revision_no: int | None = None
    version_ambiguous: bool = False


class InteractiveQaSection(BaseModel):
    status: EnrichmentStatus = "unavailable"
    items: list[InteractiveQaItem] = Field(default_factory=list)
    note: str | None = None


class StockExRightsItem(BaseModel):
    ex_date: str
    ann_date: str | None = None
    cash_div_per_10: float = 0.0
    bonus_per_10: float = 0.0
    transfer_per_10: float = 0.0
    rights_per_10: float = 0.0
    rights_price: float | None = None
    dr: float | None = None
    plan_summary: str
    days_from_ref: int | None = None
    phase: ExRightsPhase = "past"


class StockExRightsSection(BaseModel):
    status: EnrichmentStatus = "unavailable"
    items: list[StockExRightsItem] = Field(default_factory=list)
    note: str | None = None


class StockLiveEnrichmentResponse(BaseModel):
    symbol: str
    as_of: str | None = None
    is_historical: bool = False
    holders_status: EnrichmentStatus = "unavailable"
    qa_status: EnrichmentStatus = "unavailable"
    ex_rights_status: EnrichmentStatus = "unavailable"
    top10_holders: Top10HoldersSection
    interactive_qa: InteractiveQaSection
    ex_rights: StockExRightsSection


class ThemeHotLiveItem(BaseModel):
    rank: int = Field(ge=1)
    theme_symbol: str
    theme_name: str
    board_date: str | None = None
    updated_at: str | None = None
    heat_score: float | None = None
    pct_chg: float | None = None
    lead_stock_symbol: str | None = None
    lead_stock_name: str | None = None
    lead_stock_pct: float | None = None


class ThemeHotLiveResponse(BaseModel):
    as_of: str | None = None
    is_historical: bool = False
    status: EnrichmentStatus = "unavailable"
    data_date: str | None = None
    updated_at: str | None = None
    is_stale: bool = False
    age_seconds: int | None = None
    items: list[ThemeHotLiveItem] = Field(default_factory=list)
    note: str | None = None


class EmotionMinutePoint(BaseModel):
    time: str
    score: float | None = None
    up_count: int | None = None
    down_count: int | None = None
    zt_count: int | None = None
    dt_count: int | None = None


class EmotionMinuteResponse(BaseModel):
    trade_date: str
    points: list[EmotionMinutePoint] = Field(default_factory=list)
    count: int = 0
