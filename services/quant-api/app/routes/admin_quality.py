"""Administrator-only market inspection and follow-up."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.auth.security import AuthUser, require_admin
from app.config import get_settings
from app.domains.admin.quality import journal
from app.domains.admin.quality.inspection import inspect_market
from app.domains.admin.quality.models import OpenCase, QualityCase, QualityHistory, QualityReport, ReviewCase
from app.domains.audit.logger import extract_client_context
from app.infra.redis_client import get_redis_runtime
from app.infra.worker_commands import CommandHistory
from app.storage.duckdb_client import DuckDBClient, get_db
from app.storage.us_duckdb_client import get_us_duckdb

DB = Annotated[DuckDBClient, Depends(get_db)]
Admin = Annotated[AuthUser, Depends(require_admin)]


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/admin/quality", tags=["admin-quality"], dependencies=[Depends(_private)])


def _ip(request: Request) -> str:
    return extract_client_context(request, settings=get_settings())["ip_address"]


def _inspect(db: DuckDBClient) -> QualityReport:
    return inspect_market(db, get_redis_runtime(), get_us_duckdb())


@router.get("")
def quality_now(db: DB, admin: Admin) -> QualityReport:
    return _inspect(db)


@router.get("/commands")
def command_history(admin: Admin) -> CommandHistory:
    return get_redis_runtime().command_history()


@router.get("/history")
def quality_history(db: DB, admin: Admin) -> QualityHistory:
    return journal.history(db)


@router.get("/runs/{run_id}")
def quality_report(run_id: UUID, db: DB, admin: Admin) -> QualityReport:
    return journal.report_by_id(db, str(run_id))


@router.post("/runs", status_code=201)
def save_report(request: Request, db: DB, admin: Admin) -> QualityReport:
    return journal.capture(db, admin, _ip(request), _inspect(db))


@router.post("/cases", status_code=201)
def track_issue(request: Request, body: OpenCase, db: DB, admin: Admin) -> QualityCase:
    return journal.track(db, admin, _ip(request), body)


@router.post("/cases/{case_id}/recheck")
def review_issue(request: Request, case_id: UUID, body: ReviewCase, db: DB, admin: Admin) -> QualityCase:
    return journal.recheck(db, admin, _ip(request), str(case_id), body.revision, _inspect(db))
