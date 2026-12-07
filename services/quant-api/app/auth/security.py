"""FastAPI authentication dependencies, session revocation checks & Redis auth cache."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth.provisioning import (
    create_user_account,
    default_demo_slots,
    default_demo_trade_logs,
    default_empty_slots,
    ensure_bootstrap_admin,
    ensure_default_membership,
    ensure_demo_user,
    ensure_user_risk_book,
)
from app.auth.session_tokens import (
    ACCESS_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    AuthUser,
    clear_auth_cookies,
    create_access_token,
    decode_access_token,
    decode_access_token_claims,
    hash_password,
    issue_refresh_token,
    resolve_user_plan_code,
    revoke_refresh_token,
    rotate_refresh_token,
    set_auth_cookies,
    verify_password,
)
from app.config import Settings, get_settings
from app.domains.audit.presence import record_user_activity
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient, get_db

_bearer = HTTPBearer(auto_error=False)

__all__ = [
    "ACCESS_COOKIE_NAME",
    "REFRESH_COOKIE_NAME",
    "AuthUser",
    "clear_auth_cookies",
    "create_access_token",
    "create_user_account",
    "decode_access_token",
    "decode_access_token_claims",
    "default_demo_slots",
    "default_demo_trade_logs",
    "default_empty_slots",
    "ensure_bootstrap_admin",
    "ensure_default_membership",
    "ensure_demo_user",
    "ensure_user_risk_book",
    "extract_current_session_id",
    "get_current_user",
    "get_optional_user",
    "hash_password",
    "invalidate_user_auth_cache",
    "issue_refresh_token",
    "require_admin",
    "resolve_user_plan_code",
    "revoke_refresh_token",
    "revoke_session_id_in_redis",
    "rotate_refresh_token",
    "set_auth_cookies",
    "verify_password",
    "verify_token_session",
]


def invalidate_user_auth_cache(user_id: str, rt: RedisRuntime | None = None) -> None:
    runtime = rt or get_redis_runtime()
    runtime.invalidate_auth_cache(user_id)


def revoke_session_id_in_redis(
    session_id: str,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> None:
    if not session_id or not session_id.strip():
        return
    cfg = settings or get_settings()
    runtime = rt or get_redis_runtime(cfg)
    runtime.revoke_session_id(session_id, ttl_seconds=max(60, cfg.jwt_expire_minutes * 60))


def _resolve_plan_exp_iso(db: DuckDBClient, user_id: str) -> str | None:
    try:
        row = db.fetchone_dict(
            "SELECT status, expires_at FROM user_memberships WHERE user_id = ?",
            [user_id],
        )
        if not row or str(row.get("status") or "ACTIVE").upper() != "ACTIVE":
            return None
        exp = row.get("expires_at")
        if exp is None:
            return None
        return exp.isoformat() if isinstance(exp, datetime) else str(exp)
    except Exception:
        return None


def _load_live_auth_record(db: DuckDBClient, user_id: str) -> dict[str, Any] | None:
    row = db.fetchone_dict(
        """
        SELECT user_id, username, display_name, role, status, token_version,
               must_change_password, email, phone
        FROM users
        WHERE user_id = ?
        """,
        [user_id],
    )
    if not row:
        return None
    uid = str(row["user_id"])
    return {
        "user_id": uid,
        "username": str(row["username"]),
        "display_name": str(row["display_name"]),
        "role": str(row.get("role") or "trader"),
        "status": str(row.get("status") or "active"),
        "token_version": int(row.get("token_version") or 1),
        "must_change_password": bool(row.get("must_change_password") or False),
        "email": row.get("email"),
        "phone": row.get("phone"),
        "plan_code": resolve_user_plan_code(db, uid),
        "plan_expires_at": _resolve_plan_exp_iso(db, uid),
    }


def verify_token_session(
    db: DuckDBClient,
    raw_token: str,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> tuple[AuthUser, int, str] | None:
    """Validate JWT signature, `sid` blacklist, `status == 'active'`, and `ver == token_version`."""
    cfg = settings or get_settings()
    claims = decode_access_token_claims(raw_token, cfg)
    if claims is None:
        return None
    token_user, token_ver, sid = claims
    runtime = rt or get_redis_runtime(cfg)

    if sid and runtime.is_session_revoked(sid):
        return None

    cached = runtime.get_auth_cache(token_user.user_id)
    if cached is None:
        cached = _load_live_auth_record(db, token_user.user_id)
        if cached is None:
            return None
        runtime.set_auth_cache(token_user.user_id, cached, ttl_seconds=60.0)

    status_val = str(cached["status"] if cached.get("status") is not None else "active").strip().lower()
    if status_val != "active":
        return None
    raw_cached_ver = cached.get("token_version")
    if raw_cached_ver is None or isinstance(raw_cached_ver, bool):
        return None
    if int(raw_cached_ver) != token_ver:
        return None

    plan_code = str(cached.get("plan_code") or "free")
    raw_plan_exp = cached.get("plan_expires_at")
    if raw_plan_exp and plan_code != "free":
        try:
            exp_dt = datetime.fromisoformat(str(raw_plan_exp).replace("Z", "+00:00"))
            if exp_dt.tzinfo is not None:
                exp_dt = exp_dt.astimezone(UTC).replace(tzinfo=None)
            if exp_dt <= datetime.now(UTC).replace(tzinfo=None):
                plan_code = "free"
        except Exception:
            pass

    live_user = AuthUser(
        user_id=str(cached["user_id"]),
        username=str(cached["username"]),
        display_name=str(cached["display_name"]),
        role=str(cached.get("role") or "trader"),
        status=str(cached.get("status") or "active"),
        must_change_password=bool(cached.get("must_change_password") or False),
        email=cached.get("email"),
        phone=cached.get("phone"),
        plan_code=plan_code,
    )
    return live_user, token_ver, sid


def extract_current_session_id(request: Request, settings: Settings | None = None) -> str:
    """Extract caller's active JWT `sid` from Authorization header or HttpOnly access cookie."""
    raw_token: str | None = None
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        raw_token = auth_header.split(" ", 1)[1].strip()
    if not raw_token:
        raw_token = request.cookies.get(ACCESS_COOKIE_NAME)
    if not raw_token:
        return ""
    claims = decode_access_token_claims(raw_token, settings or get_settings())
    return claims[2] if claims is not None else ""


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

    rt = get_redis_runtime(settings)
    verified = verify_token_session(db, raw_token, settings, rt)
    if verified is None:
        return None
    user, _ver, _sid = verified
    record_user_activity(db, user.user_id, rt=rt, settings=settings)
    return user


def get_current_user(user: AuthUser | None = Depends(get_optional_user)) -> AuthUser:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="请先登录账号以继续操作",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_admin(
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthUser:
    if hasattr(db, "fetchone_dict"):
        row = db.fetchone_dict(
            "SELECT role, status FROM users WHERE user_id = ?",
            [user.user_id],
        )
        if not row or str(row.get("status") or "active") != "active" or str(row.get("role") or "") != "admin":
            if row and str(row.get("role") or "") != user.role:
                get_redis_runtime(settings).invalidate_auth_cache(user.user_id)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="该操作仅限平台管理员执行",
            )
        if user.role != "admin":
            get_redis_runtime(settings).invalidate_auth_cache(user.user_id)
            return user.model_copy(update={"role": "admin"})
        return user
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="该操作仅限平台管理员执行",
        )
    return user
