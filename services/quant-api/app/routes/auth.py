"""Multi-user authentication routes (Register / Login / Check-Username / Me / Logout)."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth.security import (
    AuthUser,
    create_access_token,
    create_user_account,
    ensure_user_risk_book,
    get_current_user,
    verify_password,
)
from app.schemas import LoginRequest, RegisterRequest
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/check-username")
def check_username(
    username: str = Query(..., min_length=1, max_length=64),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, object]:
    """Real-time username availability & format validation for registration form."""
    clean = username.strip().lower()
    if len(clean) < 3 or len(clean) > 32:
        return {
            "username": clean,
            "available": False,
            "valid": False,
            "message": "用户名长度需在 3~32 位之间",
        }
    if not re.fullmatch(r"[a-z0-9_.-]+", clean):
        return {
            "username": clean,
            "available": False,
            "valid": False,
            "message": "仅支持英文字母、数字、下划线或点号",
        }
    existing = db.fetchone_dict("SELECT user_id FROM users WHERE username = ?", [clean])
    if existing:
        return {
            "username": clean,
            "available": False,
            "valid": True,
            "message": "该用户名已被注册，请更换一个",
        }
    return {
        "username": clean,
        "available": True,
        "valid": True,
        "message": "该用户名可以使用",
    }


@router.post("/register")
def register(body: RegisterRequest, db: DuckDBClient = Depends(get_db)) -> dict[str, object]:
    user = create_user_account(db, body.username, body.password, body.display_name)
    token = create_access_token(user)
    return {"access_token": token, "token_type": "bearer", "user": user.model_dump()}


@router.post("/login")
def login(body: LoginRequest, db: DuckDBClient = Depends(get_db)) -> dict[str, object]:
    clean_user = body.username.strip().lower()
    row = db.fetchone_dict(
        "SELECT user_id, username, display_name, password_hash, role FROM users WHERE username = ?",
        [clean_user],
    )
    if not row or not verify_password(body.password, str(row["password_hash"])):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")

    db.execute(
        "UPDATE users SET last_login_at = ? WHERE user_id = ?",
        [datetime.now(UTC).replace(tzinfo=None), row["user_id"]],
    )
    ensure_user_risk_book(db, str(row["user_id"]), seed_demo=(clean_user == "trader"))
    user = AuthUser(
        user_id=str(row["user_id"]),
        username=str(row["username"]),
        display_name=str(row["display_name"]),
        role=str(row["role"]),
    )
    token = create_access_token(user)
    return {"access_token": token, "token_type": "bearer", "user": user.model_dump()}


@router.get("/me")
def me(user: AuthUser = Depends(get_current_user)) -> dict[str, object]:
    return {"user": user.model_dump()}


@router.post("/logout")
def logout() -> dict[str, str]:
    return {"status": "ok", "message": "已安全退出登录（客户端清除本地令牌）"}
