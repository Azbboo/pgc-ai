"""Platform admin & operations status service."""

from __future__ import annotations

from typing import Any

from app.config import Settings
from app.connectors.meoz_adapter import get_meoz_adapter
from app.storage.duckdb_client import DuckDBClient

STATUS_TABLES = (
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
)


def get_system_status_summary(db: DuckDBClient, settings: Settings) -> dict[str, Any]:
    meoz_info = get_meoz_adapter(settings).status_summary()
    table_counts = {
        tbl: int(db.fetch_scalar(f"SELECT COUNT(*) FROM {tbl}") or 0) for tbl in STATUS_TABLES
    }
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
