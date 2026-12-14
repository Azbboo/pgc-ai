"""Read/query & validation helpers for Admin Users Domain Service."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status

from app.auth.security import invalidate_user_auth_cache, revoke_session_id_in_redis
from app.config import Settings, get_settings
from app.domains.audit.presence import clear_user_presence, get_online_user_ids
from app.domains.membership.entitlement import (
    _parse_dt,
    get_user_entitlement,
    get_user_usage_snapshot,
)
from app.domains.membership.schedule import active_term
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def now_utc_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def iso_or_none(val: Any) -> str | None:
    if val is None:
        return None
    return val.isoformat() if isinstance(val, datetime) else str(val)


def validate_optional_email(email: str | None) -> str | None:
    if email is None:
        return None
    clean = email.strip()
    if not clean:
        return None
    if len(clean) > 128 or not _EMAIL_RE.fullmatch(clean):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="邮箱格式不正确")
    return clean


def validate_optional_phone(phone: str | None) -> str | None:
    if phone is None:
        return None
    clean = phone.strip()
    if not clean:
        return None
    if len(clean) < 5 or len(clean) > 32:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="联系方式长度需在 5~32 位之间")
    return clean


def _load_plan_enabled_map(db: DuckDBClient) -> dict[str, bool]:
    rows = db.fetchall_dicts("SELECT plan_code, enabled FROM membership_plans")
    out = {"free": True, "pro": True, "vip": True}
    for r in rows:
        code = str(r.get("plan_code") or "").strip().lower()
        if code:
            out[code] = bool(r.get("enabled", True))
    return out


def _resolve_plan(
    mem_row: dict[str, Any] | None,
    plan_enabled: dict[str, bool],
    now: datetime,
) -> tuple[str, str | None]:
    if not mem_row:
        return "free", None
    mem_row = active_term(mem_row, now)
    raw_plan = str(mem_row.get("plan_code") or "free").strip().lower()
    raw_status = str(mem_row.get("status") or "ACTIVE").strip().upper()
    exp = _parse_dt(mem_row.get("expires_at"))
    if raw_status == "ACTIVE" and (exp is None or exp > now) and plan_enabled.get(raw_plan, False):
        return raw_plan, exp.isoformat() if exp is not None else None
    return "free", None


def _format_user_summary(
    u: dict[str, Any],
    mem_row: dict[str, Any] | None,
    plan_enabled: dict[str, bool],
    online_ids: set[str],
    now: datetime,
) -> dict[str, Any]:
    uid = str(u["user_id"])
    plan_code, plan_expires_at = _resolve_plan(mem_row, plan_enabled, now)
    return {
        "user_id": uid,
        "username": str(u["username"]),
        "display_name": str(u.get("display_name") or u["username"]),
        "role": str(u.get("role") or "trader"),
        "status": str(u.get("status") or "active"),
        "email": u.get("email"),
        "phone": u.get("phone"),
        "disabled_reason": u.get("disabled_reason"),
        "disabled_at": iso_or_none(u.get("disabled_at")),
        "token_version": int(u.get("token_version") or 1),
        "must_change_password": bool(u.get("must_change_password") or False),
        "last_login_at": iso_or_none(u.get("last_login_at")),
        "last_active_at": iso_or_none(u.get("last_active_at")),
        "created_at": iso_or_none(u.get("created_at")),
        "admin_note": str(u.get("admin_note") or ""),
        "is_test": bool(u.get("is_test")),
        "plan_code": plan_code,
        "plan_expires_at": plan_expires_at,
        "is_online": uid in online_ids,
    }


def fetch_user_or_404(db: DuckDBClient, user_id: str) -> dict[str, Any]:
    row = db.fetchone_dict(
        """
        SELECT user_id, username, display_name, role, status, email, phone,
               disabled_reason, disabled_at, token_version, must_change_password,
               last_login_at, last_active_at, created_at, admin_note
             ,EXISTS(SELECT 1 FROM admin_metric_exclusions x WHERE x.user_id=users.user_id) AS is_test
        FROM users
        WHERE user_id = ?
        """,
        [user_id],
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    return row


def build_user_summary(
    db: DuckDBClient,
    user_id: str,
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    u = fetch_user_or_404(db, user_id)
    mem = db.fetchone_dict(
        "SELECT user_id, plan_code, status, expires_at, resume_json FROM user_memberships WHERE user_id = ?",
        [user_id],
    )
    plan_enabled = _load_plan_enabled_map(db)
    online_ids = get_online_user_ids(within_seconds=300, rt=rt, settings=settings)
    return _format_user_summary(u, mem, plan_enabled, online_ids, now_utc_naive())


def list_admin_users(
    db: DuckDBClient,
    *,
    q: str | None = None,
    status_filter: str | None = None,
    plan_code: str | None = None,
    activity: str | None = None,
    role: str | None = None,
    limit: int = 50,
    offset: int = 0,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    now = now_utc_naive()
    online_ids = get_online_user_ids(within_seconds=300, rt=rt, settings=settings)
    plan_enabled = _load_plan_enabled_map(db)

    users = db.fetchall_dicts(
        """
        SELECT user_id, username, display_name, role, status, email, phone,
               disabled_reason, disabled_at, token_version, must_change_password,
               last_login_at, last_active_at, created_at, admin_note
             ,EXISTS(SELECT 1 FROM admin_metric_exclusions x WHERE x.user_id=users.user_id) AS is_test
        FROM users
        ORDER BY created_at DESC, username ASC
        """
    )
    mem_rows = db.fetchall_dicts("SELECT user_id, plan_code, status, expires_at, resume_json FROM user_memberships")
    mem_by_uid = {str(m["user_id"]): m for m in mem_rows if m.get("user_id")}

    q_clean = (q or "").strip().lower()
    st_clean = (status_filter or "").strip().lower()
    plan_clean = (plan_code or "").strip().lower()
    act_clean = (activity or "").strip().lower()
    role_clean = (role or "").strip().lower()
    cut_7d = now - timedelta(days=7)
    cut_14d = now - timedelta(days=14)
    cut_30d = now - timedelta(days=30)

    filtered: list[dict[str, Any]] = []
    for u in users:
        uid = str(u["user_id"])
        summary = _format_user_summary(u, mem_by_uid.get(uid), plan_enabled, online_ids, now)
        if q_clean:
            haystack = " ".join(
                str(summary.get(k) or "").lower()
                for k in ("user_id", "username", "display_name", "email", "phone")
            )
            if q_clean not in haystack:
                continue
        if st_clean and summary["status"].lower() != st_clean:
            continue
        if role_clean and summary["role"].lower() != role_clean:
            continue
        if plan_clean and summary["plan_code"].lower() != plan_clean:
            continue
        if act_clean:
            last_act = _parse_dt(u.get("last_active_at")) or _parse_dt(u.get("last_login_at"))
            ref = last_act or _parse_dt(u.get("created_at"))
            if act_clean == "online" and uid not in online_ids:
                continue
            if act_clean == "active_7d" and uid not in online_ids and (last_act is None or last_act < cut_7d):
                continue
            if act_clean in ("dormant_14d", "dormant") and (uid in online_ids or ref is None or ref >= cut_14d):
                continue
            if act_clean == "dormant_30d" and (uid in online_ids or ref is None or ref >= cut_30d):
                continue
        filtered.append(summary)

    total = len(filtered)
    safe_limit = max(1, min(200, int(limit)))
    safe_offset = max(0, int(offset))
    page = filtered[safe_offset : safe_offset + safe_limit]
    return {"items": page, "users": page, "total": total, "limit": safe_limit, "offset": safe_offset}


def get_admin_user_detail(
    db: DuckDBClient,
    user_id: str,
    *,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    summary = build_user_summary(db, user_id, settings=settings, rt=rt)
    now = now_utc_naive()

    sess_rows = db.fetchall_dicts(
        """
        SELECT session_id, ip_address, device_label, user_agent, last_seen_at, created_at, expires_at
        FROM refresh_tokens
        WHERE user_id = ? AND revoked_at IS NULL AND expires_at > ?
        ORDER BY last_seen_at DESC, created_at DESC
        """,
        [user_id, now],
    )
    seen_sids: set[str] = set()
    sessions: list[dict[str, Any]] = []
    for r in sess_rows:
        sid = str(r.get("session_id") or "").strip()
        if not sid or sid in seen_sids:
            continue
        seen_sids.add(sid)
        sessions.append(
            {
                "session_id": sid,
                "ip_address": str(r.get("ip_address") or ""),
                "device_label": str(r.get("device_label") or "未知设备"),
                "user_agent": str(r.get("user_agent") or ""),
                "last_seen_at": iso_or_none(r.get("last_seen_at")),
                "created_at": iso_or_none(r.get("created_at")),
                "expires_at": iso_or_none(r.get("expires_at")),
            }
        )

    login_rows = db.fetchall_dicts(
        """
        SELECT event_id, user_id, username, outcome, failure_reason, ip_address, device_label, user_agent, created_at
        FROM login_events
        WHERE user_id = ? OR LOWER(username) = LOWER(?)
        ORDER BY created_at DESC
        LIMIT 30
        """,
        [user_id, summary["username"]],
    )
    for ev in login_rows:
        ev["created_at"] = iso_or_none(ev.get("created_at"))

    ent = get_user_entitlement(db, user_id, role=summary["role"], rt=rt)
    usage = get_user_usage_snapshot(db, user_id, role=summary["role"], rt=rt)
    ledger_rows = db.fetchall_dicts(
        """
        SELECT ledger_id, user_id, action, from_plan, to_plan, delta_days, expires_after,
               source, ref_code_id, operator_user_id, note, created_at
        FROM membership_ledger
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT 30
        """,
        [user_id],
    )
    for lr in ledger_rows:
        lr["expires_after"] = iso_or_none(lr.get("expires_after"))
        lr["created_at"] = iso_or_none(lr.get("created_at"))

    ov_rows = db.fetchall_dicts(
        """
        SELECT override_id, quota_key, override_value_json, expires_at, reason, operator_user_id, created_at
        FROM user_quota_overrides
        WHERE user_id = ? AND (expires_at IS NULL OR expires_at > ?)
        ORDER BY created_at DESC
        """,
        [user_id, now],
    )
    quota_overrides: list[dict[str, Any]] = []
    for ov in ov_rows:
        raw_val = ov.get("override_value_json")
        try:
            parsed_val = json.loads(raw_val) if isinstance(raw_val, str) else raw_val
        except Exception:
            parsed_val = raw_val
        quota_overrides.append(
            {
                "override_id": str(ov["override_id"]),
                "quota_key": str(ov["quota_key"]),
                "value": parsed_val,
                "expires_at": iso_or_none(ov.get("expires_at")),
                "reason": str(ov.get("reason") or ""),
                "operator_user_id": ov.get("operator_user_id"),
                "created_at": iso_or_none(ov.get("created_at")),
            }
        )

    audit_rows = db.fetchall_dicts(
        """
        SELECT log_id, category, action, actor_user_id, actor_username, target_user_id,
               resource_type, resource_id, outcome, ip_address, latency_ms,
               detail_json, before_json, after_json, created_at
        FROM audit_logs
        WHERE actor_user_id = ? OR target_user_id = ?
        ORDER BY created_at DESC
        LIMIT 30
        """,
        [user_id, user_id],
    )
    for ar in audit_rows:
        ar["created_at"] = iso_or_none(ar.get("created_at"))

    membership = {**ent, "usage": usage, "ledger": ledger_rows}
    return {
        **summary,
        "user": summary,
        "sessions": sessions,
        "login_events": login_rows,
        "membership": membership,
        "quota_overrides": quota_overrides,
        "recent_audit_logs": audit_rows,
        "membership_ledger": ledger_rows,
    }


def revoke_all_user_sessions(
    db: DuckDBClient,
    user_id: str,
    *,
    reason: str,
    revoke_tag: str,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
    clear_presence: bool = True,
) -> tuple[int, int]:
    cfg = settings or get_settings()
    runtime = rt or get_redis_runtime(cfg)
    now = now_utc_naive()

    active_rows = db.fetchall_dicts(
        """
        SELECT DISTINCT session_id
        FROM refresh_tokens
        WHERE user_id = ? AND revoked_at IS NULL AND session_id IS NOT NULL AND session_id != ''
        """,
        [user_id],
    )
    active_sids = [
        str(r["session_id"]).strip() for r in active_rows if str(r.get("session_id") or "").strip()
    ]

    db.execute(
        "UPDATE users SET token_version = COALESCE(token_version, 1) + 1 WHERE user_id = ?",
        [user_id],
    )
    db.execute(
        "UPDATE refresh_tokens SET revoked_at = ?, revoke_reason = ? WHERE user_id = ? AND revoked_at IS NULL",
        [now, revoke_tag[:64], user_id],
    )
    ver_row = db.fetchone_dict("SELECT token_version FROM users WHERE user_id = ?", [user_id])
    new_ver = int(ver_row["token_version"]) if ver_row and ver_row.get("token_version") is not None else 2

    for sid in active_sids:
        revoke_session_id_in_redis(sid, cfg, runtime)
    invalidate_user_auth_cache(user_id, runtime)
    if clear_presence:
        clear_user_presence(user_id, rt=runtime, settings=cfg)
    runtime.publish_force_logout(user_id, session_id=None, reason=reason)
    return new_ver, len(active_sids)
