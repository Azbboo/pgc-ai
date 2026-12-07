"""Internal helpers for registration validation, invite-code compensation & login rate limiting."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status

from app.config import Settings
from app.domains.audit.logger import write_audit_log
from app.infra.redis_client import RedisRuntime, login_ratelimit_key, login_user_ratelimit_key
from app.storage.duckdb_client import DuckDBClient

USERNAME_RE = re.compile(r"[a-z0-9_.-]+")


def is_unique_violation(exc: Exception) -> bool:
    cls_names = {cls.__name__ for cls in type(exc).__mro__}
    if "ConstraintException" in cls_names or "IntegrityError" in cls_names:
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ("duplicate", "unique constraint", "already exists", "primary key"))


def validate_registration_inputs(clean_user: str, password: str) -> None:
    if len(clean_user) < 3 or len(clean_user) > 32:
        raise HTTPException(status_code=400, detail="用户名长度需在 3~32 位之间")
    if not USERNAME_RE.fullmatch(clean_user):
        raise HTTPException(status_code=400, detail="用户名仅支持英文字母、数字、下划线或点号")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="密码长度至少 6 位")


def consume_invite_code(
    db: DuckDBClient,
    invite_code: str | None,
    clean_user: str,
    *,
    ip_address: str = "",
) -> dict[str, Any]:
    raw_code = (invite_code or "").strip().upper()
    if not raw_code:
        write_audit_log(
            db,
            category="auth",
            action="register",
            actor_username=clean_user,
            outcome="DENIED",
            ip_address=ip_address,
            detail={"reason": "INVITE_REQUIRED"},
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="当前为邀请制注册，请填写有效的邀请码",
        )
    if db.fetchone_dict("SELECT user_id FROM users WHERE username = ?", [clean_user]):
        raise HTTPException(status_code=409, detail="用户名已存在")

    code_hash = hashlib.sha256(raw_code.encode("utf-8")).hexdigest()
    now = datetime.now(UTC).replace(tzinfo=None)
    redeemed = db.execute_returning_one(
        """
        UPDATE redemption_codes
        SET used_count = used_count + 1,
            status = CASE WHEN used_count + 1 >= max_uses THEN 'USED' ELSE status END
        WHERE code_hash = ?
          AND code_type = 'INVITE'
          AND status = 'ACTIVE'
          AND used_count < max_uses
          AND (expires_at IS NULL OR expires_at > ?)
        RETURNING code_id, code_prefix, batch_no
        """,
        [code_hash, now],
    )
    if not redeemed:
        write_audit_log(
            db,
            category="auth",
            action="register",
            actor_username=clean_user,
            outcome="DENIED",
            ip_address=ip_address,
            detail={"reason": "INVALID_INVITE_CODE"},
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="邀请码无效、已过期或已达使用次数上限",
        )
    return redeemed


def refund_invite_code(db: DuckDBClient, code_id: str) -> None:
    db.execute(
        """
        UPDATE redemption_codes
        SET used_count = CASE WHEN used_count > 0 THEN used_count - 1 ELSE 0 END,
            status = CASE WHEN status = 'USED' AND used_count - 1 < max_uses THEN 'ACTIVE' ELSE status END
        WHERE code_id = ?
        """,
        [code_id],
    )


def cleanup_orphan_user_account(db: DuckDBClient, user_id: str) -> None:
    """Best-effort cleanup of a newly provisioned account if post-create steps fail."""
    for tbl in ("refresh_tokens", "user_memberships", "user_risk_book", "users"):
        try:
            db.execute(f"DELETE FROM {tbl} WHERE user_id = ?", [user_id])
        except Exception:
            pass


def consume_login_rate_limits(
    rt: RedisRuntime,
    cfg: Settings,
    ip_address: str,
    clean_user: str,
) -> tuple[bool, int]:
    """Atomically consume both per-(ip, username) and per-username sliding-window slots."""
    win = cfg.login_rate_limit_window_seconds
    ip_limit = cfg.login_rate_limit_attempts
    user_limit = max(ip_limit * 2, ip_limit)
    allowed_ip, _rem_ip, retry_ip = rt.consume_sliding_window(
        login_ratelimit_key(ip_address, clean_user),
        limit=ip_limit,
        window_seconds=win,
    )
    if not allowed_ip:
        return False, retry_ip
    allowed_user, _rem_u, retry_u = rt.consume_sliding_window(
        login_user_ratelimit_key(clean_user),
        limit=user_limit,
        window_seconds=win,
    )
    if not allowed_user:
        return False, retry_u
    return True, 0


def clear_login_rate_limits(rt: RedisRuntime, ip_address: str, clean_user: str) -> None:
    rt.clear_sliding_window(login_ratelimit_key(ip_address, clean_user))
    rt.clear_sliding_window(login_user_ratelimit_key(clean_user))
