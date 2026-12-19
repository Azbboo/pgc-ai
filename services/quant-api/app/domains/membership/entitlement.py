"""Unified EntitlementService: membership resolution, overrides, Redis caching & quota gates."""

from __future__ import annotations

import asyncio
import json
import math
import threading
import weakref
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status

from app.domains.membership.plans_service import get_plan, get_plan_or_default
from app.domains.membership.schedule import get_membership, scheduled_terms
from app.domains.membership.schedule import parse_datetime as _parse_dt
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.infra.redis_keys import llm_day_quota_key, llm_hour_quota_key
from app.storage.duckdb_client import DuckDBClient

EXPIRING_SOON_DAYS = 7
ENTITLEMENT_CACHE_TTL_SECONDS = 60.0

_QUOTA_LOCKS_GUARD = threading.Lock()
_QUOTA_LOCKS: dict[str, threading.RLock] = {}
_ASYNC_LOCKS_GUARD = threading.Lock()
_ASYNC_QUOTA_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = (
    weakref.WeakKeyDictionary()
)


def get_user_quota_lock(user_id: str) -> threading.RLock:
    """Return a per-user reentrant lock for serializing quota/asset check-and-insert gates."""
    uid = (user_id or "").strip() or "_anon_"
    with _QUOTA_LOCKS_GUARD:
        lock = _QUOTA_LOCKS.get(uid)
        if lock is None:
            lock = threading.RLock()
            _QUOTA_LOCKS[uid] = lock
        return lock


def get_user_async_quota_lock(user_id: str) -> asyncio.Lock:
    """Return a per-user asyncio.Lock scoped to the running event loop."""
    loop = asyncio.get_running_loop()
    uid = (user_id or "").strip() or "_anon_"
    with _ASYNC_LOCKS_GUARD:
        per_loop = _ASYNC_QUOTA_LOCKS.get(loop)
        if per_loop is None:
            per_loop = {}
            _ASYNC_QUOTA_LOCKS[loop] = per_loop
        lock = per_loop.get(uid)
        if lock is None:
            lock = asyncio.Lock()
            per_loop[uid] = lock
        return lock


def _now_utc_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _month_start_utc_naive(now: datetime | None = None) -> datetime:
    cur = now or _now_utc_naive()
    return cur.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def invalidate_user_membership_caches(user_id: str, rt: RedisRuntime | None = None) -> None:
    """Invalidate BOTH entitlement cache (`pgc:entitlement:{uid}`) and auth cache (`pgc:user:auth:{uid}`)."""
    uid = (user_id or "").strip()
    if not uid:
        return
    runtime = rt or get_redis_runtime()
    runtime.invalidate_entitlement_cache(uid)
    runtime.invalidate_auth_cache(uid)


def _resolve_user_role(db: DuckDBClient, user_id: str, role: str | None) -> str:
    if role is not None and role.strip():
        return role.strip().lower()
    row = db.fetchone_dict("SELECT role FROM users WHERE user_id = ?", [user_id])
    if row and row.get("role"):
        return str(row["role"]).strip().lower()
    return "trader"


def _is_cached_entitlement_fresh(cached: dict[str, Any], is_admin_bypass: bool, now: datetime) -> bool:
    if bool(cached.get("is_admin_bypass")) != is_admin_bypass:
        return False
    exp = _parse_dt(cached.get("expires_at"))
    if cached.get("status") == "ACTIVE" and exp is not None and exp <= now:
        return False
    for ov in cached.get("overrides") or []:
        if not isinstance(ov, dict):
            return False
        ov_exp = _parse_dt(ov.get("expires_at"))
        if ov_exp is not None and ov_exp <= now:
            return False
    return True


