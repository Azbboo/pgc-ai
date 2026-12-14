"""A private statement combines task receipts and delivered interactive answers without duplicates."""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from pydantic import BaseModel

from app.domains.copilot.metering import should_degrade_llm_for_budget
from app.domains.copilot.metering_policy import get_ai_metering_policy, get_credit_weight
from app.domains.membership.entitlement import get_user_entitlement
from app.domains.monitor.preferences import stamp, utcnow
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import llm_day_quota_key, llm_hour_quota_key
from app.services.llm_config_service import resolve_llm_for_tier
from app.storage.duckdb_client import DuckDBClient

TITLES = {
    "research_quick": "快速研究",
    "research_standard": "标准研究",
    "research_deep": "深度研究",
    "analyst": "个股分析",
    "sentinel": "异动解读",
    "reviewer": "市场复盘",
    "clip_parser": "剪报解析",
    "atlas_factory": "题材研究",
    "us_options_copilot": "美股期权研究",
    "us_options_draft": "期权策略草稿",
    "copilot": "副驾驶问答",
    "trading_advisor": "交易复盘",
    "intel_mission": "情报研究",
    "kol_review": "观点核验",
}
TIERS = {"research_quick": "fast", "research_standard": "default", "research_deep": "reasoning"}


class TaskCost(BaseModel):
    title: str
    points: int
    available: bool | None


class QuotaWindow(BaseModel):
    used: int
    limit: int | None
    reset: str | None


class StatementEntry(BaseModel):
    when: str
    task: str | None
    title: str
    source: Literal["platform", "personal", "rules", "request"]
    status: Literal["pending", "held", "refund", "released", "delivered", "denied", "failed", "unbilled"]
    reserved: int
    charged: int


class ResearchStatement(BaseModel):
    as_of: str
    hour: QuotaWindow
    day: QuotaWindow
    prices: list[TaskCost]
    recent: list[StatementEntry]
    platform: Literal["budget", "unavailable", "limited", "within"]
    open_reservations: int


def recent(db: DuckDBClient, owner: str) -> list[StatementEntry]:
    bills = db.fetchall_dicts(
        """SELECT b.job_id,b.updated_at,b.provider,b.status,b.reserved,b.settled,a.agent_role
           FROM user_research_billing b LEFT JOIN ai_usage_events a
              ON b.user_id=a.user_id AND b.attempt_id=a.usage_id
           WHERE b.user_id=? ORDER BY b.updated_at DESC,b.attempt_id LIMIT 30""",
        [owner],
    )
    rows = [
        StatementEntry(
            when=stamp(r["updated_at"]),
            task=r["job_id"],
            source=r["provider"],
            status=r["status"],
            title=TITLES.get(r["agent_role"], "研究任务"),
            reserved=r["reserved"],
            charged=r["settled"],
        )
        for r in bills
    ]
    direct = db.fetchall_dicts(
        """SELECT a.agent_role,a.status,a.created_at,a.credits_charged,a.model_name
           FROM ai_usage_events a WHERE a.user_id=? AND NOT EXISTS (
               SELECT 1 FROM user_research_billing b WHERE b.user_id=a.user_id AND b.attempt_id=a.usage_id
           ) ORDER BY a.created_at DESC,a.usage_id LIMIT 30""",
        [owner],
    )
    for row in direct:
        billed = max(0, int(row["credits_charged"] or 0))
        ok = row["status"] == "OK"
        model = bool(row["model_name"] or billed)
        rows.append(
            StatementEntry(
                when=stamp(row["created_at"]),
                task=None,
                title=TITLES.get(row["agent_role"], "即时研究"),
                source="platform" if model else "request",
                status=("delivered" if model else "unbilled")
                if ok
                else ("denied" if row["status"] == "RATE_LIMITED" else "failed"),
                reserved=0,
                charged=billed,
            )
        )
    return sorted(rows, key=lambda x: x.when, reverse=True)[:30]


def statement(db: DuckDBClient, owner: str) -> ResearchStatement:
    runtime = get_redis_runtime()
    ent = get_user_entitlement(db, owner, rt=runtime)
    admin = ent["is_admin_bypass"]
    now = utcnow()

    def window(key: str, quota: str) -> QuotaWindow:
        used, remaining = runtime.get_quota_usage(key)
        return QuotaWindow(
            used=max(0, used),
            limit=None if admin else max(0, int(ent["quotas"][quota])),
            reset=stamp(now + timedelta(seconds=remaining)) if remaining else None,
        )

    hour = window(llm_hour_quota_key(owner), "ai_calls_per_hour")
    day = window(llm_day_quota_key(owner), "ai_calls_per_day")
    policy = get_ai_metering_policy(db)
    available = {k: all(resolve_llm_for_tier(tier, db=db)) for k, tier in TIERS.items()}
    prices = [
        TaskCost(title=v, points=0 if admin else get_credit_weight(policy, k), available=available.get(k))
        for k, v in TITLES.items()
    ]
    limited = any(w.limit is not None and w.used >= w.limit for w in (hour, day))
    blocked, _ = should_degrade_llm_for_budget(db, plan_code=ent["plan_code"], is_admin=admin, rt=runtime)
    offline = not any(available.values()) or (
        hasattr(db, "oltp") and not runtime.is_redis_enabled and not admin
    )
    held = db.fetch_scalar(
        """SELECT COALESCE(SUM(reserved),0) FROM user_research_billing WHERE user_id=?
        AND provider='platform' AND status='held'""",
        [owner],
    )
    return ResearchStatement(
        as_of=stamp(now),
        hour=hour,
        day=day,
        prices=prices,
        recent=recent(db, owner),
        platform="budget" if blocked else "unavailable" if offline else "limited" if limited else "within",
        open_reservations=int(held or 0),
    )
