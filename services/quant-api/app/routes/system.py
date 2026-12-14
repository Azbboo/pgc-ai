"""Engineering & Operations routes: MeoZ status, 20d live sync trigger, local snapshot import."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth.security import AuthUser, require_admin
from app.config import Settings, get_settings
from app.connectors.sync_meoz_daily import import_local_snapshot, sync_rolling_20d_from_meoz
from app.domains.admin.command_results import finish_manual
from app.domains.admin.service import get_system_status_summary
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.infra.redis_client import get_redis_runtime
from app.infra.worker_commands import dispatch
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
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Trigger rolling 20-trading-day sync from MeoZ (redacted, zero key echo)."""
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    if getattr(db, "read_only", False):
        cmd = dispatch(get_redis_runtime(settings), "full_sync")
        res: dict[str, Any] = {
            "status": "queued",
            "queued": True,
            "action": "full_sync",
            "command": cmd,
            "message": "已通知后台同步服务执行全量数据刷新",
        }
    else:
        res = sync_rolling_20d_from_meoz(db=db, settings=settings)
    finish_manual(get_redis_runtime(settings), "full_sync", res, t0)
    write_audit_log(
        db,
        category="admin_action",
        action="market_sync_trigger",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="system_sync",
        resource_id="meoz_20d",
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before={},
        after=res,
    )
    return res


@router.post("/reseed")
def trigger_reseed(
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Restore samples only for an explicitly enabled development demo."""
    if not settings.allow_market_demo_seed():
        raise HTTPException(status_code=403, detail="仅开发演示环境可重置样例行情")
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    res = seed_database_if_empty(db, force=True)
    write_audit_log(
        db,
        category="admin_action",
        action="system_reseed",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="system_seed",
        resource_id="baseline_20d",
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before={},
        after=res,
    )
    return res


@router.post("/import-snapshot")
def import_snapshot_endpoint(
    body: SnapshotImportRequest,
    request: Request,
    admin: AuthUser = Depends(require_admin),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    ctx = extract_client_context(request, settings=settings)
    res = import_local_snapshot(db, body.model_dump())
    write_audit_log(
        db,
        category="admin_action",
        action="snapshot_import",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="snapshot",
        resource_id="local_import",
        ip_address=ctx["ip_address"],
        latency_ms=int((time.perf_counter() - t0) * 1000),
        before={
            "market_pulse_daily": len(body.market_pulse_daily),
            "sector_anomalies": len(body.sector_anomalies),
            "intraday_vwap_bars": len(body.intraday_vwap_bars),
        },
        after=res,
    )
    return res
