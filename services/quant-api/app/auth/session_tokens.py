"""Password hashing, JWT HS256 claim handling, refresh token rotation & auth cookies."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException, Response, status
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.domains.admin.settings_store import guest_workspace_enabled
from app.domains.membership.schedule import get_membership, parse_datetime
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

_hasher = PasswordHasher()

ACCESS_COOKIE_NAME = "pgc_access_token"
REFRESH_COOKIE_NAME = "pgc_refresh_token"


class AuthUser(BaseModel):
    user_id: str
    username: str
    display_name: str
    role: str = "trader"
    status: str = "active"
    must_change_password: bool = False
    email: str | None = None
    phone: str | None = None
    plan_code: str = "free"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, Exception):
        return False


def create_access_token(
    user: AuthUser,
    settings: Settings | None = None,
    *,
    token_version: int = 1,
    session_id: str = "",
) -> str:
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    sid = str(session_id or "").strip() or str(uuid.uuid4())
    ver = max(1, int(token_version))
    payload = {
        "sub": user.user_id,
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "ver": ver,
        "sid": sid,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=cfg.jwt_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, cfg.jwt_secret_key.get_secret_value(), algorithm=cfg.jwt_algorithm)


def decode_session_claims(
    token: str, settings: Settings | None = None
) -> tuple[AuthUser, int, str, int | None] | None:
    cfg = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            cfg.jwt_secret_key.get_secret_value(),
            algorithms=[cfg.jwt_algorithm],
        )
        raw_ver = payload.get("ver")
        if raw_ver is None or isinstance(raw_ver, bool | float) or not isinstance(raw_ver, int):
            return None
        ver = int(raw_ver)
        if ver < 1:
            return None
        raw_sid = payload.get("sid")
        if not isinstance(raw_sid, str):
            return None
        sid = raw_sid.strip()
        if not sid:
            return None
        sub = str(payload.get("sub") or "").strip()
        username = str(payload.get("username") or "").strip()
        if not sub or not username:
            return None
        user = AuthUser(
            user_id=sub,
            username=username,
            display_name=str(payload.get("display_name", username)),
            role=str(payload.get("role", "trader")),
        )
        issued = payload.get("iat")
        return user, ver, sid, int(issued) if issued is not None else None
    except Exception:
        return None


def decode_access_token_claims(
    token: str, settings: Settings | None = None
) -> tuple[AuthUser, int, str] | None:
    claims = decode_session_claims(token, settings)
    return claims[:3] if claims is not None else None


def decode_access_token(token: str, settings: Settings | None = None) -> AuthUser | None:
    claims = decode_access_token_claims(token, settings)
    return claims[0] if claims is not None else None


def resolve_user_plan(db: DuckDBClient, user_id: str) -> tuple[str, str | None]:
    try:
        now = datetime.now(UTC).replace(tzinfo=None)
        row = get_membership(db, user_id, now)
        if not row or str(row.get("status") or "ACTIVE").upper() != "ACTIVE":
            return "free", None
        exp = parse_datetime(row.get("expires_at"))
        if exp is not None and exp <= now:
            return "free", None
        plan_code = str(row.get("plan_code") or "free").strip().lower()
        if plan_code == "free":
            return "free", None
        plan = db.fetchone_dict("SELECT enabled FROM membership_plans WHERE plan_code = ?", [plan_code])
        if not plan or not plan["enabled"]:
            return "free", None
        return plan_code, exp.isoformat() if exp else None
    except Exception:
        return "free", None


def resolve_user_plan_code(db: DuckDBClient, user_id: str) -> str:
    return resolve_user_plan(db, user_id)[0]


def _hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_refresh_token(
    db: DuckDBClient,
    user_id: str,
    settings: Settings | None = None,
    *,
    session_id: str | None = None,
    token_version: int | None = None,
    ip_address: str = "",
    user_agent: str = "",
    device_label: str = "",
) -> str:
    """Create a rotating refresh token with session metadata and store only its SHA-256 hash."""
    cfg = settings or get_settings()
    raw_token = secrets.token_urlsafe(48)
    now = datetime.now(UTC).replace(tzinfo=None)
    expires_at = now + timedelta(days=cfg.refresh_token_expire_days)
    sid = (session_id or "").strip() or str(uuid.uuid4())
    db.execute(
        """
        INSERT INTO refresh_tokens (
            token_id, user_id, token_hash, session_id, ip_address,
            user_agent, device_label, last_seen_at, expires_at, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            str(uuid.uuid4()),
            user_id,
            _hash_refresh_token(raw_token),
            sid,
            (ip_address or "")[:64],
            (user_agent or "")[:256],
            (device_label or "")[:96],
            now,
            expires_at,
            now,
        ],
    )
    if token_version is not None and int(token_version) >= 1:
        get_redis_runtime(cfg).set_session_token_version(
            sid,
            int(token_version),
            ttl_seconds=cfg.refresh_token_expire_days * 86400,
        )
    return raw_token


