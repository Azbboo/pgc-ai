"""Engineering & Operations routes: MeoZ status, 20d live sync trigger, local snapshot import."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.auth.security import AuthUser, require_admin
from app.config import Settings, get_settings
from app.connectors.sync_meoz_daily import import_local_snapshot, sync_rolling_20d_from_meoz
from app.domains.admin.service import get_system_status_summary
from app.schemas import SnapshotImportRequest
from app.storage.duckdb_client import DuckDBClient, get_db
from app.storage.seed_loader import seed_database_if_empty

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/status")
def system_status(
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return get_system_status_summary(db, settings)


@router.post("/sync")
def trigger_meoz_sync(
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Trigger rolling 20-trading-day sync from MeoZ (redacted, zero key echo)."""
    return sync_rolling_20d_from_meoz(db=db, settings=settings)


@router.post("/reseed")
def trigger_reseed(
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Restore baseline 20-trading-day empirical dataset cleanly."""
    return seed_database_if_empty(db, force=True)


@router.post("/import-snapshot")
def import_snapshot_endpoint(
    body: SnapshotImportRequest,
    _admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return import_local_snapshot(db, body.model_dump())
