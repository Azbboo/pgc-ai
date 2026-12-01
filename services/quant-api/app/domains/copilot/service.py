"""AI Copilot domain service (chat history repository + agent orchestration helpers)."""

from __future__ import annotations

from typing import Any

from app.storage.duckdb_client import DuckDBClient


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
