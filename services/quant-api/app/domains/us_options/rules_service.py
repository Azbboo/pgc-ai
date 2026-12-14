"""US Options & GEX Monitor Rules CRUD + Cooldown-Deduplicated Evaluator."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.domains.audit.logger import write_audit_log
from app.domains.membership.entitlement import (
    enforce_asset_cap,
    get_user_entitlement,
)
from app.domains.monitor.mutation import editing_rules
from app.domains.monitor.quota_order import inactive, selected, used
from app.domains.us_options.rule_evaluation import evaluate_us_monitor_rules as evaluate_us_monitor_rules
from app.domains.us_options.rule_options import approved, configure, details, threshold_ok, validate_identity
from app.domains.us_options.schemas import UsMonitorRuleCreateRequest, UsMonitorRulePatchRequest
from app.domains.us_options.universe_service import normalize_us_symbol
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

US_RULE_LABELS: dict[str, str] = {
    "STOCK_PRICE_ABOVE": "正股价格达到上限",
    "STOCK_PRICE_BELOW": "正股价格达到下限",
    "OPTION_PRICE_ABOVE": "合约权利金突破",
    "OPTION_PRICE_BELOW": "合约权利金回落",
    "OPTION_IV_ABOVE": "隐含波动率飙升",
    "OPTION_IV_BELOW": "隐含波动率回落",
    "GEX_WALL_TOUCH": "触及伽马关键墙位",
    "ZERO_GAMMA_CROSS": "穿越零伽马翻转位",
}


def _row_to_rule(r: dict[str, Any], *, over_limit_paused: bool = False) -> dict[str, Any]:
    rtype = str(r.get("rule_type") or "")
    return {
        "rule_id": str(r["rule_id"]),
        "user_id": str(r["user_id"]),
        "market": str(r.get("market") or "US"),
        "confirmed_plan": approved(r),
        "asset_class": str(r.get("asset_class") or "OPTION"),
        "symbol": str(r["symbol"]),
        "underlying_symbol": str(r.get("underlying_symbol") or ""),
        "name": str(r.get("name") or r["symbol"]),
        "rule_type": rtype,
        "rule_label": US_RULE_LABELS.get(rtype, rtype),
        "threshold": round(safe_float(r.get("threshold"), 0.0), 4),
        "note": str(r.get("note") or ""),
        "meta_json": str(r.get("meta_json") or ""),
        "enabled": bool(r.get("enabled", True)),
        "over_limit_paused": over_limit_paused,
        "last_triggered_at": str(r["last_triggered_at"]) if r.get("last_triggered_at") is not None else None,
        "created_at": str(r.get("created_at") or ""),
    }


def _compute_active_us_rule_ids(db: DuckDBClient, user_id: str, rows: list[dict[str, Any]]) -> set[str]:
    ent = get_user_entitlement(db, user_id)
    return {r["rule_id"] for r in selected(db,user_id,"US",rows,ent)}


def list_us_monitor_rules(db: DuckDBClient, user_id: str) -> list[dict[str, Any]]:
    rows = db.fetchall_dicts(
        """
        SELECT rule_id, user_id, market, asset_class, symbol, underlying_symbol,
               name, rule_type, threshold, note, meta_json, enabled, last_triggered_at, created_at
        FROM monitor_rules
        WHERE user_id = ? AND market = 'US'
        ORDER BY created_at DESC, rule_id DESC
        """,
        [user_id],
    )
    active_ids = _compute_active_us_rule_ids(db, user_id, rows)
    return [
        _row_to_rule(
            r, over_limit_paused=(not inactive(r,"US") and str(r["rule_id"]) not in active_ids)
        )
        for r in rows
    ]


def create_us_monitor_rule(
    db: DuckDBClient,
    user_id: str,
    req: UsMonitorRuleCreateRequest,
    *,
    role: str | None = None,
) -> dict[str, Any]:
    try:
        sym = normalize_us_symbol(req.symbol)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    parsed = parse_occ_symbol(sym)
    ul_raw = req.underlying_symbol.strip() or (parsed[0] if parsed else sym)
    try:
        ul = normalize_us_symbol(ul_raw)[:16]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    validate_identity(req, sym, ul)
    with editing_rules(db, user_id) as db:
        current_cnt = used(db, user_id, "US")
        enforce_asset_cap(
            db,
            user_id,
            current_count=current_cnt,
            quota_key="max_monitor_rules",
            role=role,
            item_label="美股盯盘规则",
        )
        rid = f"usrule-{uuid.uuid4().hex[:10]}"
        now = datetime.now(UTC).replace(tzinfo=None)
        extra = details(req.meta_json)
        extra.pop("active_since", None)
        meta_str = configure(extra, req.note, req.confirmed_plan)
        db.execute(
            """
            INSERT INTO monitor_rules
            (rule_id, user_id, market, asset_class, symbol, underlying_symbol, name,
             rule_type, threshold, note, meta_json, enabled, last_triggered_at, created_at)
            VALUES (?, ?, 'US', ?, ?, ?, ?, ?, ?, ?, ?, TRUE, NULL, ?)
            """,
            [
                rid,
                user_id,
                req.asset_class,
                sym[:32],
                ul,
                (req.name.strip() or sym)[:32],
                req.rule_type,
                round(safe_float(req.threshold, 0.0), 4),
                req.note.strip()[:256],
                meta_str,
                now,
            ],
        )
        write_audit_log(
            db,
            category="user_action",
            action="us_monitor_rule_create",
            actor_user_id=user_id,
            resource_type="monitor_rule",
            resource_id=rid,
            detail={"symbol": sym, "rule_type": req.rule_type, "threshold": req.threshold},
        )
        row = db.fetchone_dict(
            "SELECT rule_id, user_id, market, asset_class, symbol, underlying_symbol, name, "
            "rule_type, threshold, note, meta_json, enabled, last_triggered_at, created_at "
            "FROM monitor_rules WHERE rule_id = ?",
            [rid],
        )
        assert row is not None
        return _row_to_rule(row, over_limit_paused=False)


def patch_us_monitor_rule(
    db: DuckDBClient,
    user_id: str,
    rule_id: str,
    req: UsMonitorRulePatchRequest,
    *,
    role: str | None = None,
) -> dict[str, Any]:
    with editing_rules(db, user_id) as db:
        row = db.fetchone_dict(
            "SELECT rule_id, enabled,note,rule_type,meta_json FROM monitor_rules WHERE rule_id = ? AND user_id = ? AND market = 'US'",
            [rule_id, user_id],
        )
        if row is None:
            raise HTTPException(status_code=404, detail="未找到该美股期权监控规则")
        if req.enabled is True and not bool(row.get("enabled")):
            enabled_cnt = used(db, user_id, "US")
            enforce_asset_cap(
                db,
                user_id,
                current_count=enabled_cnt,
                quota_key="max_monitor_rules",
                role=role,
                item_label="已启用美股盯盘规则",
            )

        updates: list[str] = []
        params: list[Any] = []
        if req.enabled is not None:
            updates.append("enabled = ?")
            params.append(bool(req.enabled))
        if req.threshold is not None:
            threshold_ok(row["rule_type"], req.threshold)
            updates.append("threshold = ?")
            params.append(round(safe_float(req.threshold, 0.0), 4))
        if req.note is not None:
            updates.append("note = ?")
            params.append(req.note.strip()[:256])

        edited = req.threshold is not None or req.note is not None
        resumed = req.enabled is True and not row["enabled"]
        if edited or resumed or req.confirmed_plan is not None:
            updates.append("meta_json = ?")
            plan = req.confirmed_plan if req.confirmed_plan is not None else (approved(row) and not edited)
            params.append(
                configure(
                    row["meta_json"], req.note if req.note is not None else row["note"], plan, reactivate=True
                )
            )
        if updates:
            params.extend([rule_id, user_id])
            db.execute(
                f"UPDATE monitor_rules SET {', '.join(updates)} WHERE rule_id = ? AND user_id = ? AND market = 'US'",
                params,
            )
            write_audit_log(
                db,
                category="user_action",
                action="us_monitor_rule_update",
                actor_user_id=user_id,
                resource_type="monitor_rule",
                resource_id=rule_id,
                detail={"enabled": req.enabled, "threshold": req.threshold},
            )
        rules = list_us_monitor_rules(db, user_id)
        updated = next((r for r in rules if r["rule_id"] == rule_id), None)
        assert updated is not None
        return updated


def delete_us_monitor_rule(db: DuckDBClient, user_id: str, rule_id: str) -> dict[str, Any]:
    with editing_rules(db, user_id) as db:
        row = db.fetchone_dict(
            "SELECT rule_id FROM monitor_rules WHERE rule_id = ? AND user_id = ? AND market = 'US'",
            [rule_id, user_id],
        )
        if row is None:
            raise HTTPException(status_code=404, detail="未找到该美股期权监控规则")
        db.execute(
            "DELETE FROM monitor_rules WHERE rule_id = ? AND user_id = ? AND market = 'US'",
            [rule_id, user_id],
        )
        write_audit_log(
            db,
            category="user_action",
            action="us_monitor_rule_delete",
            actor_user_id=user_id,
            resource_type="monitor_rule",
            resource_id=rule_id,
        )
        return {"deleted": True, "rule_id": rule_id}
