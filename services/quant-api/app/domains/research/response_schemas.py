"""Research library, execution receipts and saved research reports."""

from typing import Any

from pydantic import BaseModel

from app.domains.strategy.experiments import Study
from app.domains.strategy.response_schemas import StudyResult, StudySummary

from .library import Ref
from .spec import Scope, Task


class MemoryEntry(BaseModel):
    key: str
    revision: int
    category: str
    symbol: str | None
    content: str
    evidence_kind: str
    enabled: bool
    confirmed_at: str | None
    recorded_at: str


class ImportSource(BaseModel):
    id: str
    title: str
    created_at: str | None
    symbol: str | None = None


class MaterialSummary(BaseModel):
    key: str
    revision: int
    archived: bool
    kind: str
    title: str
    symbol: str | None
    recorded_at: str
    preview: str
    source: str
    digest: str


class MaterialBar(BaseModel):
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    amount_yi: float | None


class MaterialChart(BaseModel):
    dates: list[str]
    bars: list[MaterialBar | None]


class MaterialDetail(MaterialSummary):
    body: str
    chart: MaterialChart | None
    source_id: str


class MethodSummary(BaseModel):
    key: str
    revision: int
    title: str
    active: bool
    source: Ref
    recorded_at: str
    study: Study
    digest: str
    summary: StudySummary


class MethodDetail(MethodSummary):
    result: StudyResult


class PlanChallenge(BaseModel):
    at: str
    day: str | None
    counter: list[str]
    gaps: list[str]
    failures: list[str]
    checks: list[str]


class EstimateSymbol(BaseModel):
    symbol: str
    name: str
    covered: bool


class EstimateExcerpt(BaseModel):
    title: str
    revision: int
    truncated: bool
    excerpt: str


class ReusableReport(BaseModel):
    key: str
    revision: int
    at: str


class ResearchEstimate(BaseModel):
    ticket: str
    first_at: str | None
    depth: str
    roles: list[str]
    provider: str
    priority: int
    cost: int
    maximum: int
    remaining: int | None
    issue: str | None
    hour_reset: str | None
    day_reset: str | None
    from_day: str | None
    day: str | None
    events: int
    cutoff: str
    symbols: list[EstimateSymbol]
    materials: list[EstimateExcerpt]
    memories: list[str]
    method: str | None
    issues: list[str]
    covered: int
    reuse: ReusableReport | None


class ResearchJob(BaseModel):
    key: str
    revision: int
    status: str
    issue: str | None
    proposal: Task
    finished: int
    spent: int
    cost: int
    scheduled_at: str
    expires_at: str
    updated_at: str
    created_at: str


class RecentJob(BaseModel):
    key: str
    symbols: list[str]
    question: str
    status: str
    finished: int
    at: str


class ResearchAction(BaseModel):
    proposal: Task | None = None
    revision: int
    action: str
    status: str
    issue: str | None
    at: str
    scheduled_at: str
    finished: int
    spent: int
    cost: int


class ResearchBill(BaseModel):
    provider: str
    status: str
    issue: str | None
    reserved: int
    settled: int
    created_at: str
    updated_at: str


class ResearchJobDetail(ResearchJob):
    actions: list[ResearchAction]
    bills: list[ResearchBill]


class RoleAnalysis(BaseModel):
    role: str
    title: str
    facts: list[str]
    checks: list[str]
    gaps: list[str]


class SignalComparison(BaseModel):
    symbol: str
    name: str | None
    topic: str
    opposed: bool
    first: str
    second: str


class ResearchAnalysis(BaseModel):
    summary: str
    coverage: int
    roles: list[RoleAnalysis]
    comparisons: list[SignalComparison]
    counter: list[str]
    gaps: list[str]
    frame: str
    questions: list[str]


class ReportSource(BaseModel):
    index: int
    source: str
    text: str
    when: str | None


class ReportInference(BaseModel):
    conclusion: str
    reasons: list[str]
    counter: list[str]
    missing: list[str]
    citations: list[int]
    sources: list[ReportSource]


class ReportMaterial(EstimateExcerpt):
    key: str
    source: str
    digest: str
    recorded_at: str
    symbol: str | None


class ReportEvidence(BaseModel, extra="allow"):
    # Dated snapshots also preserve the fields produced by each individual reader.
    symbols: list[str]
    day: str | None
    start: str | None
    until: str
    from_news: str
    quotes: list[dict[str, Any]]
    hits: list[str]
    market: dict[str, Any]
    peers: list[dict[str, Any]]
    events: list[dict[str, Any]]
    event_count: int
    issues: list[str]
    memories: list[MemoryEntry]
    materials: list[ReportMaterial]
    method: MethodSummary | None


class ResearchReport(BaseModel, extra="allow"):
    key: str
    revision: int
    cost: int
    provider: str
    captured_at: str
    recorded_at: str
    scope: Scope
    depth: str
    analysis: ResearchAnalysis
    evidence: ReportEvidence
    model: ReportInference | None
    digest: str
