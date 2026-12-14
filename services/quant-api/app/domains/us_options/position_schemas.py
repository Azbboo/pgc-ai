"""Simulation positions. Personal executions use execution_inputs instead."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

UsSide = Literal["BUY", "SELL"]
UsOptionType = Literal["call", "put"]


class UsPositionLegInput(BaseModel):
    occ_symbol: str = Field(default="", max_length=32)
    option_symbol: str = Field(default="", max_length=32)
    underlying: str = Field(default="", max_length=16)
    option_type: str | None = None
    strike: float | None = Field(default=None, gt=0.0)
    expiration: str = ""
    side: UsSide = "BUY"
    quantity: int | None = Field(default=None, ge=1, le=10000)
    contracts: int | None = Field(default=None, ge=1, le=10000)
    entry_price: float = Field(..., ge=0.0)
    strategy_id: str | None = Field(default=None, max_length=36)
    strategy_group_id: str | None = Field(default=None, max_length=36)
    review_note: str = Field(default="", max_length=512)


class UsPositionCreateRequest(BaseModel):
    request_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    underlying: str = Field(..., min_length=1, max_length=16)
    strategy_id: str | None = Field(default=None, max_length=36)
    strategy_group_id: str | None = Field(default=None, max_length=36)
    occ_symbol: str = Field(default="", max_length=32)
    option_symbol: str = Field(default="", max_length=32)
    option_type: str | None = None
    strike: float | None = Field(default=None, gt=0.0)
    expiration: str = ""
    side: UsSide = "BUY"
    quantity: int | None = Field(default=None, ge=1, le=10000)
    contracts: int | None = Field(default=None, ge=1, le=10000)
    entry_price: float | None = Field(default=None, ge=0.0)
    review_note: str = Field(default="", max_length=512)
    legs: list[UsPositionLegInput] | None = Field(default=None, min_length=1, max_length=32)


class UsPositionCloseRequest(BaseModel):
    exit_price: float | None = Field(default=None, ge=0.0)
    close_price: float | None = Field(default=None, ge=0.0)
    review_note: str = Field(default="", max_length=512)


class UsPositionPatchRequest(BaseModel):
    review_note: str = Field(default="", max_length=512)


class UsPositionItem(BaseModel):
    position_id: str
    user_id: str
    strategy_group_id: str = ""
    strategy_id: str = ""
    underlying: str
    contract_symbol: str
    occ_symbol: str
    option_type: UsOptionType
    strike: float
    expiration: str
    side: UsSide
    contracts: int
    quantity: int
    entry_price: float
    close_price: float | None = None
    exit_price: float | None = None
    mark_price: float | None = None
    mark_stamp: str = ""
    mark_reason: str = ""
    reference_price: float | None = None
    mark_method: str = ""
    mark_delayed: bool = True
    unrealized_pnl: float | None = None
    realized_pnl: float | None = None
    delta: float | None = None
    gamma: float | None = None
    theta: float | None = None
    vega: float | None = None
    status: Literal["OPEN", "CLOSED"]
    opened_at: str
    closed_at: str | None = None
    entry_note: str = ""
    review_note: str = ""


class UsPortfolioGreeks(BaseModel):
    open_count: int = 0
    marked_count: int = 0
    greeks_count: int = 0
    complete: bool = False
    net_delta: float | None = None
    net_gamma: float | None = None
    net_theta: float | None = None
    net_vega: float | None = None
    total_unrealized_pnl: float | None = None


class UsPositionsCreateResponse(BaseModel):
    position_id: str | None = None
    position: UsPositionItem | None = None
    positions: list[UsPositionItem] = Field(default_factory=list)


class UsPositionsListResponse(BaseModel):
    positions: list[UsPositionItem] = Field(default_factory=list)
    portfolio_greeks: UsPortfolioGreeks
