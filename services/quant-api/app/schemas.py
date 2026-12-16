"""Pydantic v2 API Contract Schemas aligned with OpenAPI v2.0."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class IntradayFreshnessStatus(BaseModel):
    status: Literal["live", "stale", "closed"]
    is_trading_session: bool
    last_snapshot_at: str | None = None
    stale_seconds: int | None = None
    source: str = ""


class HealthResponse(BaseModel):
    status: str = "ok"
    window_mode: str = "rolling_20_trading_days"
    latest_trade_date: str
    trading_days_count: int
    meoz_configured: bool
    data_source: str
    intraday_freshness: IntradayFreshnessStatus | None = None


class RollingDayPulse(BaseModel):
    d: str
    iso: str
    missingFields: list[str] = Field(default_factory=list)
    shClose: float
    zt: int
    dt: int
    ceil: int
    seal: float
    consecTotal: int
    promRate: float
    temp: int
    amt: str
    amtYi: float
    shChg: str
    cyChg: str
    kcChg: str
    shPct: float
    cyPct: float
    kcPct: float
    regime: str


class DailyBar(BaseModel):
    iso: str
    o: float
    h: float
    l: float  # noqa: E741
    c: float
    prev: float
    pctChg: float
    turnoverYi: float
    vMult: float
    ma5: float
    ma10: float
    ma20: float
    bollU: float
    bollL: float
    dev10d: float = 0.0
    dev30d: float = 0.0
    consecBoards: int = 0


class PullbackCheckItem(BaseModel):
    ok: bool
    txt: str


class DriverSplit(BaseModel):
    fund: int
    pos: int
    meta: int
    metaNote: str


class CuratedStock(BaseModel):
    code: str
    name: str
    poolRole: Literal["PICK", "REJECT", "WATCH_META"]
    lenses: list[str]
    themeName: str
    niche: str
    drvTag: str
    drvClass: str
    price: float
    chg: float
    volMult: float
    turnoverRate: float = 0.0
    trig: float
    stop: float
    target: float
    refCost: float = 0.0
    strikeZone: list[float]
    dev10d: int
    dev30d: int = 0
    devNote: str
    pbChecks: list[PullbackCheckItem]
    drvSplit: DriverSplit
    whyPick: str
    playNote: str
    intradayNote: str = ""
    srcUrl: str = ""
    posteriorPct: float | None = None
    latestPrice: float | None = None


class FunnelCounts(BaseModel):
    total_ashare: int
    mild_vol_recall: int
    mainline_protected: int
    curated_cores: int


class StockPoolResponse(BaseModel):
    trade_date: str
    funnel_counts: FunnelCounts
    stocks: list[CuratedStock]
    rejected_audit: list[CuratedStock]


class IntradayBarPoint(BaseModel):
    time: str
    price: float
    vwap: float
    volRatio: float
    pct: float


class StockChartResponse(BaseModel):
    symbol: str
    name: str
    trade_date: str
    prev_close: float
    daily_bars: list[DailyBar]
    intraday_bars: list[IntradayBarPoint]
    intraday_points: list[float]
    intraday_caption: str
    vbp_bins: list[dict[str, float]]


class AuctionJudgeRequest(BaseModel):
    high_leader_open: Literal["mid", "strong", "nuke"]
    core_undertake: Literal["mid", "strong", "nuke"]
    est_turnover: Literal["mid", "strong", "nuke"]


class AuctionJudgeResponse(BaseModel):
    matched_scenario: Literal["base", "bull", "bear"]
    scenario_title: str
    max_position_pct: int
    directive: str
    action_checklist: list[str]


class OddsCalcRequest(BaseModel):
    current_price: float = Field(..., gt=0)
    trig_price: float = Field(..., gt=0)
    stop_price: float = Field(..., gt=0)
    target_price: float = Field(..., gt=0)
    risk_budget_pct: float = Field(default=1.5, ge=0.5, le=5.0)


class PositionSlot(BaseModel):
    slot_idx: int = Field(..., ge=0, le=4)
    symbol: str = ""
    name: str = ""
    theme: str = ""
    trig: float = 0.0
    stop: float = 0.0
    target: float = 0.0
    planned_pct: float = 0.0
    note: str = ""
    status: str = "EMPTY"
    locked_at: str | None = None
    # Server-enriched quotes include the market day, never the moment the user opened the page.
    quote_day: str | None = None
    live_price: float | None = None
    live_chg_pct: float | None = None
    dist_to_trig_pct: float | None = None
    dist_to_stop_pct: float | None = None
    dist_to_target_pct: float | None = None
    track_signal: str | None = None  # EMPTY | WAITING | IN_STRIKE | TARGET_HIT | STOP_BREACHED


class TradeMirrorEntry(BaseModel):
    id: str
    trade_date: str
    symbol: str
    name: str
    mode: Literal["A_CORE_PULLBACK", "B_CHASE_LAGGARD"]
    entry_price: float
    exit_price: float
    pnl_pct: float
    note: str = ""


class RiskBookPayload(BaseModel):
    revision: int | None = Field(default=None, ge=0)
    sop_regime: str = ""
    sop_theme: str = ""
    sop_picks: list[str] = Field(default_factory=list)
    slots: list[PositionSlot] = Field(default_factory=list)
    trade_logs: list[TradeMirrorEntry] = Field(default_factory=list)


class ConvertSlotToLogRequest(BaseModel):
    expected_symbol: str | None = Field(default=None, max_length=16)
    expected_locked_at: str | None = Field(default=None, max_length=64)
    mode: Literal["A_CORE_PULLBACK", "B_CHASE_LAGGARD"] = "A_CORE_PULLBACK"
    entry_price: float = Field(..., gt=0)
    exit_price: float = Field(..., gt=0)
    note: str = ""
    clear_slot: bool = True


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=32)
    invite_code: str | None = Field(default=None, max_length=64)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class SnapshotImportRequest(BaseModel):
    market_pulse_daily: list[dict[str, Any]] = Field(default_factory=list)
    sector_anomalies: list[dict[str, Any]] = Field(default_factory=list)
    intraday_vwap_bars: list[dict[str, Any]] = Field(default_factory=list)
