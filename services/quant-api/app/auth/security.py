"""Argon2 password hashing, JWT HS256 auth, and multi-user DuckDB helpers."""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.storage.duckdb_client import DuckDBClient, get_db

_hasher = PasswordHasher()
_bearer = HTTPBearer(auto_error=False)

ACCESS_COOKIE_NAME = "pgc_access_token"
REFRESH_COOKIE_NAME = "pgc_refresh_token"


class AuthUser(BaseModel):
    user_id: str
    username: str
    display_name: str
    role: str = "trader"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, Exception):
        return False


def create_access_token(user: AuthUser, settings: Settings | None = None) -> str:
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": user.user_id,
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=cfg.jwt_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, cfg.jwt_secret_key.get_secret_value(), algorithm=cfg.jwt_algorithm)


def decode_access_token(token: str, settings: Settings | None = None) -> AuthUser | None:
    cfg = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            cfg.jwt_secret_key.get_secret_value(),
            algorithms=[cfg.jwt_algorithm],
        )
        return AuthUser(
            user_id=str(payload["sub"]),
            username=str(payload["username"]),
            display_name=str(payload.get("display_name", payload["username"])),
            role=str(payload.get("role", "trader")),
        )
    except Exception:
        return None


def default_empty_slots() -> list[dict[str, Any]]:
    return [
        {
            "slot_idx": idx,
            "symbol": "",
            "name": "",
            "theme": "",
            "trig": 0.0,
            "stop": 0.0,
            "target": 0.0,
            "planned_pct": 0.0,
            "note": "",
            "status": "EMPTY",
            "locked_at": None,
        }
        for idx in range(5)
    ]


def default_demo_slots() -> list[dict[str, Any]]:
    slots = default_empty_slots()
    slots[0] = {
        "slot_idx": 0,
        "symbol": "600410.SH",
        "name": "华胜天成",
        "theme": "华为智算",
        "trig": 11.45,
        "stop": 10.68,
        "target": 13.80,
        "planned_pct": 20.0,
        "note": "MA5 缩量击球带低吸，破 10.68 无条件止损",
        "status": "WAITING",
        "locked_at": "2026-11-27T15:10:00",
    }
    slots[1] = {
        "slot_idx": 1,
        "symbol": "300502.SZ",
        "name": "新易盛",
        "theme": "光模块算力",
        "trig": 124.50,
        "stop": 118.00,
        "target": 146.00,
        "planned_pct": 15.0,
        "note": "北向+机构 6.28 亿锁仓，5日线分歧低吸",
        "status": "WAITING",
        "locked_at": "2026-11-27T15:12:00",
    }
    return slots


def default_demo_trade_logs() -> list[dict[str, Any]]:
    return [
        {
            "id": "log-01",
            "trade_date": "2026-11-06",
            "symbol": "688256.SH",
            "name": "寒武纪",
            "mode": "A_CORE_PULLBACK",
            "entry_price": 462.0,
            "exit_price": 506.0,
            "pnl_pct": 9.52,
            "note": "缩量回踩 5 日线低吸，主线半导体活口保护",
        },
        {
            "id": "log-02",
            "trade_date": "2026-11-11",
            "symbol": "600839.SH",
            "name": "四川长虹",
            "mode": "B_CHASE_LAGGARD",
            "entry_price": 14.85,
            "exit_price": 13.68,
            "pnl_pct": -7.88,
            "note": "午后高潮追跟风后排，次日低开闷杀",
        },
        {
            "id": "log-03",
            "trade_date": "2026-11-14",
            "symbol": "300502.SZ",
            "name": "新易盛",
            "mode": "A_CORE_PULLBACK",
            "entry_price": 116.4,
            "exit_price": 128.2,
            "pnl_pct": 10.14,
            "note": "机构龙虎榜净买后次日早盘分歧低吸",
        },
        {
            "id": "log-04",
            "trade_date": "2026-11-19",
            "symbol": "603366.SH",
            "name": "日出东方",
            "mode": "B_CHASE_LAGGARD",
            "entry_price": 13.80,
            "exit_price": 12.15,
            "pnl_pct": -11.96,
            "note": "玄学字辈 3.8x 天量顶盲目接力吃大面",
        },
        {
            "id": "log-05",
            "trade_date": "2026-11-24",
            "symbol": "600410.SH",
            "name": "华胜天成",
            "mode": "A_CORE_PULLBACK",
            "entry_price": 10.92,
            "exit_price": 12.18,
            "pnl_pct": 11.54,
            "note": "首阴缩量 62% 守住 MA5 低吸，次日弱转强板",
        },
        {
            "id": "log-06",
            "trade_date": "2026-11-26",
            "symbol": "300703.SZ",
            "name": "创源股份",
            "mode": "B_CHASE_LAGGARD",
            "entry_price": 19.60,
            "exit_price": 18.42,
            "pnl_pct": -6.02,
            "note": "14:20 情绪高潮追午后补涨首板，次日兑现",
        },
    ]


