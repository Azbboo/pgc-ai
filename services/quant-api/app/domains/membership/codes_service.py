"""Membership redemption codes: normalization, atomic claiming, extend/upgrade & ledger."""

from __future__ import annotations

import hashlib
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status

from app.domains.audit.logger import write_audit_log
from app.domains.membership.entitlement import (
    _parse_dt,
    get_user_entitlement,
    invalidate_user_membership_caches,
)
from app.domains.membership.plans_service import get_plan, get_plan_or_default
from app.infra.redis_client import RedisRuntime
from app.storage.duckdb_client import DuckDBClient

_USER_LOCKS_GUARD = threading.Lock()
_USER_LOCKS: dict[str, threading.Lock] = {}


def _get_user_lock(user_id: str) -> threading.Lock:
    with _USER_LOCKS_GUARD:
        lock = _USER_LOCKS.get(user_id)
        if lock is None:
            lock = threading.Lock()
            _USER_LOCKS[user_id] = lock
        return lock


def normalize_code(raw_code: str) -> str:
    return (raw_code or "").strip().upper()


def hash_code(norm_code: str) -> str:
    return hashlib.sha256(norm_code.encode("utf-8")).hexdigest()


def refund_membership_code(db: DuckDBClient, code_id: str) -> None:
    """Compensating rollback if membership activation is rejected or fails after claiming."""
    db.execute(
        """
        UPDATE redemption_codes
        SET used_count = CASE WHEN used_count > 0 THEN used_count - 1 ELSE 0 END,
            status = CASE WHEN status = 'USED' AND used_count - 1 < max_uses THEN 'ACTIVE' ELSE status END
        WHERE code_id = ?
        """,
        [code_id],
    )


def _diagnose_unclaimed_code(db: DuckDBClient, code_hash: str, now: datetime) -> HTTPException:
    row = db.fetchone_dict(
        """
        SELECT code_id, code_type, status, used_count, max_uses, expires_at
        FROM redemption_codes
        WHERE code_hash = ?
        """,
        [code_hash],
    )
    if not row:
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="兑换码不存在，请核对后重试")

    code_type = str(row.get("code_type") or "").strip().upper()
    if code_type != "MEMBERSHIP":
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该兑换码为注册邀请码，不可用于会员权益兑换",
        )

    st = str(row.get("status") or "").strip().upper()
    used_cnt = int(row.get("used_count") or 0)
    max_uses = int(row.get("max_uses") or 1)
    exp = _parse_dt(row.get("expires_at"))

    if st == "VOID":
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="该兑换码已作废")
    if st == "EXPIRED" or (exp is not None and exp <= now):
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="该兑换码已过期")
    if st == "USED" or used_cnt >= max_uses:
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该兑换码已被核销或已达使用次数上限",
        )
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该兑换码当前不可用，请稍后重试")


