"""AI Copilot domain service (chat history repository + platform LLM quota enforcement)."""

from __future__ import annotations

from typing import Any

from fastapi import Request

from app.auth.security import AuthUser
from app.config import Settings
from app.domains.copilot.delivery import attach
from app.domains.copilot.metering import reserve_ai_credits, set_active_ai_reservation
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
    request: Request | None,
    user: AuthUser | None,
    settings: Settings,
    *,
    db: DuckDBClient | None = None,
    agent_role: str = "",
    symbol: str = "",
) -> dict[str, Any]:
    """Enforce dual-window weighted AI credits + tiered daily budget circuit breaker."""
    resolved_role = (
        _infer_agent_role_from_request(request, agent_role)
        if request is not None
        else ((agent_role or "copilot").strip().lower() or "copilot")
    )
    reservation = reserve_ai_credits(
        request,
        user,
        settings,
        db=db,
        agent_role=agent_role,
        symbol=symbol,
        resolved_role=resolved_role,
    )
    if request is not None:
        attach(request.scope,reservation,db,settings)
    set_active_ai_reservation(reservation)
    return {
        "remaining": reservation.remaining,
        "reset_seconds": reservation.reset_seconds,
        "credits": reservation.reserved_credits,
        "llm_allowed": reservation.llm_allowed,
        "budget_degraded": reservation.budget_degraded,
        "degrade_reason": reservation.degrade_reason,
        "reservation": reservation,
    }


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