def get_user_entitlement(
    db: DuckDBClient,
    user_id: str,
    role: str | None = None,
    *,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Resolve effective plan, active overrides & admin bypass with expiry-safe Redis caching."""
    uid = (user_id or "").strip()
    resolved_role = _resolve_user_role(db, uid, role) if uid else (role or "trader").strip().lower()
    is_admin_bypass = resolved_role == "admin"
    now = _now_utc_naive()
    runtime = rt or get_redis_runtime()

    if uid:
        cached = runtime.get_entitlement_cache(uid)
        if cached is not None and _is_cached_entitlement_fresh(cached, is_admin_bypass, now):
            return cached

    mem_row = get_membership(db, uid, now) if uid else None

    effective_plan_code = "free"
    effective_status = "ACTIVE"
    starts_at: datetime | None = None
    expires_at: datetime | None = None
    source = "DEFAULT"

    if mem_row:
        raw_plan = str(mem_row.get("plan_code") or "free").strip().lower()
        raw_status = str(mem_row.get("status") or "ACTIVE").strip().upper()
        starts_at = _parse_dt(mem_row.get("starts_at"))
        expires_at = _parse_dt(mem_row.get("expires_at"))
        source = str(mem_row.get("source") or "DEFAULT")

        if raw_status == "ACTIVE" and (expires_at is None or expires_at > now):
            plan_obj = get_plan(db, raw_plan)
            if plan_obj is not None and plan_obj.get("enabled", True):
                effective_plan_code = raw_plan
                effective_status = "ACTIVE"
            else:
                effective_plan_code = "free"
                effective_status = "ACTIVE"
                expires_at = None
        else:
            effective_plan_code = "free"
            effective_status = "EXPIRED" if (expires_at is not None and expires_at <= now) else raw_status
            expires_at = None

    plan_info = get_plan_or_default(db, effective_plan_code)
    quotas = dict(plan_info["quotas"])
    features = dict(plan_info["features"])

    is_expiring_soon = bool(
        effective_plan_code != "free"
        and effective_status == "ACTIVE"
        and expires_at is not None
        and timedelta(0) < (expires_at - now) <= timedelta(days=EXPIRING_SOON_DAYS)
    )

    override_rows = (
        db.fetchall_dicts(
            """
            SELECT override_id, quota_key, override_value_json, expires_at, reason, created_at
            FROM user_quota_overrides
            WHERE user_id = ? AND (expires_at IS NULL OR expires_at > ?)
            ORDER BY created_at ASC
            """,
            [uid, now],
        )
        if uid
        else []
    )

    applied_overrides: list[dict[str, Any]] = []
    ttl_candidates: list[float] = [ENTITLEMENT_CACHE_TTL_SECONDS]
    if expires_at is not None and expires_at > now:
        ttl_candidates.append(max(1.0, (expires_at - now).total_seconds()))

    for ov in override_rows:
        qk = str(ov.get("quota_key") or "").strip()
        if not qk:
            continue
        raw_val = ov.get("override_value_json")
        try:
            parsed_val = json.loads(raw_val) if isinstance(raw_val, str) else raw_val
        except Exception:
            continue

        if isinstance(parsed_val, bool):
            features[qk] = parsed_val
        elif isinstance(parsed_val, int) or (isinstance(parsed_val, float) and math.isfinite(parsed_val)):
            quotas[qk] = max(0, int(parsed_val))
        else:
            continue

        ov_exp = _parse_dt(ov.get("expires_at"))
        if ov_exp is not None and ov_exp > now:
            ttl_candidates.append(max(1.0, (ov_exp - now).total_seconds()))
        applied_overrides.append(
            {
                "override_id": str(ov.get("override_id") or ""),
                "quota_key": qk,
                "value": parsed_val,
                "expires_at": ov_exp.isoformat() if ov_exp else None,
                "reason": str(ov.get("reason") or ""),
            }
        )

    scheduled_plans = []
    if mem_row and effective_status == "ACTIVE":
        for term in scheduled_terms(mem_row):
            upcoming = get_plan(db, term["plan_code"])
            if not upcoming or not upcoming["enabled"]:
                continue
            scheduled_plans.append({
                "plan_code": term["plan_code"], "plan_name": upcoming["name"],
                "starts_at": term["starts_at"].isoformat(),
                "expires_at": term["expires_at"].isoformat() if term["expires_at"] else None,
            })

    payload = {
        "scheduled_plans": scheduled_plans,
        "plan_code": str(plan_info["plan_code"]),
        "plan_name": str(plan_info["name"]),
        "tier_rank": int(plan_info["tier_rank"]),
        "status": effective_status,
        "starts_at": starts_at.isoformat() if starts_at else None,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "source": source,
        "is_expiring_soon": is_expiring_soon,
        "is_admin_bypass": is_admin_bypass,
        "quotas": quotas,
        "features": features,
        "overrides": applied_overrides,
    }
    if uid:
        runtime.set_entitlement_cache(uid, payload, ttl_seconds=min(ttl_candidates))
    return payload


def enforce_asset_cap(
    db: DuckDBClient,
    user_id: str,
    *,
    current_count: int,
    quota_key: str,
    role: str | None = None,
    item_label: str = "项目",
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Raise 403 when non-admin user reaches or exceeds a stock/rule asset cap."""
    ent = get_user_entitlement(db, user_id, role=role, rt=rt)
    if ent.get("is_admin_bypass"):
        return ent
    limit = max(0, int((ent.get("quotas") or {}).get(quota_key, 0)))
    if current_count >= limit:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"当前会员权益最多支持 {limit} 条{item_label}（当前已有 {current_count} 条），请升级会员或清理存量后再试",
        )
    return ent


