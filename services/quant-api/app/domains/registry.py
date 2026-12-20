"""Central router registry mounting all vertical domains onto the FastAPI application."""

from __future__ import annotations

from fastapi import Depends, FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.auth.security import AuthUser, get_current_user, get_optional_user
from app.domains.admin.settings_store import guest_workspace_enabled
from app.routes import (
    account,
    admin,
    admin_llm,
    admin_ops,
    admin_quality,
    admin_research,
    agents,
    announcements,
    auction,
    auth,
    barrage,
    capital,
    deduction,
    deduction_tracks,
    echelon,
    intel,
    kol,
    market,
    monitor,
    overview,
    personal_trades,
    research_jobs,
    research_library,
    research_notes,
    screener,
    strategy,
    system,
    telemetry,
    theme_live,
    themes,
    trading_agent,
    us_options,
    us_research,
    watchlist,
    workspace,
)
from app.storage.duckdb_client import DuckDBClient, get_db
from app.ws import barrage_ws, intraday_flash, us_options_ws

API_V1_ROUTERS = (
    auth.router,
    capital.router,
    account.router,
    workspace.router,
    announcements.router,
    barrage.router,
    admin.router,
    admin_llm.router,
    admin_ops.router,
    admin_quality.router,
    admin_research.router,
    overview.router,
    themes.router,
    theme_live.router,
    screener.router,
    strategy.router,
    echelon.router,
    deduction.router,
    personal_trades.router,
    research_jobs.router,
    research_library.router,
    research_notes.router,
    deduction_tracks.router,
    system.router,
    telemetry.router,
    market.router,
    watchlist.router,
    monitor.router,
    agents.router,
    intel.router,
    kol.router,
    trading_agent.router,
    auction.router,
    us_options.router,
    us_research.router,
)


def require_workspace_access(
    request: Request,
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> None:
    """The whole terminal is private unless guest access was explicitly enabled."""
    # Restrict signed-in users even on routes that also allow anonymous reads.
    if (user is None and not guest_workspace_enabled(db)) or (user is not None and user.must_change_password):
        get_current_user(request, user)


def register_domain_routers(app: FastAPI, *, api_prefix: str = "/api/v1") -> None:
    """Attach all domain HTTP routers and WebSocket endpoints onto the FastAPI app."""
    sensitive_endpoints = {
        admin_ops.admin_update_ops_alerts, telemetry.telemetry_client_error,
        admin_llm.put_hub, admin_llm.test_connection, agents.update_agent_config,
        admin_ops.admin_put_settings, trading_agent.admin_put_agent_ops_config,
    }

    @app.exception_handler(RequestValidationError)
    async def safe_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Default validation details include the submitted input, even for a malformed body.
        if request.scope.get("endpoint") in sensitive_endpoints:
            detail = {"loc": ["body"], "type": "value_error", "msg": "请检查字段格式和长度"}
            return JSONResponse(status_code=422, content={"detail": [detail]})
        return await request_validation_exception_handler(request, exc)

    app.include_router(overview.health_router, prefix=api_prefix)
    for router in API_V1_ROUTERS:
        dependencies = [] if router in (auth.router, telemetry.router) else [Depends(require_workspace_access)]
        app.include_router(router, prefix=api_prefix, dependencies=dependencies)
    app.include_router(intraday_flash.router)
    app.include_router(barrage_ws.router)
    app.include_router(us_options_ws.router)
