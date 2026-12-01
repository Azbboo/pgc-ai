"""Authentication domain service (username validation, credential login & token issuance)."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from fastapi import HTTPException, status

from app.auth.security import (
    AuthUser,
    create_access_token,
    create_user_account,
    ensure_user_risk_book,
    issue_refresh_token,
    revoke_refresh_token,
    rotate_refresh_token,
    verify_password,
)
from app.config import Settings
from app.storage.duckdb_client import DuckDBClient


def check_username_availability(db: DuckDBClient, username: str) -> dict[str, object]:
    """Validate username format and uniqueness for registration UX."""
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


def register_trader_account(
    db: DuckDBClient,
    username: str,
    password: str,
    display_name: str | None = None,
    settings: Settings | None = None,
) -> tuple[dict[str, object], str, str]:
    user = create_user_account(db, username, password, display_name)
    token = create_access_token(user, settings)
    refresh_token = issue_refresh_token(db, user.user_id, settings)
    return (
        {"access_token": token, "token_type": "bearer", "user": user.model_dump()},
        token,
        refresh_token,
    )


def authenticate_user_login(
    db: DuckDBClient,
    username: str,
    password: str,
    settings: Settings | None = None,
) -> tuple[dict[str, object], str, str]:
    clean_user = username.strip().lower()
    row = db.fetchone_dict(
        "SELECT user_id, username, display_name, password_hash, role FROM users WHERE username = ?",
        [clean_user],
    )
    if not row or not verify_password(password, str(row["password_hash"])):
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
    token = create_access_token(user, settings)
    refresh_token = issue_refresh_token(db, user.user_id, settings)
    return (
        {"access_token": token, "token_type": "bearer", "user": user.model_dump()},
        token,
        refresh_token,
    )


def refresh_user_session(
    db: DuckDBClient,
    raw_refresh_token: str,
    settings: Settings | None = None,
) -> tuple[dict[str, object], str, str]:
    user, access_token, new_refresh = rotate_refresh_token(db, raw_refresh_token, settings)
    return (
        {"access_token": access_token, "token_type": "bearer", "user": user.model_dump()},
        access_token,
        new_refresh,
    )


def logout_user_session(db: DuckDBClient, raw_refresh_token: str | None) -> dict[str, str]:
    revoke_refresh_token(db, raw_refresh_token)
    return {"status": "ok", "message": "已安全退出登录并吊销会话凭证"}