def enforce_monthly_quota(
    db: DuckDBClient,
    user_id: str,
    *,
    used_count: int,
    requested_units: int = 1,
    quota_key: str,
    role: str | None = None,
    item_label: str = "项目",
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Raise 403 when non-admin user would exceed monthly quota."""
    ent = get_user_entitlement(db, user_id, role=role, rt=rt)
    if ent.get("is_admin_bypass"):
        return ent
    limit = max(0, int((ent.get("quotas") or {}).get(quota_key, 0)))
    if used_count + max(1, int(requested_units)) > limit:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"本月{item_label}配额已达上限（已用 {used_count}/{limit}），请升级会员解锁更高额度",
        )
    return ent


def get_monthly_clips_count(db: DuckDBClient, user_id: str) -> int:
    start = _month_start_utc_naive()
    return int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM intel_clips WHERE user_id = ? AND created_at >= ?",
            [user_id, start],
        )
        or 0
    )


EXEMPT_POOL_SOURCE = "AI精选自动"


def monthly_pool_billable(added_at: datetime, source: str | None, now: datetime) -> bool:
    return added_at >= _month_start_utc_naive(now) and source != EXEMPT_POOL_SOURCE


def get_monthly_research_pool_count(db: DuckDBClient, user_id: str, *, now: datetime | None = None) -> int:
    start = _month_start_utc_naive(now)
    return int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM user_research_pool "
            "WHERE user_id = ? AND added_at >= ? AND COALESCE(source_tag, '') <> ?",
            [user_id, start, EXEMPT_POOL_SOURCE],
        )
        or 0
    )


def get_user_usage_snapshot(
    db: DuckDBClient,
    user_id: str,
    *,
    role: str | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, int]:
    """Collect current AI window counts, asset counts & monthly consumption."""
    runtime = rt or get_redis_runtime()
    hour_used, _ = runtime.get_quota_usage(llm_hour_quota_key(user_id))
    day_used, _ = runtime.get_quota_usage(llm_day_quota_key(user_id))
    watchlist_used = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM user_watchlists "
            "WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' "
            "AND COALESCE(origin_type, 'MANUAL') NOT IN ('AGENT_AUTO','STARTER')",
            [user_id],
        )
        or 0
    )
    from app.domains.monitor.quota_order import used

    monitor_rules_used = used(db, user_id, "CN_A")
    return {
        "ai_calls_hour_used": int(hour_used),
        "ai_calls_day_used": int(day_used),
        "watchlist_used": watchlist_used,
        "monitor_rules_used": monitor_rules_used,
        "research_pool_month_used": get_monthly_research_pool_count(db, user_id),
        "clips_month_used": get_monthly_clips_count(db, user_id),
    }
