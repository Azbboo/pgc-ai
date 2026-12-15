"""PGC-AI FastAPI Application Entrypoint (v7.0 Live Workstation, Intelligence/LHB/Crowding & Self-Evolving Strategy Layer)."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app.auth.security import ensure_bootstrap_admin, ensure_demo_user
from app.config import Settings, get_settings
from app.connectors.meoz_adapter import close_shared_meoz_adapter
from app.connectors.us_market.massive_adapter import close_shared_massive_adapter
from app.domains.admin.settings_store import guest_workspace_enabled
from app.domains.copilot.delivery import AnswerSettlement
from app.domains.membership.plans_service import ensure_default_plans_seeded
from app.domains.registry import register_domain_routers
from app.domains.us_options.universe_service import ensure_us_universe_seeded
from app.engines.cn_schedule import warn_calendar_expiry
from app.infra.cache_warmup import cancel_read_cache_warmup, schedule_read_cache_warmup
from app.infra.redis_client import reset_redis_runtime
from app.infra.request_logging import configure_request_logging
from app.infra.worker_commands import CommandUnavailable
from app.services.intel_service import IntelBackgroundScheduler, ensure_intel_baseline_if_empty
from app.services.llm_config_service import load_persisted_llm_config
from app.services.market_data_service import ensure_starter_directory, sync_full_ashare_directory
from app.services.monitor_service import ensure_demo_monitor_rules
from app.services.screener_service import ensure_offline_screener_baseline, ensure_screener_window
from app.services.strategy_evolution_service import (
    StrategyEvolutionScheduler,
    ensure_default_strategy_versions,
)
from app.storage.duckdb_client import DuckDBClient, init_db_for_settings
from app.storage.seed_loader import seed_database_if_empty
from app.storage.us_duckdb_client import reset_us_duckdb_singleton


def _background_hydrate_real_market(db: DuckDBClient, settings: Settings) -> None:
    """Hydrate 5,660+ A-share directory & rolling real full-market OHLCV/limit_pool snapshot in background."""
    try:
        dir_cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM stock_directory") or 0)
        if dir_cnt < 500:
            sync_full_ashare_directory(db, settings=settings)
        ensure_screener_window(db, days=10, force=False, settings=settings)
    except Exception:
        # Never crash server startup on transient network error
        return


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    settings.validate_security_posture()
    warn_calendar_expiry()
    db = init_db_for_settings(settings)
    ensure_default_plans_seeded(db)
    load_persisted_llm_config(db, settings=settings)
    ensure_bootstrap_admin(db, settings)
    if settings.pgc_env == "development" and guest_workspace_enabled(db):
        demo_user = ensure_demo_user(db)
        ensure_demo_monitor_rules(db, demo_user.user_id)
    ensure_starter_directory(db)
    ensure_default_strategy_versions(db)
    ensure_us_universe_seeded(db)
    intel_scheduler: IntelBackgroundScheduler | None = None
    strategy_scheduler: StrategyEvolutionScheduler | None = None
    if settings.has_meoz_api_key():
        if settings.enable_embedded_schedulers:
            # Hydrate 100% real market snapshot non-blockingly so uvicorn binds port immediately.
            # Set ENABLE_EMBEDDED_SCHEDULERS=false in multi-replica deployments and run services/quant-worker instead.
            threading.Thread(
                target=_background_hydrate_real_market,
                args=(db, settings),
                daemon=True,
                name="pgc-real-hydrate",
            ).start()
            intel_scheduler = IntelBackgroundScheduler(db, settings)
            intel_scheduler.start()
            strategy_scheduler = StrategyEvolutionScheduler(db, settings)
            strategy_scheduler.start()
    elif settings.allow_market_demo_seed():
        seed_database_if_empty(db, force=False)
        ensure_offline_screener_baseline(db)
        ensure_intel_baseline_if_empty(db, settings=settings)
    olap = getattr(db, "olap", db)
    if db.read_only and not getattr(olap, "_is_memory", False):
        olap.on_snapshot_reload = lambda: schedule_read_cache_warmup(db, settings)
        schedule_read_cache_warmup(db, settings)
    try:
        yield
    finally:
        if db.read_only:
            olap.on_snapshot_reload = None
            cancel_read_cache_warmup(db)
        if intel_scheduler is not None:
            intel_scheduler.stop()
        if strategy_scheduler is not None:
            strategy_scheduler.stop()
        close_shared_meoz_adapter()
        close_shared_massive_adapter()
        reset_us_duckdb_singleton(None)
        reset_redis_runtime(None)


def create_app() -> FastAPI:
    configure_request_logging()
    settings = get_settings()
    app = FastAPI(
        title="PGC-AI 实盘看盘工作台、游资舆情情报与策略自进化终端接口",
        version="7.0.0",
        description="全市场 5,660+ A股多周期 K 线、6策略赛马与自进化复盘、游资龙虎榜验真、统一明日作战池与全图可视化服务",
        lifespan=lifespan,
    )

    @app.exception_handler(CommandUnavailable)
    async def command_unavailable(_: Request, exc: CommandUnavailable) -> JSONResponse:
        return JSONResponse(status_code=503,content={"detail":str(exc)},headers={"Cache-Control":"private, no-store"})

    app.add_middleware(AnswerSettlement)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        max_age=7200,
    )

    register_domain_routers(app, api_prefix="/api/v1")

    return app


app = create_app()
