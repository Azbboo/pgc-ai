"""Platform model management and isolated connectivity tests."""

from fastapi import APIRouter, Depends, Request

from app.auth.security import AuthUser, require_admin
from app.config import Settings, get_settings
from app.domains.admin import llm_hub_service as service
from app.domains.admin.schemas_llm_hub import (
    AdminLlmHubResponse,
    AdminLlmHubUpdate,
    AdminLlmTestRequest,
    AdminLlmTestResponse,
)
from app.domains.audit.logger import extract_client_context
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/admin/llm", tags=["admin"])


@router.get("/hub", response_model=AdminLlmHubResponse)
def get_hub(
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return service.read_hub(db, settings)


@router.put("/hub", response_model=AdminLlmHubResponse, responses={409: {"description": "配置版本冲突"}})
def put_hub(
    body: AdminLlmHubUpdate,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    ip = extract_client_context(request, settings=settings)["ip_address"]
    return service.update_hub(db, settings, admin, body, ip)


@router.post("/test", response_model=AdminLlmTestResponse, responses={409: {"description": "配置版本冲突"}})
async def test_connection(
    body: AdminLlmTestRequest,
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return await service.probe(db, settings, body)
