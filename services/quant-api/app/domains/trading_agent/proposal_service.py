"""Human-in-the-Loop Action Proposal State Machine & Atomic Writeback Service (ADR-005).

Proposal lifecycle: PENDING -> ACCEPTED | MODIFIED_ACCEPTED | REJECTED | EXPIRED.
Enforces strict user ownership (`user_id`), admin RBAC for `STRATEGY_EVOLUTION`,
and anti-clobber guarantees on manual watchlists and locked `user_risk_book` slots.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime
from typing import Any

from fastapi import HTTPException

from app.domains.audit.logger import write_audit_log
from app.domains.membership.entitlement import get_user_quota_lock
from app.domains.strategy.activation import without_post_close
from app.domains.trading_agent import proposal_policy, proposal_targets
from app.engines.strategy_arena import LIVE_STRATEGY_IDS
from app.storage.duckdb_client import DuckDBClient


def _decode_json(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return json.loads(raw)
        except Exception:
            return default
    return default


def _utc(value: datetime | None) -> str | None:
    return value.replace(tzinfo=UTC).isoformat() if value else None


def _proposal_json(row: dict[str, Any], field: str) -> dict[str, Any]:
    payload = _decode_json(row.get(field), {})
    return without_post_close(payload) if row["proposal_type"] == "STRATEGY_EVOLUTION" else payload


def _format_proposal_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "proposal_id": str(row["proposal_id"]),
        "run_id": str(row.get("run_id") or ""),
        "brief_id": str(row.get("brief_id") or ""),
        "user_id": str(row.get("user_id") or ""),
        "market": str(row.get("market") or "CN_A"),
        "asset_class": str(row.get("asset_class") or "EQUITY"),
        "symbol": str(row.get("symbol") or ""),
        "name": str(row.get("name") or ""),
        "proposal_type": str(row["proposal_type"]),
        "title": str(row.get("title") or ""),
        "rationale": str(row.get("rationale") or ""),
        "payload": _proposal_json(row, "payload_json"),
        "risk_check": _proposal_json(row, "risk_check_json"),
        "status": str(row.get("status") or "PENDING"),
        "target_ref_id": str(row.get("target_ref_id") or ""),
        "expires_at": _utc(row.get("expires_at")),
        "resolved_at": _utc(row.get("resolved_at")),
        "created_at": _utc(row.get("created_at")),
    }


def list_user_proposals(
    db: DuckDBClient,
    user_id: str,
    *,
    status: str | None = None,
    include_admin_strategy: bool = False,
    limit: int = 30,
    offset: int = 0,
) -> list[dict[str, Any]]:
    uid = (user_id or "").strip()
    if not uid or uid == "user-demo-trader":
        return []

    now = datetime.now(UTC).replace(tzinfo=None)
    where = "user_id=? AND proposal_type<>'STRATEGY_EVOLUTION'"
    if include_admin_strategy:
        where = f"(({where}) OR (proposal_type='STRATEGY_EVOLUTION' AND user_id=''))"
    status_filter = (status or "").strip().upper()
    params = [now, uid]
    condition = ""
    if status_filter == "HISTORY":
        condition = "WHERE effective_status<>'PENDING'"
    elif status_filter and status_filter != "ALL":
        condition = "WHERE effective_status=?"
        params.append(status_filter)
    # Reading the inbox never writes. Apply status and expiry before the row limit.
    rows = db.fetchall_dicts(
        f"""SELECT * FROM (
            SELECT *, CASE WHEN status='PENDING' AND expires_at<=? THEN 'EXPIRED' ELSE status END AS effective_status
            FROM agent_proposals WHERE {where}
        ) AS inbox {condition} ORDER BY created_at DESC, proposal_id DESC LIMIT ? OFFSET ?""",
        [*params, max(1, min(limit, 100)), max(0,offset)],
    )
    return [_format_proposal_row({**r, "status": r["effective_status"]}) for r in rows]


def resolve_proposal(
    db: DuckDBClient,
    *,
    proposal_id: str,
    user_id: str,
    decision: str,
    payload_override: dict[str, Any] | None = None,
    note: str = "",
    role: str = "trader",
) -> dict[str, Any]:
    user_id = user_id.strip()
    if not user_id or user_id == "user-demo-trader":
        raise HTTPException(403, "请先登录个人账户")
    # Serialize approval and the corresponding personal write in the same transaction.
    with get_user_quota_lock(user_id), db.oltp_transaction() as tx:
        return _resolve_locked(tx, proposal_id=proposal_id, user_id=user_id, decision=decision,
                               payload_override=payload_override, note=note, role=role)


def _resolve_locked(
    db: DuckDBClient,
    *,
    proposal_id: str,
    user_id: str,
    decision: str,
    payload_override: dict[str, Any] | None = None,
    note: str = "",
    role: str = "trader",
) -> dict[str, Any]:
    lock = " FOR UPDATE" if hasattr(db, "oltp") else ""
    if lock:
        db.fetchone_dict("SELECT user_id FROM users WHERE user_id=? FOR UPDATE", [user_id])
    row = db.fetchone_dict("SELECT * FROM agent_proposals WHERE proposal_id = ?" + lock, [proposal_id])
    if not row:
        raise HTTPException(status_code=404, detail="未找到该行动提案")

    ptype = str(row["proposal_type"])
    owner = str(row.get("user_id") or "")
    is_admin = role.strip().lower() == "admin"

    if ptype == "STRATEGY_EVOLUTION":
        if not is_admin:
            raise HTTPException(status_code=403, detail="策略进化提案仅限管理员审批")
    elif owner != user_id.strip():
        raise HTTPException(status_code=403, detail="无权审批他人的行动提案")

    now = datetime.now(UTC).replace(tzinfo=None)
    dec = decision.strip().upper()
    if dec not in ("ACCEPT", "REJECT", "MODIFY_ACCEPT", "UNDO"):
        raise HTTPException(422, "请选择确认、修改后确认、忽略或撤销")
    if payload_override and dec != "MODIFY_ACCEPT":
        raise HTTPException(422, "只有修改后确认可以调整数值")
    if row["market"] != "CN_A" or row["asset_class"] != "EQUITY":
        raise HTTPException(409, "请在对应市场核对该建议")
    payload = _proposal_json(row, "payload_json")
    risk = _proposal_json(row, "risk_check_json")
    if dec == "UNDO":
        if row["status"] not in ("ACCEPTED", "MODIFIED_ACCEPTED") or ptype == "STRATEGY_EVOLUTION":
            raise HTTPException(409, "当前建议不可撤销")
        proposal_targets.reverse(db, user_id, row, payload, risk.get("receipt") or {}, now)
        risk["undone_at"] = now.replace(tzinfo=UTC).isoformat()
        db.execute(
            "UPDATE agent_proposals SET status='REVERSED',risk_check_json=? WHERE proposal_id=?",
            [json.dumps(risk, ensure_ascii=False), proposal_id],
        )
        write_audit_log(db, category="user_action", action="agent_proposal_undo", actor_user_id=user_id,
                        resource_type="agent_proposal", resource_id=proposal_id,
                        detail=None)
        return _format_proposal_row({**row, "status": "REVERSED", "risk_check_json": risk})
    if row["status"] != "PENDING":
        raise HTTPException(409, "这条建议已经处理，请刷新查看记录")
    if row.get("expires_at") is not None and row["expires_at"] <= now:
        raise HTTPException(409, "建议已过期，请重新核对并生成")

    if dec == "REJECT":
        db.execute(
            "UPDATE agent_proposals SET status = 'REJECTED', resolved_at = ? WHERE proposal_id = ?",
            [now, proposal_id],
        )
        write_audit_log(
            db,
            category="user_action",
            action="agent_proposal_reject",
            actor_user_id=user_id,
            resource_type="agent_proposal",
            resource_id=proposal_id,
            detail=None,
        )
        updated = db.fetchone_dict("SELECT * FROM agent_proposals WHERE proposal_id = ?", [proposal_id])
        return _format_proposal_row(updated or row)

    if risk.get("passed") is not True:
        raise HTTPException(409, "缺少有效的风控记录，无法采纳")
    if ptype != "STRATEGY_EVOLUTION":
        if dec == "MODIFY_ACCEPT" and not payload_override:
            raise HTTPException(422, "请明确本次修改项")
        try:
            reviewed = proposal_policy.review(
                db, user_id, ptype, row["symbol"], payload, risk, payload_override or {},
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        target_ref, receipt = proposal_targets.apply(db, user_id, role, row, reviewed, risk, now)
        risk.update(receipt=receipt, confirmed_by=user_id, note=note)
        if dec == "MODIFY_ACCEPT":
            risk["original"] = payload
        payload = reviewed
    else:
        if dec != "ACCEPT" or owner:
            raise HTTPException(409, "策略建议需按原始内容单独审批")
        # Strictly create a SHADOW/PROPOSED evolution proposal — never mutate ACTIVE version directly
        ev_id = f"sevp_{uuid.uuid4().hex[:12]}"
        strat_id = str(payload.get("strategy_id", "r08_weak_to_strong")).strip()
        if strat_id not in LIVE_STRATEGY_IDS:
            raise HTTPException(422, "该策略已退役或不存在，不能提交进化提案")
        active_ver = db.fetchone_dict(
            """
            SELECT version_id, strategy_name, version_tag, summary_json
            FROM strategy_versions
            WHERE strategy_id = ? AND status = 'ACTIVE'
            ORDER BY created_at DESC LIMIT 1
            """,
            [strat_id],
        )
        base_vid = str(payload.get("base_version_id") or (active_ver or {}).get("version_id") or f"{strat_id}@v1")[:48]
        strat_name = str(payload.get("strategy_name") or (active_ver or {}).get("strategy_name") or strat_id)[:64]
        raw_td = str(payload.get("trade_date") or "").strip()[:10]
        try:
            td_obj = date.fromisoformat(raw_td) if raw_td else date.today()
        except ValueError:
            td_obj = date.today()
        proposed_tag = str(payload.get("proposed_version_tag") or "v-agent")[:24]
        ev_title = str(payload.get("title") or row.get("title") or f"{strat_name} 影子进化提案")[:160]
        diag_text = str(
            payload.get("diagnosis_text") or row.get("rationale") or "交易参谋账本归因建议影子试跑"
        )[:2000]
        diff_items = payload.get("diff_items") if isinstance(payload.get("diff_items"), list) else []
        base_metrics = payload.get("baseline_metrics")
        if not isinstance(base_metrics, dict):
            base_metrics = without_post_close(_decode_json((active_ver or {}).get("summary_json"), {}))
        prop_metrics = payload.get("proposed_metrics") or payload.get("expected_gain") or {}
        if not isinstance(prop_metrics, dict):
            prop_metrics = {}
        attribution = payload.get("attribution")
        if not isinstance(attribution, dict):
            attribution = {"source": "trading_agent_proposal", "proposal_id": proposal_id}

        db.execute(
            """
            INSERT OR REPLACE INTO strategy_evolution_proposals (
                proposal_id, trade_date, strategy_id, strategy_name, base_version_id,
                proposed_version_tag, title, diagnosis_text, diff_items_json,
                proposed_params_json, baseline_metrics_json, proposed_metrics_json,
                attribution_json, status, shadow_version_id, engine_mode, created_at, resolved_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PROPOSED', '', '交易参谋提案', ?, NULL)
            """,
            [
                ev_id,
                td_obj,
                strat_id,
                strat_name,
                base_vid,
                proposed_tag,
                ev_title,
                diag_text,
                json.dumps(diff_items, ensure_ascii=False),
                json.dumps(payload.get("proposed_params") or {}, ensure_ascii=False),
                json.dumps(base_metrics, ensure_ascii=False),
                json.dumps(prop_metrics, ensure_ascii=False),
                json.dumps(attribution, ensure_ascii=False),
                now,
            ],
        )
        target_ref = ev_id

    final_status = "MODIFIED_ACCEPTED" if dec == "MODIFY_ACCEPT" else "ACCEPTED"
    db.execute(
        """
        UPDATE agent_proposals
        SET status = ?, payload_json = ?, risk_check_json = ?, target_ref_id = ?, resolved_at = ?
        WHERE proposal_id = ?
        """,
        [final_status, json.dumps(payload, ensure_ascii=False), json.dumps(risk, ensure_ascii=False), target_ref, now, proposal_id],
    )
    write_audit_log(
        db,
        category="admin_action" if ptype == "STRATEGY_EVOLUTION" else "user_action",
        action="agent_proposal_accept",
        actor_user_id=user_id,
        resource_type="agent_proposal",
        resource_id=proposal_id,
        detail={"proposal_type": ptype, "status": final_status},
    )
    updated = db.fetchone_dict("SELECT * FROM agent_proposals WHERE proposal_id = ?", [proposal_id])
    return _format_proposal_row(updated or row)
