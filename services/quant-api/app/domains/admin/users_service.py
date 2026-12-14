"""Admin Users & Soft-Control Domain Service (Feature #21)."""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta
from typing import Any

from fastapi import HTTPException, status

from app.auth.security import (
    AuthUser,
    create_user_account,
    hash_password,
    invalidate_user_auth_cache,
    revoke_session_id_in_redis,
)
from app.config import Settings, get_settings
from app.domains.admin.users_queries import (
    build_user_summary,
    fetch_user_or_404,
    get_admin_user_detail,
    list_admin_users,
    now_utc_naive,
    revoke_all_user_sessions,
    validate_optional_email,
    validate_optional_phone,
)
from app.domains.audit.logger import write_audit_log
from app.domains.membership.entitlement import invalidate_user_membership_caches
from app.domains.membership.plans_service import get_plan
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

__all__ = [
    "create_admin_user",
    "force_logout_user",
    "get_admin_user_detail",
    "kick_user_session",
    "list_admin_users",
    "patch_admin_user",
    "reset_user_password",
    "set_admin_user_status",
]


def create_admin_user(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    username: str,
    password: str,
    display_name: str | None = None,
    role: str = "trader",
    email: str | None = None,
    phone: str | None = None,
    plan_code: str | None = None,
    duration_days: int | None = None,
    must_change_password: bool = False,
    admin_note: str = "",
    ip_address: str = "",
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    clean_role = (role or "trader").strip().lower()
    if clean_role not in ("trader", "admin"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效的角色类型")
    clean_email = validate_optional_email(email)
    clean_phone = validate_optional_phone(phone)

    target_plan = (plan_code or "free").strip().lower()
    if target_plan != "free":
        plan_obj = get_plan(db, target_plan)
        if plan_obj is None or not plan_obj.get("enabled", True):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="指定的会员套餐不存在或未启用")

    created = create_user_account(db, username, password, display_name)
    uid = created.user_id
    clean_note = (admin_note or "").strip()[:512]
    db.execute(
        """
        UPDATE users
        SET role = ?, email = ?, phone = ?, must_change_password = ?, admin_note = ?
        WHERE user_id = ?
        """,
        [clean_role, clean_email, clean_phone, bool(must_change_password), clean_note, uid],
    )

    now = now_utc_naive()
    if target_plan != "free":
        days = max(1, int(duration_days or 30))
        exp_at = now + timedelta(days=days)
        db.execute(
            """
            INSERT OR REPLACE INTO user_memberships (
                user_id, plan_code, status, starts_at, expires_at, source, updated_at
            )
            VALUES (?, ?, 'ACTIVE', ?, ?, 'ADMIN_GRANT', ?)
            """,
            [uid, target_plan, now, exp_at, now],
        )
        db.execute(
            """
            INSERT INTO membership_ledger (
                ledger_id, user_id, action, from_plan, to_plan, delta_days, expires_after,
                source, ref_code_id, order_id, payment_channel, amount_cents,
                operator_user_id, note, created_at
            )
            VALUES (?, ?, 'GRANT', 'free', ?, ?, ?, 'ADMIN_GRANT', NULL, NULL, NULL, NULL, ?, ?, ?)
            """,
            [str(uuid.uuid4()), uid, target_plan, days, exp_at, actor.user_id, "管理员开户开通会员", now],
        )

    invalidate_user_membership_caches(uid, rt)
    summary = build_user_summary(db, uid, settings=settings, rt=rt)
    write_audit_log(
        db,
        category="admin_action",
        action="user_create",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        target_user_id=uid,
        resource_type="user",
        resource_id=uid,
        outcome="SUCCESS",
        ip_address=ip_address,
        before={},
        after={
            "user_id": uid,
            "username": summary["username"],
            "role": clean_role,
            "plan_code": summary["plan_code"],
            "must_change_password": bool(must_change_password),
        },
    )
    return summary


def patch_admin_user(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    user_id: str,
    display_name: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    role: str | None = None,
    admin_note: str | None = None,
    is_test: bool | None = None,
    ip_address: str = "",
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    cur = fetch_user_or_404(db, user_id)
    next_role = str(cur.get("role") or "trader")
    if role is not None:
        clean_role = role.strip().lower()
        if clean_role not in ("trader", "admin"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效的角色类型")
        if user_id == actor.user_id and clean_role != "admin":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不能降低当前登录管理员自身的角色")
        next_role = clean_role

    next_dn = str(cur.get("display_name") or cur["username"])
    if display_name is not None:
        clean_dn = display_name.strip()
        if not clean_dn or len(clean_dn) > 32:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="昵称长度需在 1~32 位之间")
        next_dn = clean_dn

    next_email = validate_optional_email(email) if email is not None else cur.get("email")
    next_phone = validate_optional_phone(phone) if phone is not None else cur.get("phone")
    next_note = admin_note.strip()[:512] if admin_note is not None else str(cur.get("admin_note") or "")

    before = {
        "display_name": cur.get("display_name"),
        "email": cur.get("email"),
        "phone": cur.get("phone"),
        "role": cur.get("role") or "trader",
        "admin_note": cur.get("admin_note") or "",
        "is_test": bool(cur.get("is_test")),
    }
    after = {
        "display_name": next_dn,
        "email": next_email,
        "phone": next_phone,
        "role": next_role,
        "admin_note": next_note,
        "is_test": bool(cur.get("is_test")) if is_test is None else is_test,
    }
    with db.oltp_transaction() as tx:
        tx.execute(
            """
            UPDATE users
            SET display_name = ?, email = ?, phone = ?, role = ?, admin_note = ?
            WHERE user_id = ?
            """,
            [next_dn, next_email, next_phone, next_role, next_note, user_id],
        )
        if is_test is True:
            tx.execute(
                """INSERT INTO admin_metric_exclusions(user_id,changed_by,recorded_at) VALUES (?,?,?)
                   ON CONFLICT(user_id) DO UPDATE SET changed_by=excluded.changed_by,recorded_at=excluded.recorded_at""",
                [user_id, actor.user_id, now_utc_naive()],
            )
        elif is_test is False:
            tx.execute("DELETE FROM admin_metric_exclusions WHERE user_id=?", [user_id])
    role_changed = next_role != str(cur.get("role") or "trader")
    if role_changed:
        invalidate_user_membership_caches(user_id, rt)
    else:
        invalidate_user_auth_cache(user_id, rt)

    write_audit_log(
        db,
        category="admin_action",
        action="role_change" if role_changed else "user_update",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        target_user_id=user_id,
        resource_type="user",
        resource_id=user_id,
        outcome="SUCCESS",
        ip_address=ip_address,
        before=before,
        after=after,
    )
    return build_user_summary(db, user_id, settings=settings, rt=rt)


def set_admin_user_status(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    user_id: str,
    target_status: str,
    reason: str = "",
    ip_address: str = "",
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    cur = fetch_user_or_404(db, user_id)
    clean_status = (target_status or "").strip().lower()
    if clean_status not in ("active", "disabled"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效的账号状态")
    if user_id == actor.user_id and clean_status == "disabled":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不能禁用当前登录的管理员账号")

    clean_reason = (reason or "").strip()[:256]
    now = now_utc_naive()
    before = {
        "status": str(cur.get("status") or "active"),
        "disabled_reason": cur.get("disabled_reason"),
        "token_version": int(cur.get("token_version") or 1),
    }

    if clean_status == "disabled":
        db.execute(
            "UPDATE users SET status = 'disabled', disabled_reason = ?, disabled_at = ? WHERE user_id = ?",
            [clean_reason, now, user_id],
        )
        new_ver, revoked_cnt = revoke_all_user_sessions(
            db,
            user_id,
            reason=clean_reason or "账号已被管理员禁用",
            revoke_tag="ACCOUNT_DISABLED",
            settings=settings,
            rt=rt,
            clear_presence=True,
        )
    else:
        db.execute(
            "UPDATE users SET status = 'active', disabled_reason = NULL, disabled_at = NULL WHERE user_id = ?",
            [user_id],
        )
        invalidate_user_auth_cache(user_id, rt)
        new_ver = int(cur.get("token_version") or 1)
        revoked_cnt = 0

    after = {
        "status": clean_status,
        "disabled_reason": clean_reason if clean_status == "disabled" else None,
        "token_version": new_ver,
        "revoked_sessions": revoked_cnt,
    }
    write_audit_log(
        db,
        category="admin_action",
        action="user_disable" if clean_status == "disabled" else "user_enable",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        target_user_id=user_id,
        resource_type="user",
        resource_id=user_id,
        outcome="SUCCESS",
        ip_address=ip_address,
        before=before,
        after=after,
    )
    return build_user_summary(db, user_id, settings=settings, rt=rt)


def force_logout_user(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    user_id: str,
    reason: str = "管理员强制下线，请重新登录",
    ip_address: str = "",
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    cur = fetch_user_or_404(db, user_id)
    old_ver = int(cur.get("token_version") or 1)
    clean_reason = (reason or "管理员强制下线，请重新登录").strip()[:256]
    new_ver, revoked_cnt = revoke_all_user_sessions(
        db,
        user_id,
        reason=clean_reason,
        revoke_tag="ADMIN_FORCE_LOGOUT",
        settings=settings,
        rt=rt,
        clear_presence=True,
    )
    write_audit_log(
        db,
        category="admin_action",
        action="user_force_logout",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        target_user_id=user_id,
        resource_type="user",
        resource_id=user_id,
        outcome="SUCCESS",
        ip_address=ip_address,
        before={"token_version": old_ver},
        after={"token_version": new_ver, "revoked_sessions": revoked_cnt, "reason": clean_reason},
    )
    return {
        "status": "ok",
        "user_id": user_id,
        "token_version": new_ver,
        "revoked_sessions": revoked_cnt,
    }


def kick_user_session(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    user_id: str,
    session_id: str,
    ip_address: str = "",
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    fetch_user_or_404(db, user_id)
    sid = (session_id or "").strip()
    now = now_utc_naive()
    existing = db.fetchone_dict(
        """
        SELECT token_id
        FROM refresh_tokens
        WHERE user_id = ? AND session_id = ? AND revoked_at IS NULL AND expires_at > ?
        LIMIT 1
        """,
        [user_id, sid, now],
    )
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到对应的活跃登录会话")

    db.execute(
        """
        UPDATE refresh_tokens
        SET revoked_at = ?, revoke_reason = 'ADMIN_KICK'
        WHERE user_id = ? AND session_id = ? AND revoked_at IS NULL
        """,
        [now, user_id, sid],
    )
    cfg = settings or get_settings()
    runtime = rt or get_redis_runtime(cfg)
    revoke_session_id_in_redis(sid, cfg, runtime)
    runtime.publish_force_logout(user_id, session_id=sid, reason="该设备会话已被管理员强制下线")

    write_audit_log(
        db,
        category="admin_action",
        action="session_revoked",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        target_user_id=user_id,
        resource_type="session",
        resource_id=sid,
        outcome="SUCCESS",
        ip_address=ip_address,
        before={"session_id": sid, "active": True},
        after={"session_id": sid, "active": False, "revoke_reason": "ADMIN_KICK"},
    )
    return {"status": "ok", "user_id": user_id, "session_id": sid, "revoked": True}


def reset_user_password(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    user_id: str,
    new_password: str | None = None,
    ip_address: str = "",
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    cur = fetch_user_or_404(db, user_id)
    generated: str | None = None
    if new_password is None:
        raw_pwd = f"Tmp!{secrets.token_urlsafe(9)}"
        generated = raw_pwd
    else:
        if len(new_password) < 6 or len(new_password) > 128:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="新密码长度需在 6~128 位之间")
        raw_pwd = new_password

    old_ver = int(cur.get("token_version") or 1)
    old_mcp = bool(cur.get("must_change_password") or False)
    db.execute(
        "UPDATE users SET password_hash = ?, must_change_password = TRUE WHERE user_id = ?",
        [hash_password(raw_pwd), user_id],
    )
    new_ver, revoked_cnt = revoke_all_user_sessions(
        db,
        user_id,
        reason="管理员已重置您的密码，请使用临时密码重新登录",
        revoke_tag="ADMIN_PASSWORD_RESET",
        settings=settings,
        rt=rt,
        clear_presence=True,
    )
    write_audit_log(
        db,
        category="admin_action",
        action="user_reset_password",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        target_user_id=user_id,
        resource_type="user",
        resource_id=user_id,
        outcome="SUCCESS",
        ip_address=ip_address,
        before={"must_change_password": old_mcp, "token_version": old_ver},
        after={
            "must_change_password": True,
            "token_version": new_ver,
            "revoked_sessions": revoked_cnt,
            "password_changed": True,
        },
    )
    return {
        "status": "ok",
        "user_id": user_id,
        "must_change_password": True,
        "generated_password": generated,
    }
