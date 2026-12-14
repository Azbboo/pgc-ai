"""Only explicitly confirmed research can enter the independent worker queue."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.auth.owner import Owner
from app.domains.monitor.preferences import Row
from app.domains.research import challenge, jobs, spec, workspace
from app.domains.review.plan_versions import PlanTerms
from app.domains.strategy.notebook import Key
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/user/research/jobs", tags=["personal-research"])
Db = Annotated[DuckDBClient, Depends(get_db)]


@router.post("/challenge")
def challenge_terms(db: Db, owner: Owner, body: PlanTerms) -> Row:
    return challenge.check(db, owner, body.model_dump())


@router.post("/estimate")
def estimate_research(db: Db, owner: Owner, body: spec.Task) -> Row:
    return jobs.estimate(db, owner, body)


@router.post("")
def save_job(db: Db, owner: Owner, body: spec.Submit) -> Row:
    return jobs.submit(db, owner, body)


@router.post("/control")
def control_job(db: Db, owner: Owner, body: spec.Control) -> Row:
    return jobs.control(db, owner, body)


@router.get("")
def my_jobs(db: Db, owner: Owner, offset: int = Query(0, ge=0, le=1000000)) -> list[Row]:
    return workspace.listing(db, owner, offset)


@router.get("/recent")
def recent_jobs(db: Db, owner: Owner) -> list[Row]:
    return workspace.recent(db, owner)


@router.get("/{key}")
def job_details(db: Db, owner: Owner, key: Key, before: int | None = Query(None, ge=1, le=2147483647)) -> Row:
    return workspace.details(db, owner, key, before)


@router.get("/{key}/reports")
def my_report(db: Db, owner: Owner, key: Key, revision: int | None = Query(None, ge=1, le=2147483647)) -> Row:
    return workspace.report(db, owner, key, revision)
