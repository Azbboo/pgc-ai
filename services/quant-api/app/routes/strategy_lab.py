"""User-initiated local scans, immutable research versions, and scoped preferences."""

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from app.auth.owner import Owner
from app.domains.strategy import experiments, notebook, signal_review
from app.domains.strategy import response_schemas as responses
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/lab")
Db = Annotated[DuckDBClient, Depends(get_db)]


@router.get("/signals")
def signal_outcomes(
    db: Db,
    day: date,
    horizon: int = 1,
    mode: signal_review.Mode = "due",
    target: signal_review.Label = "rise",
    strategy: str | None = Query(None, min_length=1, max_length=64),
    group: signal_review.Group = "selected",
    band: int | None = Query(None, ge=-4, le=4),
    offset: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=60),
) -> signal_review.SignalReview:
    return signal_review.review(
        db,
        day,
        horizon=horizon,
        mode=mode,
        target=target,
        strategy=strategy,
        group=group,
        band=band,
        offset=offset,
        limit=limit,
    )


@router.get("/days", response_model=list[str], response_model_exclude_unset=True)
def lab_days(db: Db) -> list[str]:
    return experiments.available_days(db)


@router.post("/run", response_model=responses.StudyResult, response_model_exclude_unset=True)
def run_study(body: experiments.Study, db: Db, owner: Owner) -> dict[str, Any]:
    return experiments.run(db, body)


@router.get("/studies", response_model=list[responses.SavedStudy], response_model_exclude_unset=True)
def list_studies(db: Db, owner: Owner, key: notebook.Key | None = None) -> list[dict[str, Any]]:
    return notebook.experiments(db, owner, key)


@router.get("/studies/{key}", response_model=responses.StudyDetail, response_model_exclude_unset=True)
def read_study(
    key: notebook.Key, db: Db, owner: Owner, revision: int = Query(ge=1, le=2**53)
) -> dict[str, Any]:
    return notebook.experiment(db, owner, key, revision)


@router.post("/studies", response_model=responses.SavedStudy, response_model_exclude_unset=True)
def save_study(body: notebook.Save | notebook.Archive, db: Db, owner: Owner) -> dict[str, Any]:
    return notebook.record(db, owner, body)


@router.get("/ranking", response_model=responses.RankingPreference, response_model_exclude_unset=True)
def get_ranking(db: Db, owner: Owner) -> dict[str, Any]:
    return notebook.preference(db, owner)


@router.put("/ranking", response_model=responses.RankingPreference, response_model_exclude_unset=True)
def set_ranking(body: notebook.Ranking, db: Db, owner: Owner) -> dict[str, Any]:
    return notebook.consent(db, owner, body)
