"""Multi-user authentication routes (Public-Config / Register / Login / Refresh / Check-Username / Me / Logout)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel

from app.auth.security import (
    ACCESS_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    AuthUser,
    clear_auth_cookies,
    get_current_user,
    set_auth_cookies,
)
from app.config import Settings, get_settings
from app.domains.account import response_schemas as responses
from app.domains.audit.logger import extract_client_context
from app.domains.auth.service import (
    authenticate_user_login,
    check_username_availability,
    get_public_auth_config_payload,
    logout_user_session,
    refresh_user_session,
    register_trader_account,
)
from app.domains.membership import trial
from app.schemas import LoginRequest, RegisterRequest
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/auth", tags=["auth"])


class PublicAuthConfigResponse(BaseModel):
    registration_mode: str
    invite_required: bool
    allow_guest_workspace: bool = False
    us_market_enabled: bool = False


class UsernameCheckResponse(BaseModel):
    username: str
    available: bool
    valid: bool
    message: str


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: AuthUser


class AuthMeResponse(BaseModel):
    user: AuthUser


class LogoutResponse(BaseModel):
    status: str
    message: str


@router.get("/public-config", response_model=PublicAuthConfigResponse)
def public_config(db: DuckDBClient = Depends(get_db)) -> dict[str, object]:
    """Read-only registration mode config for login/register screen."""
    return get_public_auth_config_payload(db)


@router.get("/signup-benefit", response_model=responses.SignupBenefit, response_model_exclude_unset=True)
def signup_benefit(db:DuckDBClient=Depends(get_db))->dict[str,int|str]:
    current=trial.status(db)
    return {"days": current.days if current.enabled and current.available else 0,
        "name":current.plan_name if current.enabled and current.available else ""}


@router.get("/check-username", response_model=UsernameCheckResponse)
def check_username(
    request: Request,
    username: str = Query(..., min_length=1, max_length=64),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Real-time username availability & format validation for registration form."""
    ctx = extract_client_context(request, settings=settings)
    return check_username_availability(db, username, ip_address=ctx["ip_address"])


@router.post("/register", response_model=AuthTokenResponse)
def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    ctx = extract_client_context(request, settings=settings)
    payload, access_token, refresh_token = register_trader_account(
        db,
        body.username,
        body.password,
        body.display_name,
        invite_code=body.invite_code,
        settings=settings,
        ip_address=ctx["ip_address"],
        user_agent=ctx["user_agent"],
        device_label=ctx["device_label"],
    )
    set_auth_cookies(response, access_token, refresh_token, settings)
    return payload


@router.post("/login", response_model=AuthTokenResponse)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    ctx = extract_client_context(request, settings=settings)
    payload, access_token, refresh_token = authenticate_user_login(
        db,
        body.username,
        body.password,
        settings=settings,
        ip_address=ctx["ip_address"],
        user_agent=ctx["user_agent"],
        device_label=ctx["device_label"],
    )
    set_auth_cookies(response, access_token, refresh_token, settings)
    return payload


@router.post("/refresh", response_model=AuthTokenResponse)
def refresh_session(
    request: Request,
    response: Response,
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Rotate HttpOnly refresh token cookie and issue a fresh session pair."""
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME, "")
    ctx = extract_client_context(request, settings=settings)
    payload, access_token, new_refresh = refresh_user_session(
        db,
        raw_refresh,
        settings=settings,
        ip_address=ctx["ip_address"],
        user_agent=ctx["user_agent"],
        device_label=ctx["device_label"],
    )
    set_auth_cookies(response, access_token, new_refresh, settings)
    return payload


@router.get("/me", response_model=AuthMeResponse)
def me(user: AuthUser = Depends(get_current_user)) -> dict[str, object]:
    return {"user": user.model_dump()}


@router.post("/logout", response_model=LogoutResponse)
def logout(
    request: Request,
    response: Response,
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    auth_header = request.headers.get("authorization", "")
    raw_access = (
        auth_header.split(" ", 1)[1].strip()
        if auth_header.lower().startswith("bearer ")
        else request.cookies.get(ACCESS_COOKIE_NAME)
    )
    ctx = extract_client_context(request, settings=settings)
    res = logout_user_session(
        db,
        raw_refresh,
        raw_access_token=raw_access,
        ip_address=ctx["ip_address"],
        settings=settings,
    )
    clear_auth_cookies(response, settings)
    return res
