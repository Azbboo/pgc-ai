"""Actual portfolio balances and US execution projections.

Member-entered decimal strings must not become floating point API values.
"""

from typing import Any

from pydantic import BaseModel


class Portfolio(BaseModel):
    market: str
    book_id: str
    account_name: str
    portfolio: str
    currency: str
    equity: str | None
    equity_day: str | None
    kind: str | None = None


class ExchangeQuote(BaseModel):
    kind: str
    cny_per_usd: str
    as_of: str
    source: str


class PortfolioCatalog(BaseModel):
    revision: int
    books: list[Portfolio]
    exchange: ExchangeQuote | None


class PortfolioItem(BaseModel):
    symbol: str
    name: str
    cost: float
    market_value: float | None
    as_of: str | None
    industry: str | None
    gap: str | None
    cost_pct: float | None
    equity_pct: float | None
    factor_day: str | None = None
    delayed: bool | None = None
    pending: bool | None = None


class PortfolioBalance(Portfolio):
    realized: float
    closing_count: int
    unrealized: float | None
    items: list[PortfolioItem]
    fees_missing: int
    active: bool
    cash_income: float | None = None
    cost: float
    open_count: int
    marked_count: int


class ConvertedBalance(BaseModel):
    cost: float
    realized: float
    equity: float | None


class CurrencyBalance(ConvertedBalance):
    currency: str
    cash_income: float | None
    closing_count: int
    fees_missing: int
    count: int
    open_count: int
    marked_count: int
    equity_day: str | None


class PortfolioSummary(PortfolioCatalog):
    books: list[PortfolioBalance]
    currencies: list[CurrencyBalance]
    converted: ConvertedBalance | None


class ExecutionAttribution(BaseModel):
    direction: float | None
    time: float | None
    volatility: float | None
    fees: float
    residual: float
    net: float
    gap: str


class ExecutionCash(BaseModel):
    leg: int
    quantity: str
    price: str
    fee: str
    iv_pct: str | None


class ExecutionExit(ExecutionCash):
    seq: int
    outcome: str
    at: str
    spot: str | None
    note: str
    pnl: ExecutionAttribution


class ExecutionLeg(ExecutionCash):
    side: str
    occ: str
    multiplier: int
    expiration: str | None
    strike: float | None
    option_type: str | None
    remaining: float
    exits: list[ExecutionExit]
    state: str
    mark: dict[str, Any] | None
    unrealized: float | None
    exposure: float | None
    cost: float


class ExecutionReview(BaseModel):
    seq: int
    kind: str
    group: int
    result: str
    event_impact: str
    note: str


class ExecutionGroup(BaseModel):
    group: int
    kind: str
    symbol: str
    at: str
    spot: str | None
    note: str
    strategy: str
    event: str
    legs: list[ExecutionLeg]
    reviews: list[ExecutionReview]
    realized: float
    state: str


class UsJournal(BaseModel):
    revision: int
    currency: str
    book_id: str
    groups: list[ExecutionGroup]
    realized: float
    cost: float
    open_count: int
    marked_count: int
    settlement_count: int
    unrealized: float | None
    gross_exposure: float | None
    receipt: str | None = None
    change: dict[str, Any] | None = None
    committed: bool | None = None
