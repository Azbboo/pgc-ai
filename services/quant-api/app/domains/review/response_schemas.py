"""Personal trade, comparison, archive and confirmed-plan responses."""

from typing import Any

from pydantic import BaseModel, ConfigDict

from app.domains.monitor.response_schemas import DisciplineCheck
from app.domains.research.response_schemas import PlanChallenge
from app.schemas import PositionSlot, TradeMirrorEntry

from .plan_versions import PlanTerms


class ReviewFocusWatchlist(BaseModel):
    model_config = ConfigDict(extra="allow")
    blocked_symbols: list[str]
    tier_a: list[dict[str, Any]]
    tier_b: list[dict[str, Any]]
    tier_c: list[dict[str, Any]]
    avoid_zone: list[dict[str, Any]]
    summary: dict[str, Any]


class PanoramicReview(BaseModel):
    model_config = ConfigDict(extra="allow")
    trade_date: str
    quote_date: str | None
    emotion_header: dict[str, Any]
    mainline_and_height: dict[str, Any]
    capital_camps: dict[str, Any]
    focus_watchlist: ReviewFocusWatchlist
    dragon_tiger: dict[str, Any]
    flow_map: dict[str, Any]
    diffusion_map: dict[str, Any]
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
