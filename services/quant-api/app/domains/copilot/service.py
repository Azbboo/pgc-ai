"""AI Copilot domain service (chat history repository + platform LLM quota enforcement)."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request, status

from app.auth.security import AuthUser
from app.config import Settings
from app.domains.admin.ai_usage_service import record_ai_usage_event
from app.domains.audit.logger import extract_client_context, write_audit_log
from app.domains.membership.entitlement import get_user_entitlement
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import llm_day_quota_key, llm_guest_quota_key, llm_hour_quota_key
from app.storage.duckdb_client import DuckDBClient


def _infer_agent_role_from_request(request: Request, explicit_role: str = "") -> str:
    clean = (explicit_role or "").strip().lower()
    if clean:
        return clean
    path = (request.url.path or "").lower()
    if "diagnose" in path:
        return "analyst"
    if "sentinel" in path:
        return "sentinel"
    if "daily-review" in path:
        return "reviewer"
    if "strategy-draft" in path:
        return "us_options_draft"
    if "us/copilot/analyze" in path:
        return "us_options_copilot"
    return "copilot"


def enforce_copilot_quota(
    request: Request,
    user: AuthUser | None,
    settings: Settings,
    *,
    db: DuckDBClient | None = None,
    agent_role: str = "",
    symbol: str = "",
) -> dict[str, int]:
    """Enforce dual-window (hour + day) AI quota for users and hourly quota for guests."""
    if user is not None and user.role == "admin":
        return {"remaining": 9999, "reset_seconds": 3600}

    rt = get_redis_runtime(settings)
    ctx = extract_client_context(request, settings=settings)
    resolved_role = _infer_agent_role_from_request(request, agent_role)

    if user is not None:
        if db is not None:
            ent = get_user_entitlement(db, user.user_id, role=user.role, rt=rt)
            quotas = ent.get("quotas") or {}
            hour_limit = max(0, int(quotas.get("ai_calls_per_hour", 15)))
            day_limit = max(0, int(quotas.get("ai_calls_per_day", 60)))
        else:
            hour_limit = settings.llm_quota_per_hour_user
            day_limit = max(hour_limit, settings.llm_quota_per_hour_user * 10)

        allowed, remaining, reset_s, exceeded = rt.consume_dual_quota(
            llm_hour_quota_key(user.user_id),
            hour_limit,
            llm_day_quota_key(user.user_id),
            day_limit,
        )
        if not allowed:
            if db is not None:
                write_audit_log(
                    db,
                    category="user_action",
                    action="ai_quota_exceeded",
                    actor_user_id=user.user_id,
                    actor_username=user.username,
                    resource_type="copilot",
                    resource_id=symbol,
                    outcome="RATE_LIMITED",
                    ip_address=ctx["ip_address"],
                    detail={
                        "window": exceeded,
                        "hour_limit": hour_limit,
                        "day_limit": day_limit,
                        "reset_seconds": reset_s,
                        "agent_role": resolved_role,
                    },
                )
                record_ai_usage_event(
                    db,
                    user_id=user.user_id,
                    agent_role=resolved_role,
                    symbol=symbol,
                    status="RATE_LIMITED",
                )
            msg = (
                "AI 副驾驶今日额度已用完，请明日再试或升级会员"
                if exceeded == "day"
                else "AI 副驾驶当前小时额度已用完，请稍后再试或升级会员"
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=msg,
                headers={"Retry-After": str(reset_s)},
            )
        return {"remaining": remaining, "reset_seconds": reset_s}

    client_ip = ctx["ip_address"] or "unknown"
    bucket = llm_guest_quota_key(client_ip)
    limit = settings.llm_quota_per_hour_guest
    allowed, remaining, reset_s = rt.consume_quota(bucket, limit=limit, window_seconds=3600)
    if not allowed:
        if db is not None:
            write_audit_log(
                db,
                category="user_action",
                action="ai_quota_exceeded",
                actor_user_id=None,
                actor_username="guest",
                resource_type="copilot",
                resource_id=symbol,
                outcome="RATE_LIMITED",
                ip_address=ctx["ip_address"],
                detail={
                    "window": "guest_hour",
                    "limit": limit,
                    "reset_seconds": reset_s,
                    "agent_role": resolved_role,
                },
            )
            record_ai_usage_event(
                db,
                user_id=None,
                agent_role=resolved_role,
                symbol=symbol,
                status="RATE_LIMITED",
            )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI 副驾驶当前小时额度已用完，请稍后再试或登录升级额度",
            headers={"Retry-After": str(reset_s)},
        )
    return {"remaining": remaining, "reset_seconds": reset_s}


def list_user_agent_history(
    db: DuckDBClient,
    user_id: str,
    *,
    market: str = "CN_A",
    symbol: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    mkt = (market or "CN_A").strip().upper()
    params: list[Any] = [user_id, mkt]
    sym_clause = ""
    if symbol and symbol.strip():
        sym_clause = "AND UPPER(symbol) = ? "
        params.append(symbol.strip().upper())
    params.append(limit)
    rows = db.fetchall_dicts(
        f"""
        SELECT msg_id, agent_role, symbol, market, asset_class, role, content, created_at
        FROM agent_messages
        WHERE user_id = ? AND COALESCE(market, 'CN_A') = ? {sym_clause}
        ORDER BY created_at DESC
        LIMIT ?
        """,
        params,
    )
    for r in rows:
        r["created_at"] = str(r["created_at"])
    return list(reversed(rows))
