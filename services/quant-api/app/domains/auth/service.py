"""Authentication domain service (public config, invite gate, rate-limited login & session lifecycle)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, status

from app.auth.security import (
    AuthUser,
    create_access_token,
    create_user_account,
    decode_access_token_claims,
    ensure_default_membership,
    ensure_user_risk_book,
    issue_refresh_token,
    resolve_user_plan_code,
    revoke_refresh_token,
    revoke_session_id_in_redis,
    rotate_refresh_token,
    verify_password,
)
from app.config import Settings, get_settings
from app.domains.admin.settings_store import (
    get_public_auth_config,
    get_registration_mode,
    guest_workspace_enabled,
)
from app.domains.audit.logger import write_audit_log, write_login_event
from app.domains.audit.presence import record_user_activity
from app.domains.auth.helpers import (
    clear_login_rate_limits,
    consume_invite_code,
    consume_login_rate_limits,
    is_unique_violation,
    validate_registration_inputs,
)
from app.domains.membership.trial import grant_on_signup
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient


def get_public_auth_config_payload(db: DuckDBClient) -> dict[str, object]:
    return get_public_auth_config(db)


def check_username_availability(db: DuckDBClient, username: str, *, ip_address: str = "") -> dict[str, object]:
    """Validate username format and uniqueness for registration UX."""
    allowed, _, retry = get_redis_runtime().consume_sliding_window(
        f"pgc:auth:username:{ip_address}", limit=30, window_seconds=60
    )
    if not allowed:
        raise HTTPException(429, "查询过于频繁，请稍后再试", headers={"Retry-After": str(retry)})
    if get_registration_mode(db) != "open":
        raise HTTPException(403, "当前不开放用户名查询")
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
    *,
    invite_code: str | None = None,
    settings: Settings | None = None,
    ip_address: str = "",
    user_agent: str = "",
    device_label: str = "",
) -> tuple[dict[str, object], str, str]:
    cfg = settings or get_settings()
    clean_user = username.strip().lower()
    mode = get_registration_mode(db)

    if mode == "closed":
        write_audit_log(
            db,
            category="auth",
            action="register",
            actor_username=clean_user,
            outcome="DENIED",
            ip_address=ip_address,
            detail={"reason": "REGISTRATION_CLOSED"},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="当前已关闭公开注册，请联系管理员开通账号",
        )

    validate_registration_inputs(clean_user, password)

    sid = str(uuid.uuid4())
    try:
        with db.oltp_transaction() as tx:
            # A configuration change between form load and submit must never widen access.
            if get_registration_mode(tx) != mode:
                raise HTTPException(409, "注册方式已更新，请刷新后再试")
            if mode == "invite_only":
                consume_invite_code(tx, invite_code, clean_user, ip_address=ip_address)
            user = create_user_account(tx, username, password, display_name)
            trial_days = grant_on_signup(tx, user.user_id, datetime.now(UTC).replace(tzinfo=None))
            if trial_days:
                user = user.model_copy(update={"plan_code": "pro"})
            token = create_access_token(user, cfg, token_version=1, session_id=sid)
            refresh_token = issue_refresh_token(
                tx,
                user.user_id,
                cfg,
                session_id=sid,
                token_version=1,
                ip_address=ip_address,
                user_agent=user_agent,
                device_label=device_label,
            )
    except Exception as exc:
        duplicate = is_unique_violation(exc) or (
            isinstance(exc, HTTPException) and exc.status_code == 409 and exc.detail == "用户名已存在"
        )
        reason = "USERNAME_EXISTS" if duplicate else "REGISTRATION_FAILED"
        if isinstance(exc, HTTPException) and mode == "invite_only" and exc.status_code == 400:
            reason = "INVALID_INVITE_CODE" if invite_code else "INVITE_REQUIRED"
        write_audit_log(
            db,
            category="auth",
            action="register",
            actor_username=clean_user,
            outcome="DENIED" if reason.endswith(("CODE", "REQUIRED")) else "FAILED",
            ip_address=ip_address,
            detail={"reason": reason},
        )
        if duplicate:
            raise HTTPException(status_code=409, detail="用户名已存在") from exc
        raise
    write_login_event(
        db,
        user_id=user.user_id,
        username=user.username,
        outcome="SUCCESS",
        ip_address=ip_address,
        device_label=device_label,
        user_agent=user_agent,
    )
    write_audit_log(
        db,
        category="auth",
        action="register",
        actor_user_id=user.user_id,
        actor_username=user.username,
        resource_type="user",
        resource_id=user.user_id,
        outcome="SUCCESS",
        ip_address=ip_address,
        detail={"registration_mode": mode, "device_label": device_label, "trial_days": trial_days},
    )
    record_user_activity(db, user.user_id, settings=cfg, force=True)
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
    *,
    ip_address: str = "",
    user_agent: str = "",
    device_label: str = "",
) -> tuple[dict[str, object], str, str]:
    cfg = settings or get_settings()
    rt = get_redis_runtime(cfg)
    clean_user = username.strip().lower()

    allowed, retry_after = consume_login_rate_limits(rt, cfg, ip_address, clean_user)
    if not allowed:
        write_login_event(
            db,
            username=clean_user,
            outcome="FAILED",
            failure_reason="RATE_LIMITED",
            ip_address=ip_address,
            device_label=device_label,
            user_agent=user_agent,
        )
        write_audit_log(
            db,
            category="auth",
            action="login_failed",
            actor_username=clean_user,
            outcome="RATE_LIMITED",
            ip_address=ip_address,
            detail={"failure_reason": "RATE_LIMITED", "retry_after": retry_after},
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"登录失败次数过多，请在 {retry_after} 秒后再试",
            headers={"Retry-After": str(retry_after)},
        )

    row = db.fetchone_dict(
        """
        SELECT user_id, username, display_name, password_hash, role, status,
               token_version, must_change_password, email, phone
        FROM users
        WHERE username = ?
        """,
        [clean_user],
    )
    if not row:
        write_login_event(
            db,
            username=clean_user,
            outcome="FAILED",
            failure_reason="USER_NOT_FOUND",
            ip_address=ip_address,
            device_label=device_label,
            user_agent=user_agent,
        )
        write_audit_log(
            db,
            category="auth",
            action="login_failed",
            actor_username=clean_user,
            outcome="FAILED",
            ip_address=ip_address,
            detail={"failure_reason": "USER_NOT_FOUND"},
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")

    uid = str(row["user_id"])
    if uid == "user-demo-trader" and not guest_workspace_enabled(db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="私人工作台仅支持个人账号登录")
    user_status = str(row.get("status") or "active").lower()
    if user_status != "active":
        write_login_event(
            db,
            user_id=uid,
            username=clean_user,
            outcome="FAILED",
            failure_reason="ACCOUNT_DISABLED",
            ip_address=ip_address,
            device_label=device_label,
            user_agent=user_agent,
        )
        write_audit_log(
            db,
            category="auth",
            action="login_failed",
            actor_user_id=uid,
            actor_username=clean_user,
            outcome="DENIED",
            ip_address=ip_address,
            detail={"failure_reason": "ACCOUNT_DISABLED"},
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="该账号已被禁用，请联系管理员")

    if not verify_password(password, str(row["password_hash"])):
        write_login_event(
            db,
            user_id=uid,
            username=clean_user,
            outcome="FAILED",
            failure_reason="BAD_PASSWORD",
            ip_address=ip_address,
            device_label=device_label,
            user_agent=user_agent,
        )
        write_audit_log(
            db,
            category="auth",
            action="login_failed",
            actor_user_id=uid,
            actor_username=clean_user,
            outcome="FAILED",
            ip_address=ip_address,
            detail={"failure_reason": "BAD_PASSWORD"},
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")

    clear_login_rate_limits(rt, ip_address, clean_user)
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        "UPDATE users SET last_login_at = ?, last_active_at = ? WHERE user_id = ?",
        [now, now, uid],
    )
    ensure_user_risk_book(db, uid, seed_demo=(clean_user == "trader"))
    ensure_default_membership(db, uid)
    plan_code = resolve_user_plan_code(db, uid)

    token_ver = int(row.get("token_version") or 1)
    sid = str(uuid.uuid4())
    user = AuthUser(
        user_id=uid,
        username=str(row["username"]),
        display_name=str(row["display_name"]),
        role=str(row.get("role") or "trader"),
        status=user_status,
        must_change_password=bool(row.get("must_change_password") or False),
        email=row.get("email"),
        phone=row.get("phone"),
        plan_code=plan_code,
    )
    token = create_access_token(user, cfg, token_version=token_ver, session_id=sid)
    refresh_token = issue_refresh_token(
        db,
        user.user_id,
        cfg,
        session_id=sid,
        token_version=token_ver,
        ip_address=ip_address,
        user_agent=user_agent,
        device_label=device_label,
    )
    write_login_event(
        db,
        user_id=user.user_id,
        username=user.username,
        outcome="SUCCESS",
        ip_address=ip_address,
        device_label=device_label,
        user_agent=user_agent,
    )
    write_audit_log(
        db,
        category="auth",
        action="login_success",
        actor_user_id=user.user_id,
        actor_username=user.username,
        resource_type="session",
        resource_id=sid,
        outcome="SUCCESS",
        ip_address=ip_address,
        detail={"device_label": device_label},
    )
    record_user_activity(db, user.user_id, rt=rt, settings=cfg, force=True)
    return (
        {"access_token": token, "token_type": "bearer", "user": user.model_dump()},
        token,
        refresh_token,
    )


def refresh_user_session(
    db: DuckDBClient,
    raw_refresh_token: str,
    settings: Settings | None = None,
    *,
    ip_address: str = "",
    user_agent: str = "",
    device_label: str = "",
) -> tuple[dict[str, object], str, str]:
    user, access_token, new_refresh = rotate_refresh_token(
        db,
        raw_refresh_token,
        settings,
        ip_address=ip_address,
        user_agent=user_agent,
        device_label=device_label,
    )
    record_user_activity(db, user.user_id, settings=settings)
    return (
        {"access_token": access_token, "token_type": "bearer", "user": user.model_dump()},
        access_token,
        new_refresh,
    )


def logout_user_session(
    db: DuckDBClient,
    raw_refresh_token: str | None,
    *,
    raw_access_token: str | None = None,
    ip_address: str = "",
    settings: Settings | None = None,
) -> dict[str, str]:
    cfg = settings or get_settings()
    rt = get_redis_runtime(cfg)
    revoked = revoke_refresh_token(db, raw_refresh_token, reason="LOGOUT")

    actor_uid = str(revoked["user_id"]) if revoked and revoked.get("user_id") else None
    actor_uname = ""
    sid = str(revoked["session_id"]) if revoked and revoked.get("session_id") else ""

    if raw_access_token:
        claims = decode_access_token_claims(raw_access_token, cfg)
        if claims is not None:
            token_user, _ver, token_sid = claims
            actor_uid = actor_uid or token_user.user_id
            actor_uname = token_user.username
            sid = sid or token_sid

    if sid:
        revoke_session_id_in_redis(sid, cfg, rt)
        now = datetime.now(UTC).replace(tzinfo=None)
        db.execute(
            "UPDATE refresh_tokens SET revoked_at = ?, revoke_reason = 'LOGOUT' WHERE session_id = ? AND revoked_at IS NULL",
            [now, sid],
        )
        if actor_uid:
            rt.publish_force_logout(actor_uid, session_id=sid, reason="已退出登录")

    if actor_uid:
        write_audit_log(
            db,
            category="auth",
            action="logout",
            actor_user_id=actor_uid,
            actor_username=actor_uname,
            resource_type="session",
            resource_id=sid,
            outcome="SUCCESS",
            ip_address=ip_address,
        )
    return {"status": "ok", "message": "已安全退出登录并吊销会话凭证"}