def ensure_user_risk_book(db: DuckDBClient, user_id: str, seed_demo: bool = False) -> None:
    existing = db.fetchone_dict("SELECT user_id FROM user_risk_book WHERE user_id = ?", [user_id])
    if existing:
        return
    slots = default_demo_slots() if seed_demo else default_empty_slots()
    logs = default_demo_trade_logs() if seed_demo else []
    db.execute(
        """
        INSERT INTO user_risk_book (user_id, sop_regime, sop_theme, sop_picks_json, slots_json, trade_logs_json)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            user_id,
            "主升强分歧·去弱留强（控仓<=50%，严禁追午后后排）",
            "芯片半导体 + 华为智算 + CPO光模块",
            json.dumps(["600410.SH", "300502.SZ", "688256.SH"], ensure_ascii=False),
            json.dumps(slots, ensure_ascii=False),
            json.dumps(logs, ensure_ascii=False),
        ],
    )


def ensure_demo_user(db: DuckDBClient) -> AuthUser:
    row = db.fetchone_dict(
        "SELECT user_id, username, display_name, role FROM users WHERE username = ?",
        ["trader"],
    )
    if row:
        ensure_user_risk_book(db, row["user_id"], seed_demo=True)
        return AuthUser(**row)

    uid = "user-demo-trader"
    db.execute(
        """
        INSERT INTO users (user_id, username, display_name, password_hash, role)
        VALUES (?, ?, ?, ?, ?)
        """,
        [uid, "trader", "主线交易员(演示)", hash_password("pgc2026"), "trader"],
    )
    ensure_user_risk_book(db, uid, seed_demo=True)
    return AuthUser(user_id=uid, username="trader", display_name="主线交易员(演示)", role="trader")


def create_user_account(
    db: DuckDBClient, username: str, password: str, display_name: str | None = None
) -> AuthUser:
    clean_user = username.strip().lower()
    if len(clean_user) < 3 or len(clean_user) > 32:
        raise HTTPException(status_code=400, detail="用户名长度需在 3~32 位之间")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="密码长度至少 6 位")
    existing = db.fetchone_dict("SELECT user_id FROM users WHERE username = ?", [clean_user])
    if existing:
        raise HTTPException(status_code=409, detail="该用户名已被注册")

    uid = str(uuid.uuid4())
    dn = (display_name or clean_user).strip()[:32]
    db.execute(
        """
        INSERT INTO users (user_id, username, display_name, password_hash, role)
        VALUES (?, ?, ?, ?, 'trader')
        """,
        [uid, clean_user, dn, hash_password(password)],
    )
    ensure_user_risk_book(db, uid, seed_demo=False)
    return AuthUser(user_id=uid, username=clean_user, display_name=dn, role="trader")


def ensure_bootstrap_admin(db: DuckDBClient, settings: Settings | None = None) -> AuthUser | None:
    """Create or promote a configured platform admin account without ever logging passwords."""
    cfg = settings or get_settings()
    uname = cfg.admin_bootstrap_username.strip().lower()
    raw_pwd = cfg.admin_bootstrap_password.get_secret_value().strip() if cfg.admin_bootstrap_password else ""
    if not uname or len(raw_pwd) < 8:
        return None
    row = db.fetchone_dict(
        "SELECT user_id, username, display_name, role FROM users WHERE username = ?",
        [uname],
    )
    if row:
        if row.get("role") != "admin":
            db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [row["user_id"]])
            row["role"] = "admin"
        ensure_user_risk_book(db, str(row["user_id"]), seed_demo=False)
        return AuthUser(**row)

    uid = f"admin-{uuid.uuid4()}"
    db.execute(
        """
        INSERT INTO users (user_id, username, display_name, password_hash, role)
        VALUES (?, ?, ?, ?, 'admin')
        """,
        [uid, uname, "平台管理员", hash_password(raw_pwd)],
    )
    ensure_user_risk_book(db, uid, seed_demo=False)
    return AuthUser(user_id=uid, username=uname, display_name="平台管理员", role="admin")


def _hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_refresh_token(
    db: DuckDBClient,
    user_id: str,
    settings: Settings | None = None,
) -> str:
    """Create a rotating refresh token and store only its SHA-256 hash in OLTP storage."""
    cfg = settings or get_settings()
    raw_token = secrets.token_urlsafe(48)
    now = datetime.now(UTC).replace(tzinfo=None)
    expires_at = now + timedelta(days=cfg.refresh_token_expire_days)
    db.execute(
        """
        INSERT INTO refresh_tokens (token_id, user_id, token_hash, expires_at, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        [str(uuid.uuid4()), user_id, _hash_refresh_token(raw_token), expires_at, now],
    )
    return raw_token


def rotate_refresh_token(
    db: DuckDBClient,
    raw_token: str,
    settings: Settings | None = None,
) -> tuple[AuthUser, str, str]:
    """Validate, revoke old refresh token, and issue a fresh (access_token, refresh_token) pair."""
    if not raw_token or not raw_token.strip():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="刷新凭证缺失，请重新登录")
    cfg = settings or get_settings()
    now = datetime.now(UTC).replace(tzinfo=None)
    row = db.fetchone_dict(
        """
        SELECT token_id, user_id, expires_at, revoked_at
        FROM refresh_tokens
        WHERE token_hash = ?
        """,
        [_hash_refresh_token(raw_token.strip())],
    )
    if not row or row.get("revoked_at") is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录状态已失效，请重新登录")

    exp = row.get("expires_at")
    if isinstance(exp, str):
        exp = datetime.fromisoformat(exp)
    if exp is None or exp <= now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录状态已过期，请重新登录")

    db.execute("UPDATE refresh_tokens SET revoked_at = ? WHERE token_id = ?", [now, row["token_id"]])
    u_row = db.fetchone_dict(
        "SELECT user_id, username, display_name, role FROM users WHERE user_id = ?",
        [row["user_id"]],
    )
    if not u_row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不存在或已注销")

    user = AuthUser(
        user_id=str(u_row["user_id"]),
        username=str(u_row["username"]),
        display_name=str(u_row["display_name"]),
        role=str(u_row.get("role") or "trader"),
    )
    new_access = create_access_token(user, cfg)
    new_refresh = issue_refresh_token(db, user.user_id, cfg)
    return user, new_access, new_refresh


