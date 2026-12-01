"""PGC-AI FastAPI Application Entrypoint (v7.0 Live Workstation, Intelligence/LHB/Crowding & Self-Evolving Strategy Layer)."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.auth.security import ensure_bootstrap_admin, ensure_demo_user
from app.config import Settings, get_settings
from app.routes import (
    agents,
    auth,
    deduction,
    echelon,
    intel,
    market,
    monitor,
    overview,
    screener,
    strategy,
    system,
    theme_live,
    themes,
    watchlist,
)
from app.services.intel_service import IntelBackgroundScheduler, ensure_intel_baseline_if_empty
from app.services.market_data_service import ensure_starter_directory, sync_full_ashare_directory
from app.services.monitor_service import ensure_demo_monitor_rules
from app.services.screener_service import ensure_screener_window
from app.services.strategy_evolution_service import (
    StrategyEvolutionScheduler,
    ensure_default_strategy_versions,
)
from app.storage.duckdb_client import DuckDBClient, init_db_for_settings
from app.storage.seed_loader import seed_database_if_empty
from app.ws import intraday_flash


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
    db = init_db_for_settings(settings)
    ensure_bootstrap_admin(db, settings)
    if settings.pgc_env == "development":
        demo_user = ensure_demo_user(db)
        ensure_demo_monitor_rules(db, demo_user.user_id)
    ensure_starter_directory(db)
    ensure_default_strategy_versions(db)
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
    else:
        if settings.auto_seed_fallback:
            seed_database_if_empty(db, force=False)
        ensure_intel_baseline_if_empty(db)
    try:
        yield
    finally:
        if intel_scheduler is not None:
            intel_scheduler.stop()
        if strategy_scheduler is not None:
            strategy_scheduler.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="PGC-AI 实盘看盘工作台、游资舆情情报与策略自进化终端接口",
        version="7.0.0",
        description="全市场 5,660+ A股多周期 K 线、6策略赛马与自进化复盘、游资龙虎榜验真、统一明日作战池与全图可视化服务",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    prefix = "/api/v1"
    app.include_router(auth.router, prefix=prefix)
    app.include_router(overview.router, prefix=prefix)
    app.include_router(themes.router, prefix=prefix)
    app.include_router(theme_live.router, prefix=prefix)
    app.include_router(screener.router, prefix=prefix)
    app.include_router(strategy.router, prefix=prefix)
    app.include_router(echelon.router, prefix=prefix)
    app.include_router(deduction.router, prefix=prefix)
    app.include_router(system.router, prefix=prefix)
    app.include_router(market.router, prefix=prefix)
    app.include_router(watchlist.router, prefix=prefix)
    app.include_router(monitor.router, prefix=prefix)
    app.include_router(agents.router, prefix=prefix)
    app.include_router(intel.router, prefix=prefix)
    app.include_router(intraday_flash.router)

    return app


app = create_app()
