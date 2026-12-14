"""Sector close decisions, related sectors and the member's review history."""

from pydantic import BaseModel


class SectorPath(BaseModel):
    parent: str
    child: str
    tier: str
    stage: str


class SectorMention(BaseModel):
    event: int
    symbols: list[str]


class RelatedSector(BaseModel):
    level: str
    code: str
    name: str
    overlap: int
    total: int
    covered: int
    date: str | None
    source: str
    path: SectorPath | None
    inference: str
    examples: list[str]
    mentions: list[SectorMention]


class SectorEvent(BaseModel):
    title: str
    source: str
    url: str
    symbols: list[str]
    exact: bool
    published: str | None
    first_seen: str | None
    basis: str


class SectorLinks(BaseModel):
    level: str
    sector_code: str
    trade_date: str
    related: list[RelatedSector]
    events: list[SectorEvent]
    connection_counts: dict[str, int]
    connection_total: int
    examples: dict[str, str]


class SectorConnectionPage(SectorLinks):
    offset: int
    has_more: bool


class DirectionSummary(BaseModel):
    short: str
    trend: str
    flow: str
    conflict: str | None


class SectorCondition(BaseModel):
    condition: str
    state: str
    actual: str


class PhaseDecision(BaseModel):
    version: str
    early: list[SectorCondition]
    confirmed: list[SectorCondition]


class LeaderChange(BaseModel):
    symbol: str
    name: str
    change: str


class SectorAudit(SectorLinks, extra="allow"):
    # Preserve version-specific metrics from the immutable close snapshot.
    sector_name: str
    phase: str
    decision: PhaseDecision
    summary: DirectionSummary
    changes: list[LeaderChange]
    trend_count: int
    trend_changes: list[LeaderChange]
    trend_comparable: int
    prior_day: str | None
    prior_phase: str | None
    member_count: int
    rank_today: int
    resonance_score: float
    archived: bool
    published_at: str | None
    digest: str


class SectorCase(BaseModel):
    trade_date: str
    level: str
    sector_code: str
    revision: int
    outcome: str
    reason: str
    note: str
    snapshot: SectorAudit
    recorded_at: str


class SectorCaseReceipt(BaseModel):
    revision: int