def rotate_refresh_token(
    db: DuckDBClient,
    raw_token: str,
    settings: Settings | None = None,
    *,
    ip_address: str = "",
    user_agent: str = "",
    device_label: str = "",
) -> tuple[AuthUser, str, str]:
    """Validate, revoke old refresh token (`ROTATED`), preserve `session_id`, and issue fresh tokens."""
    if not raw_token or not raw_token.strip():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="刷新凭证缺失，请重新登录")
    cfg = settings or get_settings()
    now = datetime.now(UTC).replace(tzinfo=None)
    row = db.execute_returning_one(
        """
        UPDATE refresh_tokens
        SET revoked_at = ?,
            revoke_reason = 'ROTATED'
        WHERE token_hash = ?
          AND revoked_at IS NULL
          AND expires_at > ?
        RETURNING token_id, user_id, session_id, ip_address, user_agent, device_label, expires_at
        """,
        [now, _hash_refresh_token(raw_token.strip()), now],
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录状态已失效，请重新登录")

    sid = str(row.get("session_id") or "").strip()
    if not sid:
        db.execute(
            "UPDATE refresh_tokens SET revoke_reason = 'SESSION_INVALID' WHERE token_id = ?",
            [row["token_id"]],
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="当前会话凭证无效，请重新登录")

    rt = get_redis_runtime(cfg)
    if rt.is_session_revoked(sid):
        db.execute(
            "UPDATE refresh_tokens SET revoke_reason = 'SESSION_REVOKED' WHERE token_id = ?",
            [row["token_id"]],
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="当前会话已被强制下线，请重新登录")

    u_row = db.fetchone_dict(
        """
        SELECT user_id, username, display_name, role, status, token_version,
               must_change_password, email, phone
        FROM users
        WHERE user_id = ?
        """,
        [row["user_id"]],
    )
    user_status = str(u_row["status"] if u_row and u_row.get("status") is not None else "active").strip().lower()
    raw_ver = u_row.get("token_version") if u_row else None
    if (
        not u_row
        or user_status != "active"
        or (row["user_id"] == "user-demo-trader" and not guest_workspace_enabled(db))
        or raw_ver is None
        or isinstance(raw_ver, bool)
        or int(raw_ver) < 1
    ):
        db.execute(
            "UPDATE refresh_tokens SET revoke_reason = 'ACCOUNT_DISABLED' WHERE token_id = ?",
            [row["token_id"]],
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不存在或已被禁用")

    uid = str(u_row["user_id"])
    token_ver = int(raw_ver)
    recorded_ver = rt.get_session_token_version(sid)
    if recorded_ver is not None and recorded_ver != token_ver:
        db.execute(
            "UPDATE refresh_tokens SET revoke_reason = 'TOKEN_VERSION_MISMATCH' WHERE token_id = ?",
            [row["token_id"]],
        )
        rt.revoke_session_id(sid, ttl_seconds=max(60, cfg.jwt_expire_minutes * 60))
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录状态已过期，请重新登录")

    user = AuthUser(
        user_id=uid,
        username=str(u_row["username"]),
        display_name=str(u_row["display_name"]),
        role=str(u_row.get("role") or "trader"),
        status=user_status,
        must_change_password=bool(u_row.get("must_change_password") or False),
        email=u_row.get("email"),
        phone=u_row.get("phone"),
        plan_code=resolve_user_plan_code(db, uid),
    )
    new_access = create_access_token(user, cfg, token_version=token_ver, session_id=sid)
    new_refresh = issue_refresh_token(
        db,
        user.user_id,
        cfg,
        session_id=sid,
        token_version=token_ver,
        ip_address=ip_address or str(row.get("ip_address") or ""),
        user_agent=user_agent or str(row.get("user_agent") or ""),
        device_label=device_label or str(row.get("device_label") or ""),
    )
    return user, new_access, new_refresh


def revoke_refresh_token(
    db: DuckDBClient,
    raw_token: str | None,
    *,
    reason: str = "LOGOUT",
) -> dict[str, Any] | None:
    if not raw_token or not raw_token.strip():
        return None
    token_hash = _hash_refresh_token(raw_token.strip())
    row = db.fetchone_dict(
        "SELECT token_id, user_id, session_id FROM refresh_tokens WHERE token_hash = ? AND revoked_at IS NULL",
        [token_hash],
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        "UPDATE refresh_tokens SET revoked_at = ?, revoke_reason = ? WHERE token_hash = ? AND revoked_at IS NULL",
        [now, reason[:64], token_hash],
    )
    return row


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
