"""User Research Pool & AI Auto-Grading Engine (S重点盯 / A关注 / B观望 / 淘汰回避) with Pure-Chinese Trader Explanations."""

from __future__ import annotations

import json
import uuid
from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.domains.audit.logger import write_audit_log
from app.domains.membership.entitlement import (
    enforce_monthly_quota,
    get_monthly_research_pool_count,
    get_user_quota_lock,
)
from app.domains.screener.pool_analysis import analyze_pool_stock
from app.domains.screener.pool_defense import planned_allocation, retain_context
from app.domains.screener.pool_records import current, prepare_manual, version
from app.domains.screener.selection import SelectionRef, capture_selection
from app.domains.trading_agent.profile_service import lock_member
from app.engines.v3_buy_lifecycle import (
    ENTRY_MODE_LABELS_CN,
    LIFECYCLE_LABELS_CN,
    compute_v3_defense_levels,
    infer_default_entry_mode,
)
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _level(row: dict[str, Any], summary: dict[str, Any], key: str) -> float | None:
    value = safe_float(row.get(key), safe_float(summary.get(key)))
    return round(value, 2) if value > 0 else None


def list_research_pool(db: DuckDBClient, user_id: str) -> list[dict[str, Any]]:
    if not user_id or user_id=="user-demo-trader":
        return []
    rows = db.fetchall_dicts(
        """
        SELECT p.pool_id, p.symbol, p.name, p.source_tag, p.ai_grade, p.pattern_label,
               p.ai_summary_json, p.strike_low, p.strike_high, p.stop_price, p.target_price,
               p.rr_ratio, p.added_at, p.analyzed_at,
               COALESCE(p.lifecycle_stage, 'WATCHING') AS lifecycle_stage,
               COALESCE(p.entry_mode, 'RIGHT_DIP') AS entry_mode,
               p.entry_price, CAST(p.entry_date AS VARCHAR) AS entry_date,
               COALESCE(p.tp1_price, 0.0) AS tp1_price,
               COALESCE(p.trailing_stop, 0.0) AS trailing_stop,
               COALESCE(p.watch_days, 0) AS watch_days,
               COALESCE(p.exit_reason, '') AS exit_reason,
               p.stage_updated_at, m.updated_at AS meta_updated_at,
               m.plan_status, m.planned_pct, m.source_strategy,
               COALESCE(m.origin_type, 'MANUAL') AS origin_type,
               COALESCE(m.agent_pick_id, '') AS agent_pick_id,
               CAST(m.added_trade_date AS VARCHAR) AS added_trade_date,
               m.alerts_mounted, m.ma5, m.ma10, m.peak_chip,
               m.audit_t1_open_pct, m.audit_t1_high_pct, m.audit_t1_close_pct,
               m.audit_t3_close_pct, m.audit_note
        FROM user_research_pool p
        LEFT JOIN user_battle_plan_meta m
          ON m.user_id = p.user_id AND UPPER(m.symbol) = UPPER(p.symbol)
        WHERE p.user_id = ?
          AND COALESCE(m.plan_status, 'READY') <> 'AI_ARCHIVED'
        ORDER BY CASE WHEN COALESCE(m.plan_status, '') = 'AI_PENDING' THEN 0 ELSE 1 END,
                 CASE p.ai_grade WHEN 'S' THEN 1 WHEN 'A' THEN 2 WHEN 'B' THEN 3 ELSE 4 END,
                 p.analyzed_at DESC
        """,
        [user_id],
    )
    from app.domains.monitor.quota_order import active_symbols

    rule_syms = active_symbols(db,user_id) if rows else set()
    pool_syms = [str(r["symbol"]).upper() for r in rows]
    from app.domains.market.radar_service import get_market_auction_map

    auc_map = get_market_auction_map(db, symbols=pool_syms) if pool_syms else {}
    out = []
    for r in rows:
        summary = (
            json.loads(r["ai_summary_json"])
            if isinstance(r["ai_summary_json"], str)
            else (r["ai_summary_json"] or {})
        )
        sym = str(r["symbol"]).upper()
        auc = auc_map.get(sym)

        ma5 = _level(r, summary, "ma5")
        ma10 = _level(r, summary, "ma10")
        peak_chip = _level(r, summary, "peak_chip")
        grade = str(r["ai_grade"])
        default_pct = 20 if grade == "S" else (15 if grade == "A" else (10 if grade == "B" else 0))
        out.append(
            {
                "pool_id": str(r["pool_id"]),
                "version": version(r),
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": str(r["name"]),
                "source_tag": str(r["source_tag"]),
                "ai_grade": grade,
                "pattern_label": str(r["pattern_label"]),
                "ai_summary": summary,
                "strike_low": _level(r, summary, "strike_low"),
                "strike_high": _level(r, summary, "strike_high"),
                "stop_price": _level(r, summary, "stop_price"),
                "target_price": _level(r, summary, "target_price"),
                "rr_ratio": _level(r, summary, "rr_ratio"),
                "analyzed_at": str(r["analyzed_at"]),
                "ma5": ma5,
                "ma10": ma10,
                "peak_chip": peak_chip,
                "plan_status": str(r.get("plan_status") or ("READY" if grade in ("S", "A") else "WATCH")),
                "origin_type": str(r.get("origin_type") or "MANUAL"),
                "agent_pick_id": str(r.get("agent_pick_id") or ""),
                "planned_pct": planned_allocation(r, summary, default_pct),
                "source_strategy": str(r.get("source_strategy") or r["source_tag"]),
                "added_trade_date": str(r["added_trade_date"])[:10] if r.get("added_trade_date") else "",
                "alerts_mounted": sym in rule_syms,
                "audit_t1_open_pct": r.get("audit_t1_open_pct"),
                "audit_t1_high_pct": r.get("audit_t1_high_pct"),
                "audit_t1_close_pct": r.get("audit_t1_close_pct"),
                "audit_t3_close_pct": r.get("audit_t3_close_pct"),
                "audit_note": str(r.get("audit_note") or ""),
                "auc_day":auc.get("tradeDate") if auc else None,
                "auc_pct": auc["aucPct"] if auc else None,
                "auc_strength": int(auc["aucStrength"]) if auc else None,
                "auc_signal": str(auc["signal"]) if auc else None,
                "auc_amt_yi": auc["aucAmtYi"] if auc else None,
                "auc_vol_ratio": auc["aucVolRatio"] if auc else None,
                "lifecycle_stage": str(r.get("lifecycle_stage") or "WATCHING"),
                "lifecycle_label": LIFECYCLE_LABELS_CN.get(
                    str(r.get("lifecycle_stage") or "WATCHING"), "观察等买点"
                ),
                "entry_mode": str(r.get("entry_mode") or "RIGHT_DIP"),
                "entry_mode_label": ENTRY_MODE_LABELS_CN.get(
                    str(r.get("entry_mode") or "RIGHT_DIP"), "缩量右侧回踩确认"
                ),
                "entry_price": round(safe_float(r["entry_price"]), 2)
                if r.get("entry_price") is not None
                else None,
                "entry_date": str(r["entry_date"])[:10] if r.get("entry_date") else None,
                "tp1_price": round(safe_float(r.get("tp1_price"), 0.0), 2),
                "trailing_stop": round(safe_float(r.get("trailing_stop"), 0.0), 2),
                "watch_days": int(r.get("watch_days") or 0),
                "exit_reason": str(r.get("exit_reason") or ""),
                "stage_updated_at": str(r["stage_updated_at"]) if r.get("stage_updated_at") else None,
            }
        )
    return out


