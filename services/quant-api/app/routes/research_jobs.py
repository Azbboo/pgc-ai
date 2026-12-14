"""Only explicitly confirmed research can enter the independent worker queue."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.auth.owner import Owner
from app.domains.monitor.preferences import Row
from app.domains.research import challenge, jobs, spec, workspace
from app.domains.research import response_schemas as responses
from app.domains.review.plan_versions import PlanTerms
from app.domains.strategy.notebook import Key
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/user/research/jobs", tags=["personal-research"])
Db = Annotated[DuckDBClient, Depends(get_db)]


@router.post("/challenge", response_model=responses.PlanChallenge, response_model_exclude_unset=True)
def challenge_terms(db: Db, owner: Owner, body: PlanTerms) -> Row:
    return challenge.check(db, owner, body.model_dump())


@router.post("/estimate", response_model=responses.ResearchEstimate, response_model_exclude_unset=True)
def estimate_research(db: Db, owner: Owner, body: spec.Task) -> Row:
    return jobs.estimate(db, owner, body)


@router.post("", response_model=responses.ResearchJob, response_model_exclude_unset=True)
def save_job(db: Db, owner: Owner, body: spec.Submit) -> Row:
    return jobs.submit(db, owner, body)


@router.post("/control", response_model=responses.ResearchJob, response_model_exclude_unset=True)
def control_job(db: Db, owner: Owner, body: spec.Control) -> Row:
    return jobs.control(db, owner, body)


@router.get("", response_model=list[responses.ResearchJob], response_model_exclude_unset=True)
def my_jobs(db: Db, owner: Owner, offset: int = Query(0, ge=0, le=1000000)) -> list[Row]:
    return workspace.listing(db, owner, offset)


@router.get("/recent", response_model=list[responses.RecentJob], response_model_exclude_unset=True)
def recent_jobs(db: Db, owner: Owner) -> list[Row]:
    return workspace.recent(db, owner)


@router.get("/{key}", response_model=responses.ResearchJobDetail, response_model_exclude_unset=True)
def job_details(db: Db, owner: Owner, key: Key, before: int | None = Query(None, ge=1, le=2147483647)) -> Row:
    return workspace.details(db, owner, key, before)


@router.get("/{key}/reports", response_model=responses.ResearchReport, response_model_exclude_unset=True)
def my_report(db: Db, owner: Owner, key: Key, revision: int | None = Query(None, ge=1, le=2147483647)) -> Row:
    return workspace.report(db, owner, key, revision)
