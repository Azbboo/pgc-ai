"""Engineering & Operations routes: MeoZ status, 20d live sync trigger, local snapshot import."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.auth.security import AuthUser, get_current_user
from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZAdapter
from app.connectors.sync_meoz_daily import import_local_snapshot, sync_rolling_20d_from_meoz
from app.schemas import SnapshotImportRequest
from app.storage.duckdb_client import DuckDBClient, get_db
from app.storage.seed_loader import seed_database_if_empty

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/status")
def system_status(
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    adapter = MeoZAdapter(settings=settings)
    try:
        meoz_info = adapter.status_summary()
    finally:
        adapter.close()

    table_counts = {}
    for tbl in (
        "market_pulse_daily",
        "daily_quotes",
        "intraday_vwap_bars",
        "sector_anomalies",
        "theme_rotation_daily",
        "theme_intraday_bars",
        "stock_selection_pool",
        "echelon_ladder_daily",
        "intel_hot_ranks",
        "intel_lhb_summary",
        "intel_catalyst_news",
        "intel_clips",
        "users",
    ):
        table_counts[tbl] = int(db.fetch_scalar(f"SELECT COUNT(*) FROM {tbl}") or 0)

    recent_jobs = db.fetchall_dicts(
        """
        SELECT job_id, source_mode, target_trade_date, manifest_revision, status, started_at, finished_at
        FROM sync_job_runs
        ORDER BY started_at DESC
        LIMIT 8
        """
    )
    for j in recent_jobs:
        j["target_trade_date"] = str(j["target_trade_date"]) if j.get("target_trade_date") else None
        j["started_at"] = str(j["started_at"]) if j.get("started_at") else None
        j["finished_at"] = str(j["finished_at"]) if j.get("finished_at") else None

    return {
        "meoz": meoz_info,
        "duckdb_path": str(settings.resolved_duckdb_path().name),
        "table_counts": table_counts,
        "recent_jobs": recent_jobs,
    }


@router.post("/sync")
def trigger_meoz_sync(
    _user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Trigger rolling 20-trading-day sync from MeoZ (redacted, zero key echo)."""
    return sync_rolling_20d_from_meoz(db=db, settings=settings)


@router.post("/reseed")
def trigger_reseed(
    _user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    """Restore baseline 20-trading-day empirical dataset cleanly."""
    return seed_database_if_empty(db, force=True)


@router.post("/import-snapshot")
def import_snapshot_endpoint(
    body: SnapshotImportRequest,
    _user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return import_local_snapshot(db, body.model_dump())
