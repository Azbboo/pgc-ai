"""Central router registry mounting all vertical domains onto the FastAPI application."""

from __future__ import annotations

from fastapi import FastAPI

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
from app.ws import intraday_flash

API_V1_ROUTERS = (
    auth.router,
    overview.router,
    themes.router,
    theme_live.router,
    screener.router,
    strategy.router,
    echelon.router,
    deduction.router,
    system.router,
    market.router,
    watchlist.router,
    monitor.router,
    agents.router,
    intel.router,
)


def register_domain_routers(app: FastAPI, *, api_prefix: str = "/api/v1") -> None:
    """Attach all domain HTTP routers and WebSocket endpoints onto the FastAPI app."""
    for router in API_V1_ROUTERS:
        app.include_router(router, prefix=api_prefix)
    app.include_router(intraday_flash.router)
