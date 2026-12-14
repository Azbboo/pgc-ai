"""Saved studies and reproducible results from the strategy lab."""

from pydantic import BaseModel

from .experiments import Study


class StudyStats(BaseModel):
    samples: int
    average: float | None
    positive: float | None
    worst: float | None


class StudySummary(StudyStats):
    waiting: int
    missing: int
    days: int


class StudyPick(BaseModel):
    symbol: str
    name: str | None
    price: float
    values: dict[str, float | None]
    status: str
    change: float | None
    until: str | None


class StudyDay(BaseModel):
    day: str
    scanned: int
    covered: int
    matched: int
    sortable: int
    picks: list[StudyPick]
    outcome: StudyStats


class StudyResult(BaseModel):
    rule: str
    study: Study
    summary: StudySummary
    days: list[StudyDay]
    missing_days: list[str]
    digest: str


class SavedStudy(BaseModel):
    experiment_id: str
    revision: int
    archived: bool
    label: str
    saved: str
    study: Study


class StudyDetail(SavedStudy):
    result: StudyResult


class RankingPreference(BaseModel):
    revision: int
    enabled: bool
    exclusions: list[str]
