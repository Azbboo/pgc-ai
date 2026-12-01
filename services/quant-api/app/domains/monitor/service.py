"""Monitor rules domain service (delegating core logic and encapsulating rule state mutations)."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from app.services.monitor_service import create_monitor_rule, list_monitor_rules
from app.storage.duckdb_client import DuckDBClient


def toggle_user_monitor_rule(
    db: DuckDBClient,
    user_id: str,
    rule_id: str,
    enabled: bool,
) -> list[dict[str, Any]]:
    row = db.fetchone_dict(
        "SELECT rule_id FROM monitor_rules WHERE rule_id = ? AND user_id = ?",
        [rule_id, user_id],
    )
    if not row:
        raise HTTPException(status_code=404, detail="未找到该监控规则")
    db.execute(
        "UPDATE monitor_rules SET enabled = ? WHERE rule_id = ? AND user_id = ?",
        [enabled, rule_id, user_id],
    )
    return list_monitor_rules(db, user_id)


def delete_user_monitor_rule(db: DuckDBClient, user_id: str, rule_id: str) -> list[dict[str, Any]]:
    db.execute(
        "DELETE FROM monitor_rules WHERE rule_id = ? AND user_id = ?",
        [rule_id, user_id],
    )
    return list_monitor_rules(db, user_id)


__all__ = [
    "create_monitor_rule",
    "delete_user_monitor_rule",
    "list_monitor_rules",
    "toggle_user_monitor_rule",
]
