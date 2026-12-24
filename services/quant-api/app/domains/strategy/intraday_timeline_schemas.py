"""Typed timeline, aggregate metrics and compact traces attached to arena picks."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.domains.cross_market.schemas import StrategyClusterItem
from app.domains.strategy.portfolio_schemas import MarketRegime

TimelineStatus = Literal["ACTIVE", "LIMIT_UP", "FADED"]
TimelineFilter = Literal["ALL", "ACTIVE", "LIMIT_UP", "FADED"]
TimelineSort = Literal["latest_first", "earliest_first", "after_pct", "peak_pct"]
SegmentKey = Literal["AUCTION_0925", "MORNING_EARLY", "MORNING_LATE", "AFTERNOON_MAIN", "TAIL_CLOSE"]


class StrategyTrailEntry(BaseModel):
    strategy_id: str
    short_name: str
    first_seen_at: str
    first_price: float
    first_pct_chg: float
    status: TimelineStatus
    score: float


class TimelineEvent(BaseModel):
    type: Literal["FIRST_HIT", "REENTRY", "LIMIT_UP", "FADED"]
    at: str
    price: float
    pct_chg: float


class IntradayTrace(BaseModel):
    first_seen_at: str
    first_price: float
    first_pct_chg: float
    after_trigger_pct: float | None
    max_gain_after_pct: float | None
    peak_at: str
    max_drawdown_after_pct: float | None
    hit_count: int
    streak_count: int
    reentry_count: int
    status: TimelineStatus
    exited_at: str
    strategy_trail: list[StrategyTrailEntry]


class StrategyTimelineItem(IntradayTrace):
    trade_date: str
    strategy_id: str
    strategy_track: str
    symbol: str
    code: str
    name: str
    industry: str
    segment_key: SegmentKey
    first_score: float
    first_grade: str
    first_signal_tag: str
    first_reason: str
    last_seen_at: str
    last_active_at: str
    latest_price: float
    latest_pct_chg: float
    peak_price_after: float
    trough_price_after: float
    trough_at: str
    max_score: float
    close_price: float | None
    close_pct_chg: float | None
    close_after_trigger_pct: float | None
    t1_close_price: float | None
    t1_after_trigger_pct: float | None
    events: list[TimelineEvent]
    updated_at: str


class TimelineSegment(BaseModel):
    key: SegmentKey
    label: str
    count: int


class TimelineSummary(BaseModel):
    total_count: int
    active_count: int
    limit_up_count: int
    faded_count: int
    flash_count: int
    positive_after_count: int
    win_rate_after_pct: float
    avg_after_pct: float
    avg_peak_pct: float
    limit_up_rate_pct: float


class TimelineSectorScope(BaseModel):
    sector_code: str
    sector_name: str
    level: str
    member_count: int
    strategy_matched_count: int
    total_returned: int


class StrategyTimelineResponse(BaseModel):
    trade_date: str
    strategy_id: str
    has_timeline_data: bool
    empty_reason: str
    updated_at: str
    sector_scope: TimelineSectorScope | None
    summary: TimelineSummary
    segments: list[TimelineSegment]
    items: list[StrategyTimelineItem]


class IntradayTimelineMeta(BaseModel):
    has_data: bool
    total_triggered: int
    active_count: int
    limit_up_count: int
    faded_count: int
    updated_at: str


class ArenaTimelinePick(BaseModel):
    model_config = ConfigDict(extra="allow")

    symbol: str
    intraday_trace: IntradayTrace | None = None


class StrategyArenaResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    trade_date: str
    items: list[ArenaTimelinePick]
    intraday_faded_items: list[StrategyTimelineItem]
    intraday_timeline_meta: IntradayTimelineMeta
    strategy_clusters: list[StrategyClusterItem] = []
    market_regime: MarketRegime | None = None
