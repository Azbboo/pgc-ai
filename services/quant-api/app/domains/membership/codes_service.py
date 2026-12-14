"""Membership redemption codes: normalization, atomic claiming, extend/upgrade & ledger."""

from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status

from app.domains.audit.logger import write_audit_log
from app.domains.membership.activation import CodePreview, lock_owner, proposed
from app.domains.membership.entitlement import (
    _parse_dt,
    get_user_entitlement,
    invalidate_user_membership_caches,
)
from app.infra.redis_client import RedisRuntime
from app.storage.duckdb_client import DuckDBClient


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


def _code(db: DuckDBClient, raw_code: str, now: datetime, *, lock: bool = False) -> dict:
    clean = normalize_code(raw_code)
    if not clean:
        raise HTTPException(400, "请输入有效的会员兑换码")
    digest = hash_code(clean)
    suffix = " FOR UPDATE" if lock and hasattr(db, "oltp") else ""
    row = db.fetchone_dict(
        """SELECT code_id,plan_code,duration_days FROM redemption_codes
        WHERE code_hash=? AND code_type='MEMBERSHIP' AND status='ACTIVE'
        AND used_count<max_uses AND (expires_at IS NULL OR expires_at>?)"""
        + suffix,
        [digest, now],
    )
    if not row:
        raise _diagnose_unclaimed_code(db, digest, now)
    return row


def preview(db: DuckDBClient, user_id: str, raw_code: str) -> CodePreview:
    now = datetime.now(UTC).replace(tzinfo=None)
    return proposed(db, user_id, _code(db, raw_code, now), now).preview


def redeem_membership_code(
    db: DuckDBClient,
    user_id: str,
    raw_code: str,
    *,
    receipt: str | None = None,
    queue: bool = False,
    ip_address: str = "",
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """The member, claim, schedule, and ledger are committed together across API replicas."""
    with db.oltp_transaction() as tx:
        lock_owner(tx, user_id)
        now = datetime.now(UTC).replace(tzinfo=None)
        code = _code(tx, raw_code, now, lock=True)
        proposal = proposed(tx, user_id, code, now)
        offer = proposal.preview
        if receipt is not None and not hmac.compare_digest(receipt, offer.receipt):
            raise HTTPException(409, "权益或兑换信息有变，请重新预览")
        if queue != (offer.action == "QUEUE") or (queue and not receipt):
            raise HTTPException(409, "保留原有更高档权益，请先预览并确认接续安排")
        claimed = tx.execute_returning_one(
            """UPDATE redemption_codes
            SET used_count=used_count+1,status=CASE WHEN used_count+1>=max_uses THEN 'USED' ELSE status END
            WHERE code_id=? AND status='ACTIVE' AND used_count<max_uses
            AND (expires_at IS NULL OR expires_at>?) RETURNING code_id""",
            [code["code_id"], datetime.now(UTC).replace(tzinfo=None)],
        )
        if not claimed:
            raise HTTPException(409, "兑换码状态已变，请重新核对")
        row = proposal.row
        tx.execute(
            """INSERT OR REPLACE INTO user_memberships(
            user_id,plan_code,status,starts_at,expires_at,source,updated_at,resume_json
        ) VALUES (?,?,'ACTIVE',?,?,?,?,?)""",
            [
                user_id,
                row["plan_code"],
                row["starts_at"],
                row["expires_at"],
                row["source"],
                now,
                row.get("resume_json"),
            ],
        )
        note = "在现有权益结束后接续" if queue else "会员兑换"
        tx.execute(
            """INSERT INTO membership_ledger (
                ledger_id,user_id,action,from_plan,to_plan,delta_days,expires_after,
                source,ref_code_id,operator_user_id,note,created_at
            ) VALUES(?,?,?,?,?,?,?,'CODE_REDEEM',?,?,?,?)""",
            [
                str(uuid.uuid4()),
                user_id,
                offer.action,
                proposal.prior,
                offer.plan_code,
                offer.days,
                proposal.expiration,
                code["code_id"],
                user_id,
                note + " · " + offer.plan_name,
                now,
            ],
        )
        write_audit_log(
            tx,
            category="user_action",
            action="code_redeem",
            actor_user_id=user_id,
            resource_type="redemption_code",
            resource_id=code["code_id"],
            outcome="SUCCESS",
            ip_address=ip_address,
            detail={
                "from_plan": proposal.prior,
                "to_plan": offer.plan_code,
                "duration_days": offer.days,
                "action": offer.action,
            },
        )
    invalidate_user_membership_caches(user_id, rt)
    return {
        "status": "ok",
        "action": offer.action,
        "plan_code": offer.plan_code,
        "plan_name": offer.plan_name,
        "delta_days": offer.days,
        "expires_at": proposal.expiration.isoformat(),
        "membership": get_user_entitlement(db, user_id, rt=rt),
    }
