"""Protocol-agnostic US Market & Options Adapter Contracts (ADR-002 Decision 3)."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from typing import Literal

from pydantic import BaseModel, Field

SourceMode = Literal["starter_delayed", "advanced_live", "historical", "unavailable"]


class UsQuoteSnapshot(BaseModel):
    symbol: str
    price: float
    prev_close: float = 0.0
    change: float = 0.0
    pct_chg: float = 0.0
    bid: float | None = None
    ask: float | None = None
    volume: int = 0
    timestamp_et: str = ""
    historical: bool = False
    updated_ts_ms: int = 0
    is_delayed: bool = True
    delay_minutes: int = 15
    source_mode: SourceMode = "starter_delayed"
    session: str = ""


class UsBar(BaseModel):
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: int = 0
    vwap: float | None = None
    transactions: int = 0


class UsExpirationMeta(BaseModel):
    expiration: str
    dte: int
    is_0dte: bool = False
    is_weekly: bool = False
    is_monthly: bool = False
    contract_count: int = 0


class UsOptionContract(BaseModel):
    occ_symbol: str
    underlying: str
    expiration: str
    contract_type: Literal["call", "put"]
    strike: float
    bid: float = 0.0
    ask: float = 0.0
    mid: float = 0.0
    last: float = 0.0
    volume: int = 0
    open_interest: int = 0
    missing_fields: list[str] = Field(default_factory=list)
    quoted_at: str = ""
    traded_at: str = ""
    implied_volatility: float | None = None
    delta: float | None = None
    gamma: float | None = None
    theta: float | None = None
    vega: float | None = None
    break_even: float | None = None
    is_delayed: bool = True
    delay_minutes: int = 15


class UsOptionChainSnapshot(BaseModel):
    underlying: str
    expiration: str
    spot_price: float = 0.0
    as_of: str = ""
    trade_date: str = ""
    is_delayed: bool = True
    delay_minutes: int = 15
    source_mode: SourceMode = "starter_delayed"
    calls: list[UsOptionContract] = Field(default_factory=list)
    puts: list[UsOptionContract] = Field(default_factory=list)


class UsLiveEvent(BaseModel):
    event_type: Literal["quote", "option_trade", "option_quote"]
    symbol: str
    underlying: str
    price: float
    size: int = 0
    bid: float | None = None
    ask: float | None = None
    exchange: int | None = None
    conditions: list[int] = Field(default_factory=list)
    timestamp_ms: int = 0
    is_delayed: bool = False
    delay_minutes: int = 0
    source_mode: SourceMode = "advanced_live"


class USMarketAdapter(ABC):
    """Abstract interface decoupling US option quant engines & routes from data vendors."""

    @abstractmethod
    def get_underlying_quote(self, symbol: str) -> UsQuoteSnapshot:
        raise NotImplementedError

    @abstractmethod
    def get_underlying_bars(self, symbol: str, period: str = "day", limit: int = 120) -> list[UsBar]:
        raise NotImplementedError

    @abstractmethod
    def get_option_expirations(self, underlying: str) -> list[UsExpirationMeta]:
        raise NotImplementedError

    @abstractmethod
    def get_option_chain(self, underlying: str, expiration: str) -> UsOptionChainSnapshot:
        raise NotImplementedError

    @abstractmethod
    def stream_live_events(
        self,
        symbols: Sequence[str],
        *,
        stop_event: asyncio.Event | None = None,
    ) -> AsyncIterator[UsLiveEvent]:
        raise NotImplementedError
