"""Authenticated client diagnostics intake."""

from fastapi import APIRouter, Depends, Request

from app.auth.security import AuthUser, get_current_user
from app.domains.audit.client_errors import (
    ClientErrorReportRequest,
    ClientErrorReportResponse,
    report_client_error,
)
from app.domains.audit.logger import extract_client_context
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/telemetry", tags=["telemetry"])


@router.post("/client-error", responses={429: {"description": "每位用户每五分钟最多上报十次"}})
def telemetry_client_error(
    body: ClientErrorReportRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> ClientErrorReportResponse:
    return report_client_error(db, user, body, device_label=extract_client_context(request)["device_label"])
