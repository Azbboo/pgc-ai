"""Read models for personal monitoring. Saved rule payloads vary by market."""

from pydantic import BaseModel

from app.domains.cross_market.schemas import USSectorTrend

from .preferences import AlertSettings


class RulePlan(BaseModel, extra="allow"):
    plan_id: str
    plan_version: str
    field: str
    scenario: str


class PriceRule(BaseModel):
    rule_id: str
    symbol: str
    name: str
    rule_type: str
    rule_label: str
    threshold: float
    note: str
    enabled: bool
    over_limit_paused: bool
    plan_link: RulePlan | None
    plan_stale: bool
    quote_day: str | None
    synced_at: str | None
    live_price: float | None
    live_pct: float | None
    live_vol: float | None
    dist_pct: float | None
    last_triggered_at: str | None


class WatchedStock(BaseModel, extra="allow"):
    symbol: str
    code: str
    name: str
    group_name: str
    price: float | None = None
    chg: float | None = None


class PairWatchlist(BaseModel):
    groups: list[str]
    items: list[WatchedStock]


class PricePairResult(BaseModel):
    created: int
    rules: list[PriceRule]
    watchlist: PairWatchlist | None


class RuleSnapshot(BaseModel, extra="allow"):
    symbol: str
    rule_type: str
    threshold: float
    name: str | None = None
    key: str | None = None
    rule_id: str | None = None
    rule_label: str | None = None
    confirmed_plan: bool | None = None
    activation: str | None = None
    underlying_symbol: str | None = None
    plan: bool | None = None


class CheckedRule(RuleSnapshot):
    seen: int
    checks: str
    latest: str | None
    issue: str | None = None
    delayed: bool | None = None
    changed: bool | None = None
    first_gap: str | None = None


class WatchCoverage(BaseModel, extra="allow"):
    rules: list[CheckedRule]
    intervals: list[list[int]]
    expected: int
    limited: bool
    scope: str | None = None
    legacy: bool | None = None
    days: int | None = None
    minutes: int | None = None
    unconfirmed_calendar: bool | None = None
    additional: int | None = None


class AlertPolicy(BaseModel, extra="allow"):
    revision: int
    settings: AlertSettings
    market: str
    quiet_until: str | None
    away_from: str | None
    away_until: str | None
    away_rules: list[RuleSnapshot] | None = None
    away_coverage: WatchCoverage | None = None


class AlertItem(BaseModel, extra="allow"):
    # Rule, research and discipline alerts carry different source-specific facts.
    id: str
    symbol: str
    priority: int
    rule_type: str
    source: str | None = None
    name: str | None = None
    message: str | None = None
    first_at: str
    last_at: str
    hits: int
    read: bool
    snooze_until: str | None
    snoozed: bool
    feedback: str | None


class AlertInbox(BaseModel):
    policy: AlertPolicy
    unread: int
    as_of: str
    coverage: WatchCoverage | None = None
    away_total: int | None = None
    away_counts: dict[str, int] | None = None
    items: list[AlertItem] | None = None
    cursor: str | None = None


class AbsenceWindow(BaseModel):
    revision: int
    start: str
    end: str | None
    size: int | None


class AbsencePage(BaseModel):
    items: list[AbsenceWindow]
    before: int | None


class AbsenceDetail(BaseModel):
    revision: int
    start: str
    end: str | None
    coverage: WatchCoverage | None
    away_total: int
    away_counts: dict[str, int] | None = None
    items: list[AlertItem]
    cursor: str | None


class AlertReceipt(BaseModel):
    affected: int


class DisciplineFinding(BaseModel):
    name: str
    rule_type: str
    priority: int
    message: str
    subject: str
    symbol: str
    threshold: int | None = None
    book_id: str | None = None


class NewDisciplineAlert(DisciplineFinding, extra="allow"):
    source: str
    event_id: str
    observed_at: str
    interrupt: bool
    desktop: bool
    sound: bool


class DisciplineCheck(BaseModel):
    findings: list[DisciplineFinding]
    new: list[NewDisciplineAlert]


class DiscoveryItem(BaseModel, extra="allow"):
    id: str
    kind: str
    title: str
    basis: str
    caution: str
    source: str
    day: str
    sector: str | None
    direction: int | None = None
    url: str | None = None
    published: str | None = None
    repeats: int | None = None
    symbols: list[str]
    matched: list[str]
    revision: int
    receipt: str


class DiscoveryReview(BaseModel):
    day: str
    text: str
    confirmed: bool


class SavedDiscovery(DiscoveryItem):
    choice: str
    comment: str
    saved: str
    observation: DiscoveryReview | None


class OvernightDiscoveries(BaseModel):
    us_sector_trends: list[USSectorTrend] = []
    start: str | None
    end: str | None
    items: list[DiscoveryItem]


class DiscoveryFeed(BaseModel):
    as_of: str
    day: str | None
    limit: int
    items: list[DiscoveryItem]
    archive: list[SavedDiscovery]
    overnight: OvernightDiscoveries


class DiscoveryReceipt(BaseModel):
    revision: int


class NightHolding(BaseModel):
    symbol: str
    occ: str
    expiry: str | None
    book_id: str
    pending: bool
    outside: bool
    side: str


class NightWatch(WatchCoverage):
    as_of: str
    session: str
    trading: bool
    open: str | None
    close: str | None
    dst: bool
    scope: str
    current_count: int
    changed: bool
    holdings: list[NightHolding]