def add_and_analyze_pool(
    db: DuckDBClient,
    user_id: str,
    symbols: list[str],
    source_tag: str = "选股入池",
    source_strategy: str = "",
    planned_pct: int | None = None,
    *,
    emit_audit: bool = True,
    refresh_list: bool = True,
    observation: bool = False,
    member_locked: bool = False,
    refresh_only: bool = False,
    selection: SelectionRef | None = None,
) -> list[dict[str, Any]]:
    now = datetime.now(UTC).replace(tzinfo=None)
    if not user_id or user_id == "user-demo-trader":
        raise HTTPException(403, "请先登录个人账户")
    if emit_audit and source_tag == "AI精选自动":
        raise HTTPException(422, "请使用自己的观察分组")
    scope = nullcontext(db) if member_locked else db.oltp_transaction()
    with get_user_quota_lock(user_id), scope as tx:
        req_syms = list(dict.fromkeys(s for s in (normalize_symbol(x) for x in symbols[:15]) if s))
        source = capture_selection(tx, req_syms, selection) if selection else None
        if (emit_audit or refresh_only) and not member_locked:
            lock_member(tx, user_id)
        if emit_audit:
            if not member_locked:
                for sym in sorted(req_syms):
                    prepare_manual(tx, user_id, sym)
            if req_syms:
                existing_rows = tx.fetchall_dicts(
                    "SELECT UPPER(symbol) AS sym FROM user_research_pool WHERE user_id = ?",
                    [user_id],
                )
                existing_syms = {str(r["sym"]) for r in existing_rows}
                if source and req_syms[0] in existing_syms:
                    raise HTTPException(409, "这只股票已有观察计划，已保留原来的入选依据")
                new_units = sum(1 for s in req_syms if s not in existing_syms)
                if new_units > 0:
                    used = get_monthly_research_pool_count(tx, user_id)
                    enforce_monthly_quota(
                        tx,
                        user_id,
                        used_count=used,
                        requested_units=new_units,
                        quota_key="research_pool_monthly",
                        item_label="研选池入池",
                    )
        added_symbols: list[str] = []
        for sym in req_syms:
            if not emit_audit:
                prior = tx.fetchone_dict(
                    "SELECT plan_status FROM user_battle_plan_meta WHERE user_id=? AND UPPER(symbol)=?",
                    [user_id,sym],
                )
                if prior and prior["plan_status"] in ("AI_PENDING","AI_ARCHIVED"):
                    raise HTTPException(409, "候选状态已变化，请刷新作战池")
                if refresh_only and not tx.fetchone_dict(
                    "SELECT pool_id FROM user_research_pool WHERE user_id=? AND UPPER(symbol)=?", [user_id,sym]
                ):
                    continue
            added_symbols.append(sym)
            analysis = analyze_pool_stock(tx, sym, source_tag=source_tag)
            existing = tx.fetchone_dict(
                """
                SELECT pool_id, added_at, ai_summary_json, lifecycle_stage, entry_mode, entry_price, entry_date,
                       watch_days, exit_reason, stage_updated_at, tp1_price, trailing_stop
                FROM user_research_pool WHERE user_id = ? AND UPPER(symbol) = ?
                """,
                [user_id, sym],
            )
            pid = str(existing["pool_id"]) if existing else f"pool-{uuid.uuid4().hex[:10]}"
            added_at = (
                existing["added_at"]
                if (existing is not None and existing.get("added_at") is not None)
                else now
            )
            cur_stage = str((existing or {}).get("lifecycle_stage") or "WATCHING")
            cur_mode = str(
                (existing or {}).get("entry_mode")
                or infer_default_entry_mode(
                    source_tag="竞价" if source_strategy == "v6_steady" else source_strategy or source_tag,
                    pattern_label=analysis["pattern_label"],
                    has_today_zt=analysis["ai_summary"].get("today_board", False),
                )
            )
            summary_obj = dict(analysis["ai_summary"])
            retain_context(summary_obj, existing, cur_stage)
            if planned_pct is not None:
                summary_obj.pop("desk_planned_pct", None)
            if source:
                if source["source"] == "research" and source["day"] != str(summary_obj.get("trade_date"))[:10]:
                    raise HTTPException(409, "研究日期已有变化，请刷新后再确认加入")
                summary_obj["selection"] = source
            pending = analysis["ai_grade"] == "PENDING"
            defense = {"tp1_price": 0.0, "trailing_stop": 0.0}
            if not pending and analysis["strike_low"] is not None:
                defense = compute_v3_defense_levels(
                    entry_price=safe_float((existing or {}).get("entry_price") or summary_obj["price"]),
                    struct_low=analysis["strike_low"],
                    entry_mode=cur_mode,
                    ma5=analysis["ma5"],
                    ma10=analysis["ma10"],
                )
                summary_obj["v3_action_hint"] = defense["defense_note"]
                summary_obj["hard_stop_price"] = defense["hard_stop_price"]
            if existing and cur_stage == "HOLDING":
                # A transient market gap or routine re-grade cannot reset an existing defense.
                for key in ("tp1_price", "trailing_stop"):
                    defense[key] = max(safe_float(existing.get(key)), safe_float(defense.get(key)))
            tx.execute(
                """
                INSERT OR REPLACE INTO user_research_pool
                (pool_id, user_id, symbol, name, source_tag, ai_grade, pattern_label,
                 ai_summary_json, strike_low, strike_high, stop_price, target_price,
                 rr_ratio, lifecycle_stage, entry_mode, entry_price, entry_date,
                 tp1_price, trailing_stop, watch_days, exit_reason, stage_updated_at,
                 added_at, analyzed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    pid,
                    user_id,
                    analysis["symbol"],
                    analysis["name"],
                    analysis["source_tag"],
                    analysis["ai_grade"],
                    analysis["pattern_label"],
                    json.dumps(summary_obj, ensure_ascii=False),
                    analysis["strike_low"],
                    analysis["strike_high"],
                    analysis["stop_price"],
                    analysis["target_price"],
                    analysis["rr_ratio"],
                    cur_stage,
                    cur_mode,
                    (existing or {}).get("entry_price"),
                    (existing or {}).get("entry_date"),
                    defense["tp1_price"],
                    defense["trailing_stop"],
                    int((existing or {}).get("watch_days") or 0),
                    str((existing or {}).get("exit_reason") or ""),
                    (existing or {}).get("stage_updated_at") or now,
                    added_at,
                    now,
                ],
            )
            grade = analysis["ai_grade"]
            p_pct = (
                planned_pct
                if planned_pct is not None
                else (20 if grade == "S" else (15 if grade == "A" else (10 if grade == "B" else 0)))
            )
            existing_meta = tx.fetchone_dict(
                "SELECT added_trade_date, planned_pct, source_strategy, origin_type, agent_pick_id, alerts_mounted, audit_t1_open_pct, audit_t1_high_pct, audit_t1_close_pct, audit_t3_close_pct, audit_note, plan_status FROM user_battle_plan_meta WHERE user_id = ? AND UPPER(symbol) = ?",
                [user_id, sym],
            )
            tx.execute(
                """
                INSERT OR REPLACE INTO user_battle_plan_meta
                (user_id, symbol, plan_status, planned_pct, source_strategy, added_trade_date,
                 alerts_mounted, ma5, ma10, peak_chip,
                 audit_t1_open_pct, audit_t1_high_pct, audit_t1_close_pct, audit_t3_close_pct, audit_note, updated_at,origin_type,agent_pick_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    user_id,
                    analysis["symbol"],
                    str(
                        (existing_meta or {}).get("plan_status")
                        or ("READY" if grade in ("S", "A") and not observation else "WATCH")
                    ),
                    (existing_meta or {}).get("planned_pct", p_pct) if planned_pct is None else p_pct,
                    source_strategy or (existing_meta or {}).get("source_strategy") or source_tag,
                    (existing_meta or {}).get("added_trade_date")
                    or (None if pending else summary_obj["trade_date"]),
                    bool((existing_meta or {}).get("alerts_mounted", False)),
                    analysis["ma5"],
                    analysis["ma10"],
                    analysis["peak_chip"],
                    (existing_meta or {}).get("audit_t1_open_pct"),
                    (existing_meta or {}).get("audit_t1_high_pct"),
                    (existing_meta or {}).get("audit_t1_close_pct"),
                    (existing_meta or {}).get("audit_t3_close_pct"),
                    str((existing_meta or {}).get("audit_note") or ""),
                    now,(existing_meta or {}).get("origin_type") or "MANUAL",(existing_meta or {}).get("agent_pick_id"),
                ],
            )
        if emit_audit and added_symbols:
            write_audit_log(
                tx,
                category="user_action",
                action="research_pool_update",
                actor_user_id=user_id,
                resource_type="research_pool",
                resource_id="",
                detail={"op": "add"},
            )
    return list_research_pool(db, user_id) if refresh_list else []


