"""Monitor rules domain service (delegating core logic and encapsulating rule state mutations)."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from app.domains.audit.logger import write_audit_log
from app.domains.membership.entitlement import enforce_asset_cap, get_user_entitlement
from app.domains.monitor.mutation import editing_rules
from app.domains.monitor.plan_rules import PlanLink, annotate_rules, bind_plan
from app.domains.monitor.quota_order import rules, selected, used
from app.services.monitor_service import create_monitor_rule, list_monitor_rules
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol


def plain_duplicate(
    db: DuckDBClient, owner: str, symbol: str, kind: str, threshold: float, skip: str = ""
) -> bool:
    return bool(
        db.fetch_scalar(
            """SELECT COUNT(*) FROM monitor_rules WHERE user_id=? AND COALESCE(market,'CN_A')='CN_A'
            AND UPPER(symbol)=? AND rule_type=? AND threshold=? AND COALESCE(meta_json,'')=''
            AND rule_id<>?""",
            [owner, symbol, kind, threshold, skip],
        )
    )


def active_plain_id(
    db: DuckDBClient, owner: str, role: str, symbol: str, kind: str, threshold: float
) -> str | None:
    """Within the owner's transaction, only reuse an independent rule being evaluated."""
    rows = rules(db, owner, "CN_A", enabled_only=True)
    if rows:
        ent = get_user_entitlement(db, owner, role=role)
        for row in selected(db, owner, "CN_A", rows, ent):
            if (
                not row.get("meta_json")
                and row["symbol"].upper() == symbol.upper()
                and row["rule_type"] == kind
                and row["threshold"] == threshold
            ):
                return str(row["rule_id"])
    return None


def _ticker(symbol: str) -> str:
    clean = normalize_symbol(symbol)
    if (
        len(clean) != 9
        or not clean[:6].isascii()
        or not clean[:6].isdigit()
        or normalize_symbol(clean[:6]) != clean
    ):
        raise HTTPException(422, "请使用当前股票的代码")
    return clean


def create_user_monitor_rule(
    db: DuckDBClient,
    user_id: str,
    symbol: str,
    name: str,
    rule_type: str,
    threshold: float,
    note: str = "",
    *,
    plan_link: PlanLink | None = None,
    role: str | None = None,
    in_transaction: bool = False,
) -> dict[str, Any]:
    symbol = _ticker(symbol)
    with editing_rules(db, user_id, nested=in_transaction) as db:
        if not plan_link and plain_duplicate(db, user_id, symbol, rule_type, threshold):
            raise HTTPException(409, "已有相同提醒，请检查原提醒是否已暂停")
        current_cnt = used(db, user_id, "CN_A")
        enforce_asset_cap(
            db,
            user_id,
            current_count=current_cnt,
            quota_key="max_monitor_rules",
            role=role,
            item_label="盯盘规则",
        )
        meta = bind_plan(db, user_id, symbol, rule_type, threshold, plan_link)
        if meta and db.fetch_scalar(
            "SELECT COUNT(*) FROM monitor_rules WHERE user_id=? AND market='CN_A' AND symbol=? AND meta_json=?",
            [user_id, symbol, meta],
        ):
            raise HTTPException(409, "这一版计划的相同提醒已存在，请直接管理原提醒")
        rule = create_monitor_rule(
            db=db,
            user_id=user_id,
            symbol=symbol,
            name=name,
            rule_type=rule_type,
            threshold=threshold,
            note=note,
            meta_json=meta,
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
    in_transaction: bool = False,
) -> list[dict[str, Any]]:
    with editing_rules(db, user_id, nested=in_transaction) as db:
        row = db.fetchone_dict(
            "SELECT rule_id, enabled, symbol, meta_json FROM monitor_rules WHERE rule_id = ? AND user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'",
            [rule_id, user_id],
        )
        if not row:
            raise HTTPException(status_code=404, detail="未找到该监控规则")
        if enabled:
            annotate_rules(db, user_id, [row])
            if row.get("plan_stale"):
                raise HTTPException(409, "关联预案已变更，请核对新版并重新确认提醒")
        if enabled and not bool(row.get("enabled")):
            enabled_cnt = used(db, user_id, "CN_A")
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


def reprice_user_monitor_rule(
    db: DuckDBClient, user_id: str, rule_id: str, previous: float, threshold: float
) -> list[dict[str, Any]]:
    """Keep the rule's identity, status and trigger history, including when dragged on a daily chart."""
    if previous == threshold:
        raise HTTPException(400, "请选择新的提醒价")
    with editing_rules(db, user_id) as db:
        rule = db.fetchone_dict(
            """SELECT symbol,rule_type FROM monitor_rules WHERE user_id=? AND rule_id=?
               AND COALESCE(market,'CN_A')='CN_A'""",
            [user_id, rule_id],
        )
        if rule and plain_duplicate(db, user_id, rule["symbol"], rule["rule_type"], threshold, rule_id):
            raise HTTPException(409, "调整后的价格已有相同提醒，请核对原规则")
        changed = db.execute_returning_one(
            """UPDATE monitor_rules SET threshold = ?
               WHERE user_id = ? AND rule_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'
                 AND rule_type IN ('PRICE_BELOW','PRICE_ABOVE','STOP_LOSS') AND threshold = ?
                 AND (meta_json IS NULL OR meta_json = '')
               RETURNING rule_id""",
            [threshold, user_id, rule_id, previous],
        )
        if not changed:
            raise HTTPException(409, "提醒已变化或无法修改，请刷新后重新核对")
        write_audit_log(
            db,
            category="user_action",
            action="monitor_rule_reprice",
            actor_user_id=user_id,
            resource_type="monitor_rule",
            resource_id=rule_id,
            detail={"previous": previous, "threshold": threshold},
        )
        return list_monitor_rules(db, user_id)


def delete_user_monitor_rule(db: DuckDBClient, user_id: str, rule_id: str) -> list[dict[str, Any]]:
    with editing_rules(db, user_id) as db:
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
    "active_plain_id",
    "create_monitor_rule",
    "create_user_monitor_rule",
    "delete_user_monitor_rule",
    "list_monitor_rules",
    "toggle_user_monitor_rule",
    "reprice_user_monitor_rule",
]
