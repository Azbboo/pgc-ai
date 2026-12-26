"""Member actions and opt-in profile history."""

from typing import Literal

from pydantic import BaseModel


class StockObservation(BaseModel, extra="allow"):
    ok: bool
    action: str
    symbol: str
    existing: bool
    group_name: str | None = None
    retained: bool | None = None
    plan_status: str | None = None
    planned_pct: int | float | None = None


class HiddenPick(BaseModel):
    pick_id: str
    symbol: str
    name: str | None
    trade_date: str


class AdvisorPreferences(BaseModel):
    capital_tier: str
    primary_style: str
    preferred_style: str
    max_single_pos_pct: float
    max_drawdown_alert_pct: float
    enable_intraday_sentinel: bool
    enable_auction_check: bool
    auto_sync_enabled: bool
    sync_watchlist: bool
    sync_research_pool: bool
    sync_review_plan: bool
    watchlist_retention_days: int


class AdvisorProfileRevision(BaseModel):
    revision: int
    at: str
    before: AdvisorPreferences
    after: AdvisorPreferences
    authorized_at: str | None


class PickSetup(BaseModel, extra="allow"):
    setup_type: Literal["TREND_BREAKOUT", "PULLBACK_DIP", "BOARD_RELAY"]
    setup_label: Literal["趋势首动", "分歧低吸", "前排接力"]
    setup_reason: str
    early_setup_type: Literal["EARLY_LURK", "WAVE2_REIGNITE"] | None = None
    early_setup_label: Literal["初动潜伏", "二波重启"] | None = None


class PickElements(BaseModel):
    core_catalyst: str
    structure_entry: str
    capital_verify: str
    fatal_counterpoint: str


class PickFacts(PickSetup):
    four_elements: PickElements | None = None
    candidate_sources: list[str]
    boards: int | None = None
    pct_chg: float | None = None
    price: float | None = None
    had_recent_zt_5d: bool | None = None
    had_surge_5d: bool | None = None
    pullback_candidate: bool | None = None
    resonance_sector: str | None = None


class AgentPick(PickSetup):
    pick_id: str
    run_id: str
    trade_date: str
    symbol: str
    name: str
    industry: str
    style_mode: str
    conviction_summary: str
    auto_sync_eligible: bool
    grade: str
    composite_score: float
    quant_score: float
    quant_facts: PickFacts
    strike_low: float
    strike_high: float
    stop_price: float
    target_price: float
    rr_ratio: float


class ReviewPick(AgentPick):
    synced: bool


class ReviewPicks(BaseModel):
    trade_date: str
    items: list[ReviewPick]


class BriefingPicks(BaseModel, extra="allow"):
    picks: list[AgentPick]


class AgentVerdict(BaseModel, extra="allow"):
    symbol: str
    has_verdict: bool
    pick: AgentPick | None = None
