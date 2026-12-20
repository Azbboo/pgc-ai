"""Live prices, isolated personal providers, durable run accounting and retryable refunds."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import HTTPException

from app.domains.copilot.metering import should_degrade_llm_for_budget
from app.domains.copilot.metering_policy import estimate_cost_cny, get_ai_metering_policy, get_credit_weight
from app.domains.membership.entitlement import get_user_entitlement
from app.domains.monitor.preferences import Row, stamp, utcnow
from app.domains.research.connections import Route, personal_route
from app.domains.research.spec import Scope
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import llm_day_quota_key, llm_hour_quota_key
from app.infra.research_quota import adjust
from app.services.llm_config_service import resolve_llm_for_tier
from app.storage.duckdb_client import DuckDBClient


def route(db: DuckDBClient, owner: str, scope: Scope) -> Route | None:
    if scope.provider == "rules":
        return None
    if scope.provider == "personal":
        return personal_route(db, owner)
    else:
        resolved = resolve_llm_for_tier(
            {"quick": "fast", "standard": "default", "deep": "reasoning"}[scope.level], db=db
        )
    base, model, key = resolved
    if not (key and base and model):
        return None
    return Route(base.rstrip("/"), model, key, protocol=getattr(resolved, "protocol", "openai"))


def tariff(db: DuckDBClient, owner: str, scope: Scope, *, check_usage: bool = True) -> Row:
    runtime = get_redis_runtime()
    identity = db.fetchone_dict("SELECT role,status FROM users WHERE user_id=?", [owner])
    if not identity or identity["status"] != "active" or owner == "user-demo-trader":
        raise HTTPException(403, "当前账户无法启动研究")
    provider = scope.provider
    backend = route(db, owner, scope)
    basic = {
        "cost": 0,
        "hour": None,
        "day": None,
        "remaining": None,
        "hour_reset": None,
        "day_reset": None,
        "route": backend.signature() if backend else None,
        "issue": None,
    }
    if provider == "rules":
        return basic
    if not backend:
        basic["issue"] = "no_service"
    if provider == "personal":
        return basic
    ent = get_user_entitlement(db, owner, role=identity["role"], rt=runtime)
    admin = bool(ent.get("is_admin_bypass"))
    quota = ent["quotas"]
    cost = 0 if admin else get_credit_weight(get_ai_metering_policy(db), "research_" + scope.level)
    hour = int(quota["ai_calls_per_hour"])
    day = int(quota["ai_calls_per_day"])
    high, ttl = runtime.get_quota_usage(llm_hour_quota_key(owner))
    daily, dttl = runtime.get_quota_usage(llm_day_quota_key(owner))
    now = utcnow()
    stop, _ = should_degrade_llm_for_budget(db, plan_code=ent["plan_code"], is_admin=admin, rt=runtime)
    issue = basic["issue"]
    if not issue and stop:
        issue = "platform_limit"
    if not issue and cost and hasattr(db, "oltp") and not runtime.is_redis_enabled:
        issue = "unavailable"
    if not issue and check_usage and cost:
        issue = "hour" if cost + high > hour else "day" if cost + daily > day else None
    return {
        **basic,
        "cost": cost,
        "hour": hour,
        "day": day,
        "issue": issue,
        "remaining": max(0, min(hour - high, day - daily)) if not admin else None,
        "hour_reset": stamp(now + timedelta(seconds=ttl)) if ttl else None,
        "day_reset": stamp(now + timedelta(seconds=dttl)) if dttl else None,
    }


def start(tx: DuckDBClient, row: Row, attempt: str, provider: str, at: datetime) -> None:
    tx.execute(
        """INSERT INTO user_research_billing
           (user_id,job_id,attempt_id,status,provider,reserved,created_at,updated_at)
           VALUES (?,?,?,'pending',?,?,?,?)""",
        [row["user_id"], row["job_id"], attempt, provider, row["authorized_cost"], at, at],
    )


def hold(db: DuckDBClient, row: Row, pricing: Row) -> str:
    owner, attempt = row["user_id"], row["attempt_id"]
    cost = pricing["cost"]
    state = adjust(get_redis_runtime(), owner, attempt, "hold", cost, pricing["hour"], pricing["day"])
    if state != "held":
        return state
    saved = db.execute_returning_one(
        """UPDATE user_research_billing SET status='held',updated_at=?
           WHERE attempt_id=? AND user_id=? AND status='pending' RETURNING attempt_id""",
        [utcnow(), attempt, owner],
    )
    return "held" if saved else "lost"


def refund(tx: DuckDBClient, row: Row, issue: str, at: datetime) -> None:
    if not row.get("attempt_id"):
        return
    tx.execute(
        """UPDATE user_research_billing SET issue=?,updated_at=?,
           status=CASE WHEN reserved>0 THEN 'refund' ELSE 'released' END
           WHERE user_id=? AND attempt_id=? AND status IN ('pending','held')""",
        [issue, at, row["user_id"], row["attempt_id"]],
    )


def reconcile(db: DuckDBClient, attempt: str | None = None) -> int:
    rows = db.fetchall_dicts(
        """SELECT user_id,attempt_id,reserved FROM user_research_billing WHERE status='refund' """
        + ("AND attempt_id=? " if attempt else "")
        + "ORDER BY updated_at LIMIT 100",
        [attempt] if attempt else [],
    )
    count = 0
    for r in rows:
        key = r["attempt_id"]
        if adjust(get_redis_runtime(), r["user_id"], key, "release", r["reserved"]) != "released":
            continue
        count += int(
            bool(
                db.execute_returning_one(
                    """UPDATE user_research_billing SET status='released',updated_at=?
                WHERE attempt_id=? AND status='refund' RETURNING attempt_id""",
                    [utcnow(), key],
                )
            )
        )
    return count


def settle(tx: DuckDBClient, row: Row, scope: Scope, usage: Row, at: datetime) -> float:
    # Called only in the transaction that writes a report. A duplicate callback cannot issue a second receipt.
    key = row["attempt_id"]
    cost = row["authorized_cost"]
    if scope.provider != "rules" and not usage.get("model"):
        raise ValueError("no completed inference")
    if not tx.execute_returning_one(
        """UPDATE user_research_billing SET status='delivered',settled=?,updated_at=?
            WHERE user_id=? AND attempt_id=? AND status='held' AND reserved=? RETURNING attempt_id""",
        [cost, at, row["user_id"], key, cost],
    ):
        raise HTTPException(409, "任务已变动")
    if scope.provider == "rules":
        return 0
    model = usage["model"]
    public = scope.provider == "platform"
    sent, received = usage["sent"], usage["received"]
    amount = estimate_cost_cny(model, sent, received, get_ai_metering_policy(tx)) if public else 0.0
    tx.execute(
        """INSERT INTO ai_usage_events
           (usage_id,user_id,agent_role,symbol,engine_mode,model_name,status,prompt_tokens,completion_tokens,
            total_tokens,credits_charged,est_cost_cny,created_at)
           VALUES (?,?,?,?,?,?,'OK',?,?,?,?,?,?)""",
        [
            key,
            row["user_id"],
            "research_" + scope.level,
            scope.symbols[0],
            "平台研究" if public else "个人研究",
            model[:80] if public else "个人服务",
            sent,
            received,
            sent + received,
            cost,
            amount,
            at,
        ],
    )
    return amount
