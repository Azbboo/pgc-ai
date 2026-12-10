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
from app.domains.monitor.service import create_user_monitor_rule
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _decode_json(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return json.loads(raw)
        except Exception:
            return default
    return default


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
        "payload": _decode_json(row.get("payload_json"), {}),
        "risk_check": _decode_json(row.get("risk_check_json"), {}),
        "status": str(row.get("status") or "PENDING"),
        "target_ref_id": str(row.get("target_ref_id") or ""),
        "expires_at": str(row["expires_at"]) if row.get("expires_at") else None,
        "resolved_at": str(row["resolved_at"]) if row.get("resolved_at") else None,
        "created_at": str(row["created_at"]) if row.get("created_at") else None,
    }


def list_user_proposals(
    db: DuckDBClient,
    user_id: str,
    *,
    status: str | None = None,
    include_admin_strategy: bool = False,
    limit: int = 30,
) -> list[dict[str, Any]]:
    uid = (user_id or "").strip()
    if not uid and not include_admin_strategy:
        return []

    now = datetime.now(UTC).replace(tzinfo=None)
    # Mark expired pending proposals cleanly
    db.execute(
        "UPDATE agent_proposals SET status = 'EXPIRED', resolved_at = ? WHERE status = 'PENDING' AND expires_at IS NOT NULL AND expires_at < ?",
        [now, now],
    )

    if include_admin_strategy:
        rows = db.fetchall_dicts(
            """
            SELECT * FROM agent_proposals
            WHERE (user_id = ? OR (proposal_type = 'STRATEGY_EVOLUTION' AND user_id = ''))
            ORDER BY created_at DESC LIMIT ?
            """,
            [uid, limit],
        )
    else:
        rows = db.fetchall_dicts(
            "SELECT * FROM agent_proposals WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            [uid, limit],
        )

    st_filter = (status or "").strip().upper()
    out = [_format_proposal_row(r) for r in rows]
    if st_filter and st_filter != "ALL":
        out = [p for p in out if p["status"] == st_filter]
    return out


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
    row = db.fetchone_dict("SELECT * FROM agent_proposals WHERE proposal_id = ?", [proposal_id])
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

    if str(row.get("status")) != "PENDING":
        raise HTTPException(status_code=400, detail=f"该提案当前状态为 {row.get('status')}，不可重复处理")

    now = datetime.now(UTC).replace(tzinfo=None)
    dec = decision.strip().upper()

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
            detail={"proposal_type": ptype, "note": note},
        )
        updated = db.fetchone_dict("SELECT * FROM agent_proposals WHERE proposal_id = ?", [proposal_id])
        return _format_proposal_row(updated or row)

    # ACCEPT or MODIFY_ACCEPT: merge optional user overrides & execute atomic writeback
    payload = _decode_json(row.get("payload_json"), {})
    if dec == "MODIFY_ACCEPT" and isinstance(payload_override, dict):
        payload = {**payload, **payload_override}

    target_ref = ""
    sym = normalize_symbol(str(payload.get("symbol") or row.get("symbol") or ""))
    name = str(payload.get("name") or row.get("name") or sym)

    if ptype == "BATTLE_PLAN_UPSERT":
        if not sym:
            raise HTTPException(status_code=400, detail="提案缺少有效股票代码")
        # Enforce Layer-1 risk cap even on MODIFY_ACCEPT
        risk_chk = _decode_json(row.get("risk_check_json"), {})
        cap_pct = int(risk_chk.get("position_cap_pct") or 25)
        planned_pct = max(5, min(int(safe_float(payload.get("planned_pct"), 15)), cap_pct))
        strike_low = safe_float(payload.get("strike_low"), 0.0)
        strike_high = safe_float(payload.get("strike_high"), strike_low)
        stop_price = safe_float(payload.get("stop_price"), 0.0)
        target_price = safe_float(payload.get("target_price"), round(max(strike_high, 1.0) * 1.15, 2))

        existing_rp = db.fetchone_dict(
            "SELECT pool_id FROM user_research_pool WHERE user_id = ? AND UPPER(symbol) = ?",
            [user_id, sym],
        )
        pool_id = str(existing_rp["pool_id"]) if existing_rp else f"rp_{uuid.uuid4().hex[:12]}"
        ai_summary = {
            "why_watch": str(row.get("rationale") or ""),
            "proposal_id": proposal_id,
            "note": note,
        }
        db.execute(
            """
            INSERT OR REPLACE INTO user_research_pool (
                pool_id, user_id, symbol, name, source_tag, ai_grade, pattern_label,
                ai_summary_json, strike_low, strike_high, stop_price, target_price,
                rr_ratio, added_at, analyzed_at
            ) VALUES (?, ?, ?, ?, '交易参谋提案', 'S', '参谋提案采纳', ?, ?, ?, ?, ?, 2.0, ?, ?)
            """,
            [pool_id, user_id, sym, name, json.dumps(ai_summary, ensure_ascii=False), strike_low, strike_high, stop_price, target_price, now, now],
        )
        db.execute(
            """
            INSERT OR REPLACE INTO user_battle_plan_meta (
                user_id, symbol, plan_status, planned_pct, source_strategy,
                added_trade_date, alerts_mounted, origin_type, agent_run_id, updated_at
            ) VALUES (?, ?, 'READY', ?, '交易参谋提案', ?, FALSE, 'AGENT_PROPOSAL', ?, ?)
            """,
            [user_id, sym, planned_pct, date.today(), str(row.get("run_id") or ""), now],
        )
        target_ref = pool_id

    elif ptype == "MONITOR_RULE_CREATE":
        if not sym:
            raise HTTPException(status_code=400, detail="提案缺少有效股票代码")
        rule_type = str(payload.get("rule_type") or "STOP_LOSS").upper()
        if rule_type not in ("PRICE_BELOW", "PRICE_ABOVE", "STOP_LOSS", "PCT_SURGE", "VOL_SPIKE"):
            rule_type = "STOP_LOSS"
        threshold = max(0.01, safe_float(payload.get("threshold"), 1.0))
        # Deduplicate identical active rule
        dup = db.fetchone_dict(
            """
            SELECT rule_id FROM monitor_rules
            WHERE user_id = ? AND UPPER(symbol) = ? AND rule_type = ? AND ABS(threshold - ?) < 0.01 AND enabled = TRUE
            """,
            [user_id, sym, rule_type, threshold],
        )
        if dup:
            target_ref = str(dup["rule_id"])
        else:
            created = create_user_monitor_rule(
                db=db,
                user_id=user_id,
                symbol=sym,
                name=name,
                rule_type=rule_type,
                threshold=threshold,
                note=str(payload.get("note") or row.get("rationale") or "参谋提案盯盘规则")[:180],
                role=role,
            )
            target_ref = str(created.get("rule_id") or "")

    elif ptype == "RISK_BOOK_PLAN":
        if not sym:
            raise HTTPException(status_code=400, detail="提案缺少有效股票代码")
        risk_chk = _decode_json(row.get("risk_check_json"), {})
        cap_pct = int(risk_chk.get("position_cap_pct") or 25)
        clamped_pct = max(5.0, min(safe_float(payload.get("planned_pct"), 15.0), float(cap_pct)))
        rb = db.fetchone_dict("SELECT slots_json FROM user_risk_book WHERE user_id = ?", [user_id])
        slots = _decode_json(rb["slots_json"], []) if rb else []
        while len(slots) < 5:
            slots.append({"slot_idx": len(slots), "symbol": "", "status": "EMPTY"})
        # Anti-clobber: strictly find an EMPTY unlocked slot
        empty_idx = next((i for i, s in enumerate(slots) if not s.get("symbol") and not s.get("locked_at")), None)
        if empty_idx is None:
            raise HTTPException(status_code=409, detail="当前 5 个仓位槽位均已占用或锁定，请先释放空槽后再写入")
        slots[empty_idx] = {
            "slot_idx": empty_idx,
            "symbol": sym,
            "name": name,
            "theme": str(payload.get("theme") or "参谋提案"),
            "trig": safe_float(payload.get("strike_low"), 0.0),
            "stop": safe_float(payload.get("stop_price"), 0.0),
            "target": safe_float(payload.get("target_price"), 0.0),
            "planned_pct": clamped_pct,
            "note": str(row.get("rationale") or "")[:140],
            "status": "WAITING",
            "locked_at": None,
        }
        if rb is None:
            db.execute(
                """
                INSERT INTO user_risk_book (user_id, sop_regime, sop_theme, sop_picks_json, slots_json, trade_logs_json, updated_at)
                VALUES (?, '', '', '[]', ?, '[]', ?)
                """,
                [user_id, json.dumps(slots, ensure_ascii=False), now],
            )
        else:
            db.execute(
                "UPDATE user_risk_book SET slots_json = ?, updated_at = ? WHERE user_id = ?",
                [json.dumps(slots, ensure_ascii=False), now, user_id],
            )
        target_ref = f"slot_{empty_idx}"

    elif ptype == "STRATEGY_EVOLUTION":
        # Strictly create a SHADOW/PROPOSED evolution proposal — never mutate ACTIVE version directly
        ev_id = f"sevp_{uuid.uuid4().hex[:12]}"
        strat_id = str(payload.get("strategy_id") or "first_board_pullback").strip()[:32]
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
            base_metrics = _decode_json((active_ver or {}).get("summary_json"), {})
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
        SET status = ?, payload_json = ?, target_ref_id = ?, resolved_at = ?
        WHERE proposal_id = ?
        """,
        [final_status, json.dumps(payload, ensure_ascii=False), target_ref, now, proposal_id],
    )
    write_audit_log(
        db,
        category="admin_action" if ptype == "STRATEGY_EVOLUTION" else "user_action",
        action="agent_proposal_accept",
        actor_user_id=user_id,
        resource_type="agent_proposal",
        resource_id=proposal_id,
        detail={"proposal_type": ptype, "target_ref_id": target_ref, "status": final_status},
    )
    updated = db.fetchone_dict("SELECT * FROM agent_proposals WHERE proposal_id = ?", [proposal_id])
    return _format_proposal_row(updated or row)
