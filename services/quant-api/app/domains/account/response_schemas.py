"""Private research, cross-market observations and workspace projections."""

from datetime import date
from typing import Any

from pydantic import BaseModel

from .theses import NoteDraft
from .workspace_profiles import DomesticLayout, OverseasLayout


class SignupBenefit(BaseModel):
    days: int
    name: str


class ResearchEvent(BaseModel, extra="allow"):
    id: str
    kind: str
    origin: str
    symbol: str
    title: str
    source: str
    first_seen: str
    released_at: str | None
    url: str | None
    day: str | None


class EventTimeline(BaseModel):
    symbol: str
    until: str
    events: list[ResearchEvent]
    truncated: bool


class NoteVersion(BaseModel):
    revision: int
    state: str
    reason: str
    recorded_at: str
    draft: NoteDraft
    sources: list[ResearchEvent]


class NoteCheckAttempt(BaseModel):
    checked_at: str
    as_of: date | None
    issue: str | None


class NoteTracking(BaseModel):
    active: bool
    status: str | None
    as_of: date | None
    evidence: str


class NoteShare(BaseModel):
    title: str | None
    summary: str | None


class SharedNote(NoteShare):
    id: str
    shared_at: str
    mine: bool


class PrivateNote(BaseModel):
    id: str
    symbol: str
    current_name: str | None
    revision: int
    state: str
    updated_at: str
    created_at: str
    title: str
    thesis: str
    opposing: str
    counter: str
    evidence: str
    references: list[str]
    sources: list[ResearchEvent]
    deadline: date | None
    horizon: str
    history_count: int
    last_attempt: NoteCheckAttempt | None
    shared: NoteShare | None
    share_id: str | None
    share_members: list[str]
    tracking: NoteTracking | None


class ResearchNotebook(BaseModel):
    notes: list[PrivateNote]
    shared: list[SharedNote]


class UpdateReceipt(BaseModel):
    affected: int


class LayoutVersion(BaseModel):
    profile_id: str
    revision: int
    label: str
    market: str
    device: str
    layout: DomesticLayout | OverseasLayout
    action: str
    saved: str


class RevisionReceipt(BaseModel):
    revision: int


class InventoryItem(BaseModel):
    name: str
    count: int


class WorkspaceInventory(BaseModel):
    key: str
    label: str
    items: list[InventoryItem]


class WorkspaceExport(BaseModel):
    version: int
    generated_at: str
    count: int
    # Category and table labels are localized. Rows retain the original archive format.
    data: dict[str, dict[str, list[dict[str, Any]]]]


class MarketStudyReceipt(RevisionReceipt):
    study_id: str


class StudyOrigin(BaseModel, extra="allow"):
    kind: str
    us: str
    cn: str
    name: str
    caption: str
    at: str
    url: str
    accession: str
    direction: str
    thesis: str
    risk: str
    propagation: str
    issuer: dict[str, Any]
    relation: dict[str, Any] | None
    filing: dict[str, Any] | None = None


class StudyObservation(BaseModel):
    cn: dict[str, Any] | None
    us: dict[str, Any] | None


class StudyAction(BaseModel):
    revision: int
    action: str
    recorded_at: str
    data: dict[str, Any]


class MarketStudyItem(MarketStudyReceipt):
    archived: bool
    original: StudyOrigin
    saved: str
    trail: list[StudyAction]
    observation: StudyObservation


class MarketStudyPage(BaseModel):
    rows: list[MarketStudyItem]
    more: bool
    offset: int
    as_of: str
