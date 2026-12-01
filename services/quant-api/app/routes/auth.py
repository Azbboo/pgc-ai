"""Multi-user authentication routes (Register / Login / Refresh / Check-Username / Me / Logout)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel

from app.auth.security import (
    REFRESH_COOKIE_NAME,
    AuthUser,
    clear_auth_cookies,
    get_current_user,
    set_auth_cookies,
)
from app.config import Settings, get_settings
from app.domains.auth.service import (
    authenticate_user_login,
    check_username_availability,
    logout_user_session,
    refresh_user_session,
    register_trader_account,
)
from app.schemas import LoginRequest, RegisterRequest
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/auth", tags=["auth"])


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


@router.get("/check-username", response_model=UsernameCheckResponse)
def check_username(
    username: str = Query(..., min_length=1, max_length=64),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, object]:
    """Real-time username availability & format validation for registration form."""
    return check_username_availability(db, username)


@router.post("/register", response_model=AuthTokenResponse)
def register(
    body: RegisterRequest,
    response: Response,
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    payload, access_token, refresh_token = register_trader_account(
        db, body.username, body.password, body.display_name, settings=settings
    )
    set_auth_cookies(response, access_token, refresh_token, settings)
    return payload


@router.post("/login", response_model=AuthTokenResponse)
def login(
    body: LoginRequest,
    response: Response,
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    payload, access_token, refresh_token = authenticate_user_login(
        db, body.username, body.password, settings=settings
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
    payload, access_token, new_refresh = refresh_user_session(db, raw_refresh, settings=settings)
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
    res = logout_user_session(db, raw_refresh)
    clear_auth_cookies(response, settings)
    return res
