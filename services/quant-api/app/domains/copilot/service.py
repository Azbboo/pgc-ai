"""AI Copilot domain service (chat history repository + platform LLM quota enforcement)."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request, status

from app.auth.security import AuthUser
from app.config import Settings
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient


def enforce_copilot_quota(
    request: Request,
    user: AuthUser | None,
    settings: Settings,
) -> dict[str, int]:
    """Enforce per-user / per-guest hourly AI copilot quota via Redis (or local fallback)."""
    if user is not None and user.role == "admin":
        return {"remaining": 9999, "reset_seconds": 3600}

    rt = get_redis_runtime(settings)
    if user is not None:
        bucket = f"quota:llm:user:{user.user_id}"
        limit = settings.llm_quota_per_hour_user
    else:
        client_ip = (request.client.host if request.client else "unknown").strip()
        bucket = f"quota:llm:guest:{client_ip}"
        limit = settings.llm_quota_per_hour_guest

    allowed, remaining, reset_s = rt.consume_quota(bucket, limit=limit, window_seconds=3600)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI 副驾驶当前小时额度已用完，请稍后再试或登录升级额度",
            headers={"Retry-After": str(reset_s)},
        )
    return {"remaining": remaining, "reset_seconds": reset_s}


def list_user_agent_history(db: DuckDBClient, user_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
    rows = db.fetchall_dicts(
        """
        SELECT msg_id, agent_role, symbol, role, content, created_at
        FROM agent_messages
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT ?
        """,
        [user_id, limit],
    )
    for r in rows:
        r["created_at"] = str(r["created_at"])
    return list(reversed(rows))
