"""Account self-service domain service (profile, password, active device sessions & membership)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status

from app.auth.security import (
    AuthUser,
    create_access_token,
    hash_password,
    invalidate_user_auth_cache,
    issue_refresh_token,
    resolve_user_plan_code,
    revoke_session_id_in_redis,
    verify_password,
)
from app.config import Settings, get_settings
from app.domains.audit.logger import write_audit_log
from app.domains.membership.entitlement import get_user_entitlement, get_user_usage_snapshot
from app.domains.membership.plans_service import list_plans
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _iso_or_none(val: Any) -> str | None:
    if val is None:
        return None
    return val.isoformat() if isinstance(val, datetime) else str(val)


def get_account_profile(db: DuckDBClient, user_id: str) -> dict[str, Any]:
    row = db.fetchone_dict(
        """
        SELECT user_id, username, display_name, role, status, must_change_password,
               email, phone, created_at, last_login_at, last_active_at
        FROM users
        WHERE user_id = ?
        """,
        [user_id],
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="账号不存在")
    uid = str(row["user_id"])
    return {
        "user_id": uid,
        "username": str(row["username"]),
        "display_name": str(row["display_name"]),
        "role": str(row.get("role") or "trader"),
        "status": str(row.get("status") or "active"),
        "must_change_password": bool(row.get("must_change_password") or False),
        "email": row.get("email"),
        "phone": row.get("phone"),
        "plan_code": resolve_user_plan_code(db, uid),
        "created_at": _iso_or_none(row.get("created_at")),
        "last_login_at": _iso_or_none(row.get("last_login_at")),
        "last_active_at": _iso_or_none(row.get("last_active_at")),
    }


def update_account_profile(
    db: DuckDBClient,
    user_id: str,
    *,
    display_name: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    ip_address: str = "",
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    cur = db.fetchone_dict(
        "SELECT username, display_name, email, phone FROM users WHERE user_id = ?",
        [user_id],
    )
    if not cur:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="账号不存在")

    next_dn = str(cur["display_name"])
    if display_name is not None:
        clean_dn = display_name.strip()
        if not clean_dn or len(clean_dn) > 32:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="昵称长度需在 1~32 位之间")
        next_dn = clean_dn

    next_email = cur.get("email")
    if email is not None:
        clean_email = email.strip()
        if not clean_email:
            next_email = None
        else:
            if len(clean_email) > 128 or not _EMAIL_RE.fullmatch(clean_email):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="邮箱格式不正确")
            next_email = clean_email

    next_phone = cur.get("phone")
    if phone is not None:
        clean_phone = phone.strip()
        if not clean_phone:
            next_phone = None
        else:
            if len(clean_phone) < 5 or len(clean_phone) > 32:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="联系方式长度需在 5~32 位之间")
            next_phone = clean_phone

    before = {
        "display_name": cur.get("display_name"),
        "email": cur.get("email"),
        "phone": cur.get("phone"),
    }
    after = {
        "display_name": next_dn,
        "email": next_email,
        "phone": next_phone,
    }
    db.execute(
        "UPDATE users SET display_name = ?, email = ?, phone = ? WHERE user_id = ?",
        [next_dn, next_email, next_phone, user_id],
    )
    invalidate_user_auth_cache(user_id, rt)
    write_audit_log(
        db,
        category="user_action",
        action="profile_update",
        actor_user_id=user_id,
        actor_username=str(cur["username"]),
        resource_type="user",
        resource_id=user_id,
        outcome="SUCCESS",
        ip_address=ip_address,
        before=before,
        after=after,
    )
    return get_account_profile(db, user_id)


def change_account_password(
    db: DuckDBClient,
    user: AuthUser,
    *,
    old_password: str,
    new_password: str,
    current_sid: str = "",
    ip_address: str = "",
    user_agent: str = "",
    device_label: str = "",
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> tuple[dict[str, Any], str, str]:
    user_id = user.user_id
    if len(new_password or "") < 6 or len(new_password) > 128:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="新密码长度需在 6~128 位之间")

    row = db.fetchone_dict(
        "SELECT username, password_hash FROM users WHERE user_id = ?",
        [user_id],
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="账号不存在")
    if not verify_password(old_password, str(row["password_hash"])):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="原密码输入错误")
    if new_password.strip() == old_password.strip():
        raise HTTPException(status_code=400, detail="新密码不能与当前密码相同，请重新设置。")

    new_hash = hash_password(new_password)
    cfg = settings or get_settings()
    runtime = rt or get_redis_runtime(cfg)
    now = datetime.now(UTC).replace(tzinfo=None)
    sid = str(uuid.uuid4())
    with db.oltp_transaction() as tx:
        changed = tx.execute_returning_one(
            """UPDATE users SET password_hash = ?, must_change_password = FALSE,
                      token_version = token_version + 1
               WHERE user_id = ? AND password_hash = ? RETURNING token_version""",
            [new_hash, user_id, row["password_hash"]],
        )
        if not changed:
            raise HTTPException(409, "密码已变更，请重新登录")
        version = int(changed["token_version"])
        sessions = tx.fetchall_dicts(
            "SELECT DISTINCT session_id FROM refresh_tokens WHERE user_id = ? AND revoked_at IS NULL",
            [user_id],
        )
        tx.execute(
            """UPDATE refresh_tokens SET revoked_at = ?, revoke_reason = 'PASSWORD_CHANGE'
               WHERE user_id = ? AND revoked_at IS NULL""",
            [now, user_id],
        )
        access = create_access_token(user, cfg, token_version=version, session_id=sid)
        refresh = issue_refresh_token(
            tx, user_id, cfg, session_id=sid, token_version=version,
            ip_address=ip_address, user_agent=user_agent, device_label=device_label,
        )

    invalidate_user_auth_cache(user_id, runtime)
    for session in sessions:
        old_sid = str(session["session_id"] or "").strip()
        if old_sid:
            revoke_session_id_in_redis(old_sid, cfg, runtime)
            if old_sid != current_sid:
                runtime.publish_force_logout(
                    user_id, session_id=old_sid, reason="账号密码已修改，请使用新密码重新登录",
                )
    write_audit_log(
        db,
        category="auth",
        action="password_change",
        actor_user_id=user_id,
        actor_username=str(row["username"]),
        resource_type="user",
        resource_id=user_id,
        outcome="SUCCESS",
        ip_address=ip_address,
        detail={"password_changed": True, "must_change_password": False},
    )
    return {"status": "ok", "message": "密码修改成功", "must_change_password": False}, access, refresh


def list_account_sessions(
    db: DuckDBClient,
    user_id: str,
    *,
    current_sid: str = "",
) -> dict[str, Any]:
    now = datetime.now(UTC).replace(tzinfo=None)
    rows = db.fetchall_dicts(
        """
        SELECT session_id, ip_address, device_label, user_agent, last_seen_at, created_at, expires_at
        FROM refresh_tokens
        WHERE user_id = ?
          AND revoked_at IS NULL
          AND expires_at > ?
        ORDER BY last_seen_at DESC, created_at DESC
        """,
        [user_id, now],
    )
    seen: set[str] = set()
    items: list[dict[str, Any]] = []
    for r in rows:
        sid = str(r.get("session_id") or "").strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)
        items.append(
            {
                "session_id": sid,
                "ip_address": str(r.get("ip_address") or ""),
                "device_label": str(r.get("device_label") or "未知设备"),
                "user_agent": str(r.get("user_agent") or ""),
                "last_seen_at": _iso_or_none(r.get("last_seen_at")),
                "created_at": _iso_or_none(r.get("created_at")),
                "expires_at": _iso_or_none(r.get("expires_at")),
                "is_current": bool(current_sid and sid == current_sid),
            }
        )
    return {"items": items, "sessions": items}


def kick_account_session(
    db: DuckDBClient,
    user_id: str,
    session_id: str,
    *,
    ip_address: str = "",
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    sid = (session_id or "").strip()
    now = datetime.now(UTC).replace(tzinfo=None)
    existing = db.fetchone_dict(
        """
        SELECT token_id
        FROM refresh_tokens
        WHERE user_id = ?
          AND session_id = ?
          AND revoked_at IS NULL
          AND expires_at > ?
        LIMIT 1
        """,
        [user_id, sid, now],
    )
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到对应的活跃登录会话")

    db.execute(
        """
        UPDATE refresh_tokens
        SET revoked_at = ?, revoke_reason = 'USER_KICK'
        WHERE user_id = ? AND session_id = ? AND revoked_at IS NULL
        """,
        [now, user_id, sid],
    )
    cfg = settings or get_settings()
    runtime = rt or get_redis_runtime(cfg)
    revoke_session_id_in_redis(sid, cfg, runtime)
    runtime.publish_force_logout(
        user_id,
        session_id=sid,
        reason="该设备会话已从安全中心强制下线",
    )
    write_audit_log(
        db,
        category="auth",
        action="session_revoked",
        actor_user_id=user_id,
        resource_type="session",
        resource_id=sid,
        outcome="SUCCESS",
        ip_address=ip_address,
    )
    return {"status": "ok", "session_id": sid, "revoked": True}


def get_account_membership_summary(
    db: DuckDBClient,
    user_id: str,
    *,
    role: str | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    ent = get_user_entitlement(db, user_id, role=role, rt=rt)
    usage = get_user_usage_snapshot(db, user_id, role=role, rt=rt)
    ledger_rows = db.fetchall_dicts(
        """
        SELECT ledger_id, action, from_plan, to_plan, delta_days, expires_after,
               source, ref_code_id, note, created_at
        FROM membership_ledger
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT 20
        """,
        [user_id],
    )
    ledger = [
        {
            "ledger_id": str(r["ledger_id"]),
            "action": str(r["action"]),
            "from_plan": r.get("from_plan"),
            "to_plan": str(r["to_plan"]),
            "delta_days": int(r.get("delta_days") or 0),
            "expires_after": _iso_or_none(r.get("expires_after")),
            "source": str(r.get("source") or ""),
            "ref_code_id": r.get("ref_code_id"),
            "note": str(r.get("note") or ""),
            "created_at": _iso_or_none(r.get("created_at")),
        }
        for r in ledger_rows
    ]
    return {
        **ent,
        "usage": usage,
        "ledger": ledger,
        "recent_ledger": ledger,
        "available_plans": list_plans(db, include_disabled=False),
    }
