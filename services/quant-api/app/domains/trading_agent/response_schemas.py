"""Member actions and opt-in profile history."""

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
