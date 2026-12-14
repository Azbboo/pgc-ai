"""Operations reporting and confirmed, non-member research assessment."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from app.auth.security import AuthUser, require_admin
from app.domains.admin.evaluation import load, methods, runs, suite
from app.domains.audit.logger import extract_client_context
from app.storage.duckdb_client import DuckDBClient, get_db

DB = Annotated[DuckDBClient, Depends(get_db)]
Admin = Annotated[AuthUser, Depends(require_admin)]


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/admin/research", tags=["admin-research"], dependencies=[Depends(_private)])


class AssessmentCatalog(BaseModel):
    docket: suite.Docket
    methods: list[methods.AssessmentMethod]
    recent: list[runs.RecentAssessment]


@router.get("/queue")
def research_load(db: DB, admin: Admin) -> load.QueueCounts:
    return load.current(db)


@router.get("/evaluations")
def catalog(db: DB, admin: Admin) -> AssessmentCatalog:
    try:
        packet = suite.packet()
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "评测题库需要重新核验") from exc
    return AssessmentCatalog(docket=packet, methods=methods.menu(db), recent=runs.recent(db))


@router.get("/evaluations/{run_id}")
def assessment(run_id: str, db: DB, admin: Admin) -> runs.AssessmentReport:
    return runs.get_report(db, run_id)


@router.post("/evaluations", status_code=201)
def start(body: runs.StartAssessment, request: Request, db: DB, admin: Admin) -> runs.AssessmentReport:
    return runs.create(db, admin, extract_client_context(request)["ip_address"], body)


@router.post("/evaluations/{run_id}/cancel")
def cancel(run_id: str, request: Request, db: DB, admin: Admin) -> runs.AssessmentReport:
    return runs.cancel(db, admin, extract_client_context(request)["ip_address"], run_id)
