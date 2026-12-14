"""Read owner-specific chat pairs and open sessions for the selected market."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.storage.duckdb_client import DuckDBClient


def _load_session_history_messages(
    db: DuckDBClient,
    *,
    session_id: str,
    user_id: str,
    limit: int = 6,
) -> list[dict[str, str]]:
    """Load recent completed multi-turn Q&A pairs for `session_id` to prevent amnesia."""
    if not session_id or not user_id:
        return []
    rows = db.fetchall_dicts(
        """
        SELECT query_text, brief_summary
        FROM agent_runs
        WHERE session_id = ? AND owner_user_id = ? AND status = 'COMPLETED'
          AND TRIM(COALESCE(query_text, '')) != '' AND TRIM(COALESCE(brief_summary, '')) != ''
        ORDER BY started_at DESC
        LIMIT ?
        """,
        [session_id, user_id, max(1, min(10, limit))],
    )
    msgs: list[dict[str, str]] = []
    for r in reversed(rows):
        q = str(r.get("query_text") or "").strip()[:400]
        a = str(r.get("brief_summary") or "").strip()[:900]
        if q and a:
            msgs.append({"role": "user", "content": q})
            msgs.append({"role": "assistant", "content": a})
    return msgs


def _get_or_create_session(
    db: DuckDBClient,
    *,
    user_id: str,
    session_id: str | None,
    symbol: str,
    title: str,
    market: str = "CN_A",
) -> str:
    now = datetime.now(UTC).replace(tzinfo=None)
    if session_id:
        row = db.fetchone_dict(
            "SELECT session_id FROM agent_sessions WHERE session_id = ? AND user_id = ? AND market = ? AND symbol = ?",
            [session_id, user_id, market, symbol],
        )
        if row:
            db.execute(
                "UPDATE agent_sessions SET last_message_at = ? WHERE session_id = ? AND user_id = ?",
                [now, session_id, user_id],
            )
            return session_id
    sid = f"ses_{uuid.uuid4().hex[:12]}"
    if user_id:
        db.execute(
            """
            INSERT INTO agent_sessions (session_id, user_id, market, asset_class, symbol, title, active_personas_json, last_message_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [sid, user_id, market, "EQUITY", symbol, title[:100], "[]", now, now],
        )
    return sid
