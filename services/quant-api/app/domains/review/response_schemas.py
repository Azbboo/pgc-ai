"""Personal trade, comparison, archive and confirmed-plan responses."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.monitor.response_schemas import DisciplineCheck
from app.domains.research.response_schemas import PlanChallenge
from app.schemas import PositionSlot, TradeMirrorEntry

from .plan_versions import PlanTerms


class FocusWatchlistAiJudge(BaseModel):
    status: str
    run_id: str | None = None
    kind: str | None = None
    model_used: str | None = None
    note: str = ""
    stale: bool = False
    published_at: str | None = None
    observed_at: str | None = None
    cutoff_at: str | None = None
    model_invoked: bool
    empty_reason: Literal[
        "RISK_TIGHTENED", "MODEL_ALL_REJECTED", "RULE_EMPTY", "NOT_PUBLISHED", "UNAVAILABLE", "UNARCHIVED"
    ] | None
    candidate_count: int | None
    rejected_count: int | None
    as_of_cutoff_cn: str | None = None
    market_mainline_summary: str | None = None


class FocusQuotaPolicy(BaseModel):
    A: int
    B: int
    C: int
    stage_key: str
    index_regime: str
    ban_1b_resonance_today: bool
    note: str


class FocusWatchlistItem(BaseModel):
    symbol: str
    name: str
    code: str
    industry: str | None = None
    close: float | None = None
    pct_chg: float | None = None
    amount_yi: float | None = None
    tier: Literal["A", "B", "C"]
    badges: list[str]
    evidence: str
    watch_anchor: str
    risk_line: str
    mainline_tag: str | None = None
    ai_verdict: Literal["KEEP", "PROMOTE", "DEMOTE"] | None = None
    mainline_role: str | None = None
    catalyst_grade: str | None = None
    ai_reason: str | None = None
    invalidation: str | None = None


class FocusRejectedItem(BaseModel):
    symbol: str
    code: str
    name: str
    mainline_tag: str
    ai_reason: str
    ai_verdict: Literal["REJECT"]


class FocusRisk(BaseModel):
    symbol: str
    code: str
    name: str
    industry: str
    pct_chg: float | None
    close: float | None
    tags: list[str]
    reason: str
    risk_line: str


class FocusSummary(BaseModel):
    tier_a_count: int
    tier_b_count: int
    tier_c_count: int
    avoid_count: int
    emotion_stance: str
    quota_note: str | None = None


class ReviewFocusWatchlist(BaseModel):
    blocked_symbols: list[str]
    risk_status: Literal["READY", "UNAVAILABLE"]
    risk_version: Literal[2] | None = None
    hard_blocked_symbols: list[str] | None = None
    soft_warning_symbols: list[str] | None = None
    ai_judge: FocusWatchlistAiJudge | None = None
    quota_policy: FocusQuotaPolicy | None = None
    tier_a: list[FocusWatchlistItem]
    tier_b: list[FocusWatchlistItem]
    tier_c: list[FocusWatchlistItem]
    avoid_zone: list[FocusRisk]
    rejected_items: list[FocusRejectedItem] | None = None
    summary: FocusSummary


class FocusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    trade_date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    client_request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class FocusProgress(BaseModel):
    run_id: str
    trade_date: str
    kind: Literal["AUTO", "MANUAL", "REPLAY"]
    status: Literal["QUEUED", "RUNNING", "FAILED", "COMPLETED", "DEGRADED", "BUDGET_CAPPED"]
    offline_only: bool
    reused: bool
    picks_count: int | None
    cutoff_at: str
    published_at: str | None
    note: str
    result: ReviewFocusWatchlist | None = None


class ReviewSection(BaseModel):
    model_config = ConfigDict(extra="allow")


class MainlineTrendEvidence(ReviewSection):
    cum_5d_pct: float | None = None
    cum_10d_pct: float | None = None
    coverage_note: str = ""


class MainlineAnatomyItem(ReviewSection):
    main_net_yi: float | None = None
    trend_evidence: MainlineTrendEvidence | None = None


class ReviewMainlines(ReviewSection):
    mainlines: list[MainlineAnatomyItem]


class FlowThemeNode(MainlineTrendEvidence):
    main_net_yi: float | None = None


class FlowMap(ReviewSection):
    theme_nodes: list[FlowThemeNode]


class DiffusionBranch(FlowThemeNode):
    theme_symbol: str


class DiffusionLens(ReviewSection):
    parent_nodes: list[FlowThemeNode]
    branch_nodes: list[DiffusionBranch]


class DiffusionMap(DiffusionLens):
    lenses: dict[str, DiffusionLens] = Field(default_factory=dict)


class DragonTigerSection(ReviewSection):
    listed_stocks: list[dict[str, Any]]
    active_traders: list[dict[str, Any]]
    summary_stats: dict[str, int]


class PanoramicReview(BaseModel):
    model_config = ConfigDict(extra="allow")
    trade_date: str
    quote_date: str | None
    emotion_header: dict[str, Any]
    market_regime: dict[str, Any]
    mainline_and_height: ReviewMainlines
    capital_camps: dict[str, Any]
    focus_watchlist: ReviewFocusWatchlist
    dragon_tiger: DragonTigerSection
    flow_map: FlowMap
    diffusion_map: DiffusionMap
    broken_board_watch: list[dict[str, Any]]
    noodle_warnings: dict[str, Any]
    play_script: dict[str, Any]


class PlanReceipt(BaseModel):
    plan_id: str
    revision: int


class EntryReference(BaseModel):
    id: str
    version: str
    source: str


class PlanQuote(BaseModel):
    day: str
    price: float


class PlanCheck(BaseModel):
    results: list[str]
    memo: str
    quote: PlanQuote | None
    checked_at: str
    alert: dict[str, Any] | None = None


class PlanVersion(PlanReceipt, extra="allow"):
    # Retain original evidence when older generations carry different snapshot fields.
    action: str
    recorded_at: str
    terms: PlanTerms
    name: str
    version: str
    generation: int
    origin: dict[str, Any] | None
    note: dict[str, Any] | None
    entries: list[EntryReference] | None = None
    checks: dict[str, PlanCheck]
    challenge: PlanChallenge | None = None
    checked_scenario: int | None = None
    terms_at: str | None = None
    preparation: dict[str, Any] | None = None
    report: dict[str, Any] | None = None


class JournalPlan(EntryReference, extra="allow"):
    symbol: str
    name: str
    status: str
    goal: str
    low: float | None
    high: float | None
    stop: float | None
    target: float | None
    quote: PlanQuote | None = None
    book: PlanVersion | None = None
    saved_at: str | None = None
    recorded_at: str | None = None
    mode: str | None = None
    planned_pct: float | None = None
    selection: dict[str, Any] | None = None
    bound_to: str | None = None
    shared_entries: list[EntryReference] | None = None


class Holding(BaseModel):
    symbol: str
    name: str
    quantity: int
    cost: float
    average: float
    close: float | None
    valuation: float | None
    unrealized: float | None
    industry: str | None
    factor_day: str | None
    holding_seq: int | None = None
    book_ids: list[str]
    since: str
    brought_forward: bool


class FillDetails(BaseModel):
    symbol: str
    name: str
    at: str
    side: str
    price: str | float
    quantity: int
    fee: str | float | None
    reason: str


class JournalFill(FillDetails, extra="allow"):
    seq: int
    book_id: str | None = None
    price: float
    fee: float | None
    realized: float | None
    holding_seq: int
    position_after: int
    brought_forward: bool
    note: str
    discipline: str
    mistake: str
    lesson: str
    thesis: str
    success: bool
    plan: str | None = None
    plan_version: str | None = None
    plan_snapshot: dict[str, Any] | None = None
    batch: str | None = None
    source_row: int | None = None
    review_history: list[dict[str, Any]] | None = None


class DayReview(BaseModel, extra="allow"):
    day: str
    complete: bool
    unplanned: bool
    reason: str
    reflection: str
    tomorrow: str
    versions: list[dict[str, Any]]


class InventoryAdjustment(BaseModel, extra="allow"):
    seq: int
    kind: str
    category: str
    book_id: str
    name: str
    symbol: str
    at: str
    note: str
    amount: str | None = None
    quantity: int | None = None
    previous: int | None = None
    cost: float | None = None
    holding_seq: int | None = None


class DisciplineUnavailable(BaseModel):
    unavailable: bool


class TradeJournal(BaseModel):
    account: str
    book_id: str | None
    revision: int
    as_of: str | None
    positions: list[Holding]
    plans: list[JournalPlan]
    fills: list[JournalFill]
    adjustments: list[InventoryAdjustment]
    daily: dict[str, DayReview]
    cash_income: float
    cost: float
    realized: float
    unrealized: float | None
    fees_missing: int
    discipline_check: DisciplineCheck | DisciplineUnavailable | None = None


class ImportLine(BaseModel):
    row: int
    skipped: bool
    issues: list[str]
    fill: FillDetails | None


class ImportTotals(BaseModel):
    count: int
    positions: int
    cost: float
    realized: float
    missing: int


class JournalImport(BaseModel):
    lines: list[ImportLine]
    before: ImportTotals
    after: ImportTotals | None
    problem: str
    receipt: str
    count: int
    committed: bool
    batch: str | None = None
    journal: TradeJournal | None = None


class ProjectedHolding(BaseModel):
    quantity: int
    cost: float
    realized: float
    cash_income: float


class InventoryReconciliation(BaseModel):
    item: InventoryAdjustment
    before: ProjectedHolding
    after: ProjectedHolding
    committed: bool
    receipt: str | None = None
    journal: TradeJournal | None = None


class CostShare(BaseModel):
    symbols: list[str]
    cost_pct: float | None


class SharedSector(CostShare):
    name: str


class HoldingNews(CostShare):
    title: str
    source: str
    url: str | None
    at: str
    seen: str


class HoldingOverlap(BaseModel):
    as_of: str | None
    coverage: float | None
    unmatched: list[str]
    overlaps: list[SharedSector]
    events: list[HoldingNews]
    through: str


class PriorClose(BaseModel):
    day: str
    close: float | None


class AlternativeClose(PriorClose):
    issue: str | None
    benchmark: float | None


class CycleMark(BaseModel):
    day: str
    value: float


class CycleMarks(BaseModel):
    observations: int
    missing: int
    unknown_fees: int
    high: CycleMark | None
    low: CycleMark | None


class ExecutionComparison(BaseModel):
    symbol: str
    through: str | None
    previous: PriorClose | None
    alternatives: list[AlternativeClose]
    cycle: CycleMarks


class ArchiveStats(BaseModel):
    count: int
    win_rate: float
    avg_pnl: float
    cum_return: float


class ReviewChart(BaseModel):
    labels: list[str]
    curve_a_pct: list[float]
    curve_b_pct: list[float]


class ArchiveAnalytics(BaseModel):
    type_a: ArchiveStats
    type_b: ArchiveStats
    scissor_chart: ReviewChart


class RiskBookView(BaseModel):
    user_id: str
    sop_regime: str
    sop_theme: str
    sop_picks: list[str]
    slots: list[PositionSlot]
    trade_logs: list[TradeMirrorEntry]
    analytics: ArchiveAnalytics
    updated_at: str
    revision: int
