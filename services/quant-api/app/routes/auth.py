"""Multi-user authentication routes (Register / Login / Check-Username / Me / Logout)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.auth.security import AuthUser, get_current_user
from app.domains.auth.service import (
    authenticate_user_login,
    check_username_availability,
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
def register(body: RegisterRequest, db: DuckDBClient = Depends(get_db)) -> dict[str, object]:
    return register_trader_account(db, body.username, body.password, body.display_name)


@router.post("/login", response_model=AuthTokenResponse)
def login(body: LoginRequest, db: DuckDBClient = Depends(get_db)) -> dict[str, object]:
    return authenticate_user_login(db, body.username, body.password)


@router.get("/me", response_model=AuthMeResponse)
def me(user: AuthUser = Depends(get_current_user)) -> dict[str, object]:
    return {"user": user.model_dump()}


@router.post("/logout", response_model=LogoutResponse)
def logout() -> dict[str, str]:
    return {"status": "ok", "message": "已安全退出登录（客户端清除本地令牌）"}
