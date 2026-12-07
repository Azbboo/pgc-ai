"""Monitor rules domain service (delegating core logic and encapsulating rule state mutations)."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from app.domains.audit.logger import write_audit_log
from app.domains.membership.entitlement import enforce_asset_cap, get_user_quota_lock
from app.services.monitor_service import create_monitor_rule, list_monitor_rules
from app.storage.duckdb_client import DuckDBClient


def create_user_monitor_rule(
    db: DuckDBClient,
    user_id: str,
    symbol: str,
    name: str,
    rule_type: str,
    threshold: float,
    note: str = "",
    *,
    role: str | None = None,
) -> dict[str, Any]:
    with get_user_quota_lock(user_id):
        current_cnt = int(
            db.fetch_scalar(
                "SELECT COUNT(*) FROM monitor_rules WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'",
                [user_id],
            )
            or 0
        )
        enforce_asset_cap(
            db,
            user_id,
            current_count=current_cnt,
            quota_key="max_monitor_rules",
            role=role,
            item_label="盯盘规则",
        )
        rule = create_monitor_rule(
            db=db,
            user_id=user_id,
            symbol=symbol,
            name=name,
            rule_type=rule_type,
            threshold=threshold,
            note=note,
        )
        write_audit_log(
            db,
            category="user_action",
            action="monitor_rule_create",
            actor_user_id=user_id,
            resource_type="monitor_rule",
            resource_id=str(rule.get("rule_id") or ""),
            detail={"symbol": rule.get("symbol"), "rule_type": rule_type, "threshold": threshold},
        )
        return rule


def toggle_user_monitor_rule(
    db: DuckDBClient,
    user_id: str,
    rule_id: str,
    enabled: bool,
    *,
    role: str | None = None,
) -> list[dict[str, Any]]:
    with get_user_quota_lock(user_id):
        row = db.fetchone_dict(
            "SELECT rule_id, enabled FROM monitor_rules WHERE rule_id = ? AND user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'",
            [rule_id, user_id],
        )
        if not row:
            raise HTTPException(status_code=404, detail="未找到该监控规则")
        if enabled and not bool(row.get("enabled")):
            enabled_cnt = int(
                db.fetch_scalar(
                    "SELECT COUNT(*) FROM monitor_rules WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' AND enabled = TRUE",
                    [user_id],
                )
                or 0
            )
            enforce_asset_cap(
                db,
                user_id,
                current_count=enabled_cnt,
                quota_key="max_monitor_rules",
                role=role,
                item_label="已启用盯盘规则",
            )
        db.execute(
            "UPDATE monitor_rules SET enabled = ? WHERE rule_id = ? AND user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'",
            [enabled, rule_id, user_id],
        )
        write_audit_log(
            db,
            category="user_action",
            action="monitor_rule_toggle",
            actor_user_id=user_id,
            resource_type="monitor_rule",
            resource_id=rule_id,
            detail={"enabled": enabled},
        )
        return list_monitor_rules(db, user_id)


def delete_user_monitor_rule(db: DuckDBClient, user_id: str, rule_id: str) -> list[dict[str, Any]]:
    db.execute(
        "DELETE FROM monitor_rules WHERE rule_id = ? AND user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'",
        [rule_id, user_id],
    )
    write_audit_log(
        db,
        category="user_action",
        action="monitor_rule_delete",
        actor_user_id=user_id,
        resource_type="monitor_rule",
        resource_id=rule_id,
    )
    return list_monitor_rules(db, user_id)


__all__ = [
    "create_monitor_rule",
    "create_user_monitor_rule",
    "delete_user_monitor_rule",
    "list_monitor_rules",
    "toggle_user_monitor_rule",
]