def redeem_membership_code(
    db: DuckDBClient,
    user_id: str,
    raw_code: str,
    *,
    ip_address: str = "",
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Atomically claim a `MEMBERSHIP` code, apply extend/upgrade, write ledger & invalidate caches."""
    norm = normalize_code(raw_code)
    if not norm:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请输入有效的会员兑换码")

    code_hash = hash_code(norm)
    now = datetime.now(UTC).replace(tzinfo=None)

    claimed = db.execute_returning_one(
        """
        UPDATE redemption_codes
        SET used_count = used_count + 1,
            status = CASE WHEN used_count + 1 >= max_uses THEN 'USED' ELSE status END
        WHERE code_hash = ?
          AND code_type = 'MEMBERSHIP'
          AND status = 'ACTIVE'
          AND used_count < max_uses
          AND (expires_at IS NULL OR expires_at > ?)
        RETURNING code_id, code_prefix, code_display, code_type, batch_no,
                  plan_code, duration_days, max_uses, used_count, status, expires_at
        """,
        [code_hash, now],
    )
    if not claimed:
        raise _diagnose_unclaimed_code(db, code_hash, now)

    code_id = str(claimed["code_id"])
    tgt_plan_code = str(claimed.get("plan_code") or "").strip().lower()
    duration_days = max(1, int(claimed.get("duration_days") or 30))

    user_lock = _get_user_lock(user_id)
    cur_plan_code = "free"
    ledger_action = "REDEEM"
    new_exp = now + timedelta(days=duration_days)
    tgt_plan_name = tgt_plan_code

    with user_lock:
        try:
            tgt_plan = get_plan(db, tgt_plan_code)
            if tgt_plan is None or not tgt_plan.get("enabled", True) or tgt_plan_code == "free":
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="兑换码关联的会员套餐无效")
            tgt_plan_name = str(tgt_plan["name"])
            tgt_rank = int(tgt_plan["tier_rank"])

            mem_row = db.fetchone_dict(
                "SELECT plan_code, status, starts_at, expires_at FROM user_memberships WHERE user_id = ?",
                [user_id],
            )
            cur_exp: datetime | None = None
            cur_starts = now
            cur_rank = 1

            if mem_row:
                raw_cur_plan = str(mem_row.get("plan_code") or "free").strip().lower()
                raw_cur_status = str(mem_row.get("status") or "ACTIVE").strip().upper()
                parsed_exp = _parse_dt(mem_row.get("expires_at"))
                if raw_cur_status == "ACTIVE" and raw_cur_plan != "free" and (parsed_exp is None or parsed_exp > now):
                    cur_plan_obj = get_plan_or_default(db, raw_cur_plan)
                    cur_plan_code = str(cur_plan_obj["plan_code"])
                    cur_rank = int(cur_plan_obj["tier_rank"])
                    cur_exp = parsed_exp
                    cur_starts = _parse_dt(mem_row.get("starts_at")) or now

            if cur_plan_code != "free" and cur_rank > tgt_rank:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="当前已有更高等级有效会员，暂不支持兑换低等级激活码",
                )
            if cur_plan_code != "free" and cur_exp is None and tgt_rank <= cur_rank:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="当前已拥有永久有效会员，无需重复兑换同级或低等级激活码",
                )

            if cur_plan_code == tgt_plan_code and cur_exp is not None and cur_exp > now:
                new_starts = cur_starts
                new_exp = cur_exp + timedelta(days=duration_days)
                ledger_action = "EXTEND"
            elif cur_plan_code != "free" and tgt_rank > cur_rank:
                new_starts = now
                new_exp = now + timedelta(days=duration_days)
                ledger_action = "UPGRADE"
            else:
                new_starts = now
                new_exp = now + timedelta(days=duration_days)
                ledger_action = "REDEEM"

            db.execute(
                """
                INSERT OR REPLACE INTO user_memberships (
                    user_id, plan_code, status, starts_at, expires_at, source, updated_at
                )
                VALUES (?, ?, 'ACTIVE', ?, ?, 'CODE_REDEEM', ?)
                """,
                [user_id, tgt_plan_code, new_starts, new_exp, now],
            )
            display_mask = str(claimed.get("code_display") or claimed.get("code_prefix") or "")
            db.execute(
                """
                INSERT INTO membership_ledger (
                    ledger_id, user_id, action, from_plan, to_plan, delta_days, expires_after,
                    source, ref_code_id, order_id, payment_channel, amount_cents,
                    operator_user_id, note, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'CODE_REDEEM', ?, NULL, NULL, NULL, ?, ?, ?)
                """,
                [
                    str(uuid.uuid4()),
                    user_id,
                    ledger_action,
                    cur_plan_code,
                    tgt_plan_code,
                    duration_days,
                    new_exp,
                    code_id,
                    user_id,
                    f"兑换码激活 {tgt_plan_name}（{display_mask}）",
                    now,
                ],
            )
        except Exception:
            try:
                refund_membership_code(db, code_id)
            except Exception:
                pass
            raise

    invalidate_user_membership_caches(user_id, rt)
    write_audit_log(
        db,
        category="user_action",
        action="code_redeem",
        actor_user_id=user_id,
        resource_type="redemption_code",
        resource_id=code_id,
        outcome="SUCCESS",
        ip_address=ip_address,
        detail={
            "code_prefix": str(claimed.get("code_prefix") or ""),
            "code_display": str(claimed.get("code_display") or ""),
            "from_plan": cur_plan_code,
            "to_plan": tgt_plan_code,
            "duration_days": duration_days,
            "action": ledger_action,
        },
    )
    entitlement = get_user_entitlement(db, user_id, rt=rt)
    return {
        "status": "ok",
        "action": ledger_action,
        "plan_code": tgt_plan_code,
        "plan_name": tgt_plan_name,
        "delta_days": duration_days,
        "expires_at": new_exp.isoformat(),
        "membership": entitlement,
    }
