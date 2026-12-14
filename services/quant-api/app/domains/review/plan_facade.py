"""Personal plans. Only user_plan_versions records confirmed intent and its history.

All plan mutations go through commit_plan. The risk-book slots and research pool
are read-only entry points here. Only an explicit (id, version, symbol) link
can collapse one into a confirmed plan. Pending agent proposals are drafts,
never selectable for a fill or implicitly confirmed by reading this facade.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.domains.review.plan_entries import workspace_plans
from app.domains.review.plan_versions import commit_plan as commit_plan
from app.domains.review.plan_versions import list_versions
from app.domains.review.plan_versions import plan_history as plan_history
from app.domains.review.risk_book_service import _enrich_slots_with_live_tracking
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

Plan = dict[str, Any]


def _price(n: object) -> float | None:
    value = round(safe_float(n, 0.0), 2)
    return value if value > 0 else None


def _version(plan: Plan, generation: object) -> str:
    # Price alerts, display names and blinking status are not changes to the intended plan.
    terms = {k: v for k, v in plan.items() if k not in ("name", "status")}
    raw = json.dumps([terms, str(generation or "")], sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _pool_plan(row: Plan) -> Plan:
    raw = row.get("ai_summary_json")
    summary = json.loads(raw) if isinstance(raw, str) else raw
    reason = summary.get("why_watch") if isinstance(summary, dict) else ""
    stage = row["lifecycle_stage"]
    status = "已盯盘" if row["alerts_mounted"] else "观察中"
    if row["plan_status"] == "AI_PENDING":
        status = "待确认"
    elif stage == "HOLDING":
        status = "跟踪中"
    elif stage == "TRIGGERED":
        status = "已触发"
    plan = {
        "id": "pool:" + str(row["pool_id"]),
        "symbol": row["symbol"].upper(),
        "name": row["name"],
        "source": row.get("source_tag") or "研选",
        "status": status,
        "goal": str(reason or row.get("pattern_label") or "")[:1000],
        "low": _price(row["strike_low"]),
        "high": _price(row["strike_high"]),
        "stop": _price(row["trailing_stop"]) or _price(row["stop_price"]),
        "target": _price(row["tp1_price"]) or _price(row["target_price"]),
        "mode": row["entry_mode"],
        "planned_pct": row["planned_pct"],
    }
    if isinstance(summary, dict) and isinstance(summary.get("selection"), dict):
        plan["selection"] = {**summary["selection"], "analysis_day": summary.get("trade_date")}
    plan["version"] = _version(plan, row["added_at"])
    plan["saved_at"] = row["added_at"].replace(tzinfo=UTC).isoformat() if row["added_at"] else None
    return plan


def _core_plan(slot: Plan) -> Plan:
    idx = slot["slot_idx"]
    trigger = _price(slot["trig"])
    plan = {
        "id": f"slot:{idx}",
        "symbol": slot["symbol"],
        "name": slot["name"] or slot["symbol"],
        "source": f"核心计划 {idx + 1}",
        "status": {"STOP_BREACHED": "跌破防守", "TARGET_HIT": "触及目标", "IN_STRIKE": "到达区间"}.get(
            slot["track_signal"], "观察中"
        ),
        "goal": (slot["note"] or slot["theme"])[:1000],
        "low": trigger,
        "high": trigger,
        "stop": _price(slot["stop"]),
        "target": _price(slot["target"]),
        "planned_pct": slot["planned_pct"],
    }
    plan["version"] = _version(plan, slot["locked_at"])
    plan["saved_at"] = slot.get("locked_at")
    return plan


def legacy_plans(db: DuckDBClient, owner: str) -> list[Plan]:
    # Read only. Opening the ledger must never initiate a sync or generate a plan.
    pool = db.fetchall_dicts(
        """SELECT p.pool_id, p.symbol, p.name, p.source_tag, p.pattern_label, p.ai_summary_json,
                  p.strike_low, p.strike_high, p.trailing_stop, p.stop_price, p.tp1_price, p.target_price,
                  p.lifecycle_stage, p.entry_mode, p.added_at, m.plan_status, m.planned_pct,
                  FALSE AS alerts_mounted
           FROM user_research_pool p
           LEFT JOIN user_battle_plan_meta m ON m.user_id = p.user_id AND UPPER(m.symbol) = UPPER(p.symbol)
           WHERE p.user_id = ? AND COALESCE(m.plan_status, '') NOT IN ('AI_ARCHIVED','AI_PENDING')
             AND COALESCE(p.lifecycle_stage, '') NOT IN ('EXITED', 'ELIMINATED')
           ORDER BY p.added_at DESC, p.pool_id""",
        [owner],
    )
    from app.domains.monitor.quota_order import active_symbols

    active = active_symbols(db, owner) if pool else set()
    plans = [_pool_plan({**row, "alerts_mounted": row["symbol"].upper() in active}) for row in pool]
    raw = db.fetch_scalar("SELECT slots_json FROM user_risk_book WHERE user_id = ?", [owner])
    slots = json.loads(raw) if isinstance(raw, str) else raw
    if slots and any(isinstance(s, dict) and s.get("symbol") for s in slots):
        active = _enrich_slots_with_live_tracking(db, [s if isinstance(s, dict) else {} for s in slots])
        plans.extend(_core_plan(s) for s in active if s["symbol"])
    return plans


def journal_plans(db: DuckDBClient, owner: str, *, include_sources: bool = False) -> list[Plan]:
    return workspace_plans(list_versions(db, owner), legacy_plans(db, owner), include_sources=include_sources)


def capture_plan(plans: list[Plan], symbol: str, key: str, version: str) -> Plan | None:
    if not key and not version:
        return None
    plan = next((p for p in plans if p["id"] == key and p["symbol"] == symbol), None)
    if not plan or (key.startswith("book:") and not version) or (version and version != plan["version"]):
        raise HTTPException(409 if version else 400, "关联计划已变动，请重新核对后再记账")
    return {
        **plan,
        "recorded_at": datetime.now(UTC).isoformat(),
    }


def plans(db: DuckDBClient, owner: str, *, archived: bool = False, entries: bool = False) -> list[Plan]:
    """Preserve the plan editor's two projections and its separate archive."""
    if entries and not archived:
        return journal_plans(db, owner, include_sources=True)
    return list_versions(db, owner, archived)


def drafts(db: DuckDBClient, owner: str) -> list[Plan]:
    """Unresolved plan suggestions only. An accepted proposal is not another plan."""
    return db.fetchall_dicts(
        """SELECT proposal_id,proposal_type,symbol,name,title,rationale,created_at,expires_at
           FROM agent_proposals
           WHERE user_id=? AND user_id<>'' AND market='CN_A' AND status='PENDING'
             AND proposal_type IN ('BATTLE_PLAN_UPSERT','RISK_BOOK_PLAN')
             AND (expires_at IS NULL OR expires_at>?)
           ORDER BY created_at DESC,proposal_id""",
        [owner, datetime.now(UTC).replace(tzinfo=None)],
    )


def overview(db: DuckDBClient, owner: str) -> dict[str, list[Plan]]:
    current = journal_plans(db, owner)
    return {
        "confirmed": [p for p in current if "book" in p],
        "unlinked": [p for p in current if "book" not in p],
        "drafts": drafts(db, owner),
        "archived": plans(db, owner, archived=True),
    }