def revoke_refresh_token(db: DuckDBClient, raw_token: str | None) -> None:
    if not raw_token or not raw_token.strip():
        return
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        "UPDATE refresh_tokens SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
        [now, _hash_refresh_token(raw_token.strip())],
    )


def set_auth_cookies(
    response: Response,
    access_token: str,
    refresh_token: str,
    settings: Settings | None = None,
) -> None:
    cfg = settings or get_settings()
    secure = cfg.resolved_cookie_secure()
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        httponly=True,
        secure=secure,
        samesite=cfg.cookie_samesite,
        max_age=cfg.jwt_expire_minutes * 60,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=secure,
        samesite=cfg.cookie_samesite,
        max_age=cfg.refresh_token_expire_days * 86400,
        path="/api/v1/auth",
    )


def clear_auth_cookies(response: Response, settings: Settings | None = None) -> None:
    cfg = settings or get_settings()
    secure = cfg.resolved_cookie_secure()
    response.delete_cookie(key=ACCESS_COOKIE_NAME, path="/", samesite=cfg.cookie_samesite, secure=secure)
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path="/api/v1/auth",
        samesite=cfg.cookie_samesite,
        secure=secure,
    )


def get_optional_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthUser | None:
    raw_token: str | None = None
    if credentials and credentials.credentials:
        raw_token = credentials.credentials
    else:
        cookie_tok = request.cookies.get(ACCESS_COOKIE_NAME)
        if cookie_tok:
            raw_token = cookie_tok
    if not raw_token:
        return None
    token_user = decode_access_token(raw_token, settings)
    if token_user is None:
        return None
    row = db.fetchone_dict(
        "SELECT user_id, username, display_name, role FROM users WHERE user_id = ?",
        [token_user.user_id],
    )
    if not row:
        return None
    return AuthUser(
        user_id=str(row["user_id"]),
        username=str(row["username"]),
        display_name=str(row["display_name"]),
        role=str(row.get("role") or "trader"),
    )


def get_current_user(user: AuthUser | None = Depends(get_optional_user)) -> AuthUser:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="请先登录账号以继续操作",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_admin(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="该操作仅限平台管理员执行",
        )
    return user
