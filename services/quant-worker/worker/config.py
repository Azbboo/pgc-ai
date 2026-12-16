"""Configuration for the standalone PGC-AI background worker."""

from __future__ import annotations

import sys
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

WORKER_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = WORKER_ROOT.parent.parent
QUANT_API_ROOT = REPO_ROOT / "services" / "quant-api"


def ensure_quant_api_importable() -> Path:
    """Expose services/quant-api on sys.path until shared domain packages are extracted in Phase 2."""
    api_str = str(QUANT_API_ROOT)
    if api_str not in sys.path:
        sys.path.insert(0, api_str)
    return QUANT_API_ROOT


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(QUANT_API_ROOT / ".env"), str(REPO_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    enable_market_ingestor: bool = Field(default=True, alias="WORKER_ENABLE_MARKET_INGESTOR")
    enable_intel_scheduler: bool = Field(default=True, alias="WORKER_ENABLE_INTEL_SCHEDULER")
    enable_strategy_scheduler: bool = Field(default=True, alias="WORKER_ENABLE_STRATEGY_SCHEDULER")
    enable_intraday_timeline: bool = Field(default=True, alias="WORKER_ENABLE_INTRADAY_TIMELINE")
    enable_rule_evaluator: bool = Field(default=True, alias="WORKER_ENABLE_RULE_EVALUATOR")
    enable_research_checks: bool = Field(default=True, alias="WORKER_ENABLE_RESEARCH_CHECKS")
    enable_research_queue: bool = Field(default=True, alias="WORKER_ENABLE_RESEARCH_QUEUE")
    enable_agent_scheduler: bool = Field(default=True, alias="WORKER_ENABLE_AGENT_SCHEDULER")
    enable_kol_scheduler: bool = Field(default=True, alias="WORKER_ENABLE_KOL_SCHEDULER")
    market_poll_seconds: int = Field(default=300, ge=30, le=3600, alias="WORKER_MARKET_POLL_SECONDS")
    intraday_poll_seconds: int = Field(default=60, ge=15, le=300, alias="WORKER_INTRADAY_POLL_SECONDS")
    duckdb_publish_interval_seconds: int = Field(
        default=300, ge=30, le=1800, alias="WORKER_DUCKDB_PUBLISH_INTERVAL_SECONDS"
    )
    screener_window_days: int = Field(default=10, ge=5, le=180, alias="WORKER_SCREENER_WINDOW_DAYS")
    wide_backfill_days: int = Field(default=120, ge=20, le=250, alias="WORKER_WIDE_BACKFILL_DAYS")
    duckdb_publish_path: str = Field(default="", alias="DUCKDB_PUBLISH_PATH")
    us_duckdb_publish_path: str = Field(default="", alias="US_DUCKDB_PUBLISH_PATH")