def update_battle_plan_meta(
    db: DuckDBClient,
    user_id: str,
    symbol: str,
    *,
    plan_status: str | None = None,
    planned_pct: int | None = None,
    alerts_mounted: bool | None = None,
    expected: str | None = None,
) -> list[dict[str, Any]]:
    sym = normalize_symbol(symbol)
    with get_user_quota_lock(user_id), db.oltp_transaction() as tx:
        lock_member(tx,user_id)
        record = tx.fetchone_dict("SELECT pool_id FROM user_research_pool WHERE user_id=? AND UPPER(symbol)=?",[user_id,sym])
        if not record:
            raise HTTPException(404, "观察记录已移出，请刷新作战池")
        row = current(tx, user_id, record["pool_id"], expected)
        existing = tx.fetchone_dict(
            "SELECT * FROM user_battle_plan_meta WHERE user_id = ? AND UPPER(symbol) = ?",
            [user_id, sym],
        )
        now = datetime.now(UTC).replace(tzinfo=None)
        if not existing:
            raise HTTPException(409,"还没有对应的计划，请重新核对观察记录")
        if planned_pct is not None:
            raw = row["ai_summary_json"]
            summary = json.loads(raw) if isinstance(raw, str) else raw
            if summary and "desk_planned_pct" in summary:
                summary.pop("desk_planned_pct")
                tx.execute(
                    "UPDATE user_research_pool SET ai_summary_json=? WHERE user_id=? AND pool_id=?",
                    [json.dumps(summary, ensure_ascii=False), user_id, row["pool_id"]],
                )
        # Compatibility clients still submit a checkbox. Only saved rules can enable monitoring.
        from app.domains.monitor.quota_order import active_symbols

        mounted = sym in active_symbols(tx,user_id)
        tx.execute(
            """
            UPDATE user_battle_plan_meta
            SET plan_status = ?, planned_pct = ?, alerts_mounted = ?, updated_at = ?
            WHERE user_id = ? AND UPPER(symbol) = ?
            """,
            [
                plan_status if plan_status is not None else existing["plan_status"],
                planned_pct if planned_pct is not None else existing["planned_pct"],
                mounted,
                now,
                user_id,
                sym,
            ],
        )
        write_audit_log(
            tx,
            category="user_action",
            action="research_pool_update",
            actor_user_id=user_id,
            resource_type="battle_plan_meta",
            resource_id="",
            detail={"op": "update_meta", "alerts_mounted": mounted},
        )
    return list_research_pool(db, user_id)
