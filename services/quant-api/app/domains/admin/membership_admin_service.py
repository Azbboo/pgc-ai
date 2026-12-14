"""Admin Membership Plans, Grants & Quota Overrides Service (Feature #22)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status

from app.auth.security import AuthUser
from app.domains.admin.codes_admin_service import (
    create_batch_redemption_codes,
    list_membership_ledger,
    list_redemption_codes,
    parse_iso_dt_strict,
    void_redemption_code,
)
from app.domains.audit.logger import write_audit_log
from app.domains.membership.activation import lock_owner
from app.domains.membership.entitlement import (
    _parse_dt,
    get_user_entitlement,
    invalidate_user_membership_caches,
)
from app.domains.membership.plans_service import get_plan, list_plans
from app.domains.membership.schedule import get_membership, schedule_after_change
from app.infra.redis_client import RedisRuntime
from app.storage.duckdb_client import DuckDBClient

__all__ = [
    "admin_grant_membership",
    "admin_list_plans",
    "admin_set_quota_overrides",
    "admin_update_plan",
    "create_batch_redemption_codes",
    "list_membership_ledger",
    "list_redemption_codes",
    "void_redemption_code",
]


def _now_utc_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _iso(val: Any) -> str | None:
    if val is None:
        return None
    return val.isoformat() if isinstance(val, datetime) else str(val)


def admin_list_plans(db: DuckDBClient) -> dict[str, Any]:
    plans = list_plans(db, include_disabled=True)
    return {"items": plans, "plans": plans}


def admin_update_plan(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    plan_code: str,
    name: str | None = None,
    tier_rank: int | None = None,
    description: str | None = None,
    quotas: dict[str, int] | None = None,
    features: dict[str, bool] | None = None,
    enabled: bool | None = None,
    ip_address: str = "",
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    code = (plan_code or "").strip().lower()
    cur = get_plan(db, code)
    if cur is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会员套餐不存在")
    if enabled is False and code == "free":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="免费版基础套餐不可停用")

    next_quotas = dict(cur["quotas"])
    if quotas is not None:
        for k, v in quotas.items():
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"配额项 {k} 必须为非负整数")
            next_quotas[str(k).strip()] = int(v)

    next_features = dict(cur["features"])
    if features is not None:
        for k, v in features.items():
            next_features[str(k).strip()] = bool(v)

    next_name = (name.strip() if name is not None else cur["name"]) or cur["name"]
    next_rank = int(tier_rank) if tier_rank is not None else int(cur["tier_rank"])
    next_desc = description.strip() if description is not None else str(cur.get("description") or "")
    next_enabled = bool(enabled) if enabled is not None else bool(cur.get("enabled", True))
    now = _now_utc_naive()

    db.execute(
        """
        UPDATE membership_plans
        SET name = ?, tier_rank = ?, description = ?, quotas_json = ?, features_json = ?,
            enabled = ?, updated_at = ?
        WHERE plan_code = ?
        """,
        [
            next_name[:64],
            next_rank,
            next_desc[:256],
            json.dumps(next_quotas, ensure_ascii=False),
            json.dumps(next_features, ensure_ascii=False),
            next_enabled,
            now,
            code,
        ],
    )

    user_rows = db.fetchall_dicts("SELECT user_id FROM users")
    for ur in user_rows:
        uid = str(ur.get("user_id") or "").strip()
        if uid:
            invalidate_user_membership_caches(uid, rt)

    updated = get_plan(db, code) or cur
    write_audit_log(
        db,
        category="admin_action",
        action="plan_update",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="membership_plan",
        resource_id=code,
        outcome="SUCCESS",
        ip_address=ip_address,
        before=cur,
        after=updated,
    )
    return updated


def admin_grant_membership(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    user_id: str,
    plan_code: str,
    duration_days: int | None = None,
    action: str | None = None,
    note: str = "",
    ip_address: str = "",
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    with db.oltp_transaction() as tx:
        lock_owner(tx, user_id)
        role, ledger_action = _apply_grant(
            tx, actor=actor, user_id=user_id, plan_code=plan_code,
            duration_days=duration_days, action=action, note=note, ip_address=ip_address,
        )
    invalidate_user_membership_caches(user_id, rt)
    return {
        "status": "ok", "user_id": user_id, "action": ledger_action,
        "membership": get_user_entitlement(db, user_id, role=role, rt=rt),
    }


def _apply_grant(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    user_id: str,
    plan_code: str,
    duration_days: int | None = None,
    action: str | None = None,
    note: str = "",
    ip_address: str = "",
) -> tuple[str,str]:
    u_row = db.fetchone_dict("SELECT user_id, role FROM users WHERE user_id = ?", [user_id])
    if not u_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    user_role = str(u_row.get("role") or "trader")

    tgt_code = (plan_code or "").strip().lower()
    tgt_plan = get_plan(db, tgt_code)
    if tgt_plan is None or (tgt_code != "free" and not tgt_plan.get("enabled", True)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="目标会员套餐不存在或未启用")

    now = _now_utc_naive()
    cur_mem = get_membership(db, user_id, now)
    cur_eff_plan = "free"
    cur_exp: datetime | None = None
    cur_starts = now
    cur_rank = 1
    if cur_mem:
        raw_cur_plan = str(cur_mem.get("plan_code") or "free").strip().lower()
        raw_cur_status = str(cur_mem.get("status") or "ACTIVE").strip().upper()
        parsed_exp = _parse_dt(cur_mem.get("expires_at"))
        if raw_cur_status == "ACTIVE" and raw_cur_plan != "free" and (parsed_exp is None or parsed_exp > now):
            cur_plan_obj = get_plan(db, raw_cur_plan)
            if cur_plan_obj:
                cur_eff_plan = str(cur_plan_obj["plan_code"])
                cur_rank = int(cur_plan_obj["tier_rank"])
                cur_exp = parsed_exp
                cur_starts = _parse_dt(cur_mem.get("starts_at")) or now

    before = {
        "plan_code": cur_eff_plan,
        "status": str(cur_mem.get("status") or "ACTIVE") if cur_mem else "ACTIVE",
        "expires_at": _iso(cur_exp),
    }

    req_action = (action or "").strip().lower()
    clean_note = (note or "").strip()[:256]

    if tgt_code == "free" and req_action not in {"revoke","downgrade"}:
        raise HTTPException(409,"请明确选择撤销或降级套餐")
    if req_action == "revoke" or tgt_code == "free":
        final_plan = "free"
        new_starts = now
        new_exp: datetime | None = None
        delta_days = 0
        ledger_action = "REVOKE" if req_action == "revoke" else "DOWNGRADE"
    else:
        if duration_days is not None and int(duration_days) <= 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="授权天数必须大于 0")
        delta_days = int(duration_days) if duration_days is not None else 30
        final_plan = tgt_code
        tgt_rank = int(tgt_plan["tier_rank"])
        if cur_eff_plan == tgt_code:
            if cur_exp is None:
                raise HTTPException(409, "该成员已有长期有效权益，无须续期")
            new_starts = cur_starts
            new_exp = cur_exp + timedelta(days=delta_days)
            ledger_action = "EXTEND"
        else:
            new_starts = now
            new_exp = now + timedelta(days=delta_days)
            if cur_eff_plan == "free":
                ledger_action = "GRANT"
            elif tgt_rank > cur_rank:
                ledger_action = "UPGRADE"
            elif req_action == "downgrade":
                ledger_action = "DOWNGRADE"
            else:
                raise HTTPException(409, "该成员已有更高档权益，请核对后再选择降级套餐")
        allowed = {"upgrade":"UPGRADE","downgrade":"DOWNGRADE","extend":"EXTEND"}
        if req_action in allowed and ledger_action != allowed[req_action]:
            raise HTTPException(409, "所选动作与成员当前权益不符，请重新选择")

    resume = schedule_after_change(
        cur_mem, now,
        upgrade=final_plan != "free" and cur_eff_plan != "free" and int(tgt_plan["tier_rank"]) > cur_rank,
        extend=final_plan != "free" and cur_eff_plan == final_plan,
    )
    db.execute(
        """
        INSERT OR REPLACE INTO user_memberships (
            user_id, plan_code, status, starts_at, expires_at, source, updated_at, resume_json
        )
        VALUES (?, ?, 'ACTIVE', ?, ?, 'ADMIN_GRANT', ?, ?)
        """,
        [user_id, final_plan, new_starts, new_exp, now, resume],
    )
    db.execute(
        """
        INSERT INTO membership_ledger (
            ledger_id, user_id, action, from_plan, to_plan, delta_days, expires_after,
            source, ref_code_id, order_id, payment_channel, amount_cents,
            operator_user_id, note, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, 'ADMIN_GRANT', NULL, NULL, NULL, NULL, ?, ?, ?)
        """,
        [
            str(uuid.uuid4()),
            user_id,
            ledger_action,
            cur_eff_plan,
            final_plan,
            delta_days,
            new_exp,
            actor.user_id,
            clean_note or "管理员调整会员权益",
            now,
        ],
    )
    after = {
        "plan_code": final_plan,
        "status": "ACTIVE",
        "expires_at": _iso(new_exp),
        "action": ledger_action,
        "delta_days": delta_days,
    }
    write_audit_log(
        db,
        category="admin_action",
        action="membership_revoke" if ledger_action == "REVOKE" else "membership_grant",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        target_user_id=user_id,
        resource_type="user_membership",
        resource_id=user_id,
        outcome="SUCCESS",
        ip_address=ip_address,
        before=before,
        after=after,
    )
    return user_role, ledger_action


def admin_set_quota_overrides(
    db: DuckDBClient,
    *,
    actor: AuthUser,
    user_id: str,
    overrides: list[dict[str, Any]],
    ip_address: str = "",
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    u_row = db.fetchone_dict("SELECT user_id, role FROM users WHERE user_id = ?", [user_id])
    if not u_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    user_role = str(u_row.get("role") or "trader")

    prev_rows = db.fetchall_dicts(
        "SELECT quota_key, override_value_json, expires_at, reason FROM user_quota_overrides WHERE user_id = ?",
        [user_id],
    )
    before_items = [
        {
            "quota_key": str(r["quota_key"]),
            "value": (
                json.loads(r["override_value_json"])
                if isinstance(r.get("override_value_json"), str)
                else r.get("override_value_json")
            ),
            "expires_at": _iso(r.get("expires_at")),
            "reason": str(r.get("reason") or ""),
        }
        for r in prev_rows
    ]

    dedup: dict[str, dict[str, Any]] = {}
    for item in overrides:
        qk = str(item.get("quota_key") or "").strip()
        if not qk:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="quota_key 不能为空")
        val = item.get("value")
        if isinstance(val, bool):
            norm_val: int | bool = val
        elif isinstance(val, int) and val >= 0:
            norm_val = int(val)
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"配额 {qk} 仅支持非负整数或布尔值",
            )
        exp_dt = parse_iso_dt_strict(item.get("expires_at"), "expires_at")
        dedup[qk] = {
            "quota_key": qk[:64],
            "value": norm_val,
            "expires_at": exp_dt,
            "reason": str(item.get("reason") or "").strip()[:256],
        }

    now = _now_utc_naive()
    db.execute("DELETE FROM user_quota_overrides WHERE user_id = ?", [user_id])
    after_items: list[dict[str, Any]] = []
    for ov in dedup.values():
        ov_id = str(uuid.uuid4())
        db.execute(
            """
            INSERT INTO user_quota_overrides (
                override_id, user_id, quota_key, override_value_json, expires_at,
                reason, operator_user_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ov_id,
                user_id,
                ov["quota_key"],
                json.dumps(ov["value"]),
                ov["expires_at"],
                ov["reason"],
                actor.user_id,
                now,
            ],
        )
        after_items.append(
            {
                "override_id": ov_id,
                "quota_key": ov["quota_key"],
                "value": ov["value"],
                "expires_at": _iso(ov["expires_at"]),
                "reason": ov["reason"],
            }
        )

    invalidate_user_membership_caches(user_id, rt)
    entitlement = get_user_entitlement(db, user_id, role=user_role, rt=rt)
    write_audit_log(
        db,
        category="admin_action",
        action="quota_override",
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        target_user_id=user_id,
        resource_type="user_quota_overrides",
        resource_id=user_id,
        outcome="SUCCESS",
        ip_address=ip_address,
        before={"overrides": before_items},
        after={"overrides": after_items},
    )
    return {
        "status": "ok",
        "user_id": user_id,
        "overrides": after_items,
        "membership": entitlement,
    }
