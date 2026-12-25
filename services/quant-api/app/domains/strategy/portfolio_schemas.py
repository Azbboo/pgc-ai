"""Additive contracts for older callers that omit the entire risk view."""

from pydantic import BaseModel, ConfigDict, Field


class MarketRegime(BaseModel):
    trade_date: str = ""
    regime_label: str = ""
    size_style_label: str = ""
    emotion_zone_label: str = ""
    emotion_percentile: float = .5
    emo_pct_60d: float = .5
    emotion_multiplier: float = 1.
    mkt_trend: float = 0.
    above_cnt: int = 0
    size_rs_20d: float | None = None
    gross_cap: float = 0.
    track_weights: dict[str, float] = Field(default_factory=dict)
    strategy_tracks: dict[str, str] = Field(default_factory=dict)


class PortfolioPoint(BaseModel):
    trade_date: str = ""
    nav: float = 1.
    exposure: float = 0.
    gross_cap: float = 0.
    breaker_active: bool = False


class StrategyPortfolioSummary(BaseModel):
    strategy_ids: list[str] = Field(default_factory=list)
    name: str = ""
    total_return_pct: float = 0.
    max_drawdown_pct: float = 0.
    sharpe: float = 0.
    breaker_days: int = 0
    breaker_active: bool = False
    avg_exposure_pct: float = 0.
    equity_curve: list[PortfolioPoint] = Field(default_factory=list)


class StrategyHistoryItem(BaseModel):
    model_config = ConfigDict(extra="allow")
    version_id: str
    strategy_id: str
    trade_date: str
    symbol: str


class StrategyHistoryResponse(BaseModel):
    total: int
    items: list[StrategyHistoryItem]
    history_notice: str
    summary: dict[str, object] | None = None


class StrategyPerformanceResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    global_portfolio: StrategyPortfolioSummary | None = None
    shadow_portfolio: StrategyPortfolioSummary | None = None
