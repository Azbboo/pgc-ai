"""Central router registry mounting all vertical domains onto the FastAPI application."""

from __future__ import annotations

from fastapi import FastAPI

from app.routes import (
    account,
    admin,
    admin_ops,
    agents,
    announcements,
    auction,
    auth,
    deduction,
    deduction_tracks,
    echelon,
    intel,
    kol,
    market,
    monitor,
    overview,
    screener,
    strategy,
    system,
    theme_live,
    themes,
    trading_agent,
    us_options,
    watchlist,
)
from app.ws import intraday_flash, us_options_ws

API_V1_ROUTERS = (
    auth.router,
    account.router,
    announcements.router,
    admin.router,
    admin_ops.router,
    overview.router,
    themes.router,
    theme_live.router,
    screener.router,
    strategy.router,
    echelon.router,
    deduction.router,
    deduction_tracks.router,
    system.router,
    market.router,
    watchlist.router,
    monitor.router,
    agents.router,
    intel.router,
    kol.router,
    trading_agent.router,
    auction.router,
    us_options.router,
)


def register_domain_routers(app: FastAPI, *, api_prefix: str = "/api/v1") -> None:
    """Attach all domain HTTP routers and WebSocket endpoints onto the FastAPI app."""
    for router in API_V1_ROUTERS:
        app.include_router(router, prefix=api_prefix)
    app.include_router(intraday_flash.router)
    app.include_router(us_options_ws.router)
