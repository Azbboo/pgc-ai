"""Optional registration gift for new personal accounts. No purchase or automatic renewal."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.domains.admin.settings_store import get_setting, set_setting
from app.domains.audit.logger import write_audit_log
from app.domains.membership.plans_service import get_plan
from app.storage.duckdb_client import DuckDBClient

KEY = "registration_trial_v1"


class TrialPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = False
    days: Literal[7, 14, 30] = 7
    revision: int = Field(0, ge=0, le=2**31 - 1)


class TrialStatus(TrialPolicy):
    available: bool
    plan_name: str


def status(db: DuckDBClient) -> TrialStatus:
    try:
        record = TrialPolicy.model_validate(get_setting(db, KEY, {}))
    except ValueError:
        record = TrialPolicy()
    plan = get_plan(db, "pro")
    return TrialStatus(
        **record.model_dump(),
        available=bool(plan and plan["enabled"]),
        plan_name=plan["name"] if plan else "专业版",
    )


def change(db: DuckDBClient, policy: TrialPolicy, actor: str) -> TrialStatus:
    with db.oltp_transaction() as tx:
        tx.execute(
            """INSERT INTO platform_settings(setting_key,value_json,updated_at)
            VALUES(?,?,?) ON CONFLICT(setting_key) DO NOTHING""",
            [KEY, TrialPolicy().model_dump_json(), datetime.now(UTC).replace(tzinfo=None)],
        )
        if hasattr(tx, "oltp"):
            tx.fetch_scalar("SELECT setting_key FROM platform_settings WHERE setting_key=? FOR UPDATE", [KEY])
        before = status(tx)
        if before.revision != policy.revision:
            raise HTTPException(409, "体验设置有新版本，请重新核对")
        if policy.enabled and not before.available:
            raise HTTPException(409, "请先启用专业套餐")
        saved = policy.model_copy(update={"revision": policy.revision + 1})
        set_setting(tx, KEY, saved.model_dump(), updated_by=actor)
        after = status(tx)
        write_audit_log(
            tx,
            category="admin_action",
            action="registration_trial",
            actor_user_id=actor,
            resource_type="platform_settings",
            resource_id=KEY,
            before=before.model_dump(),
            after=after.model_dump(),
        )
    return after


def grant_on_signup(db: DuckDBClient, owner: str, now: datetime) -> int:
    """Caller owns the registration transaction, including invite, member and session."""
    policy = status(db)
    if not policy.enabled or not policy.available or owner == "user-demo-trader":
        return 0
    days = policy.days
    end = now + timedelta(days=days)
    ledger = str(uuid5(NAMESPACE_URL, "pgc:pro-trial:" + owner))
    if db.fetch_scalar("SELECT COUNT(*) FROM membership_ledger WHERE user_id=?", [owner]):
        return 0
    if not db.execute_returning_one(
        """UPDATE user_memberships SET plan_code='pro',status='ACTIVE',starts_at=?,expires_at=?,source='TRIAL',
           updated_at=?,resume_json=NULL WHERE user_id=? AND plan_code='free' AND status='ACTIVE' RETURNING user_id""",
        [now, end, now, owner],
    ):
        return 0
    db.execute(
        """INSERT INTO membership_ledger(ledger_id,user_id,action,from_plan,to_plan,delta_days,expires_after,source,note,created_at)
        VALUES(?,?,'TRIAL','free','pro',?,?,'TRIAL',?,?)""",
        [ledger, owner, days, end, f"注册赠送 {days} 天体验，到期不扣费", now],
    )
    return days
