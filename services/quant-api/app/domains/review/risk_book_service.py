"""User-isolated Risk Book, 5-slot conditional tracker & behavioral discipline ledger service."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.auth.security import ensure_user_risk_book
from app.domains.audit.logger import write_audit_log
from app.schemas import ConvertSlotToLogRequest, RiskBookPayload
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change


def _enrich_slots_with_live_tracking(
    db: DuckDBClient,
    slots: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    quote_map: dict[str, dict[str, Any]] = {}
    snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if snap_td is not None:
        q_rows = db.fetchall_dicts(
            "SELECT symbol, close, pct_chg FROM screener_daily_snapshot WHERE trade_date = ?",
            [str(snap_td)],
        )
        quote_map = {str(r["symbol"]).upper(): r for r in q_rows}
    else:
        latest_td = db.fetch_scalar("SELECT MAX(trade_date) FROM daily_quotes")
        if latest_td:
            q_rows = db.fetchall_dicts(
                "SELECT symbol, close, pct_chg FROM daily_quotes WHERE trade_date = ?",
                [str(latest_td)],
            )
            quote_map = {str(r["symbol"]).upper(): r for r in q_rows}

    enriched: list[dict[str, Any]] = []
    for idx in range(5):
        raw = slots[idx] if idx < len(slots) else {"slot_idx": idx, "symbol": "", "status": "EMPTY"}
        slot = {
            "slot_idx": idx,
            "symbol": str(raw.get("symbol") or "").strip().upper(),
            "name": str(raw.get("name") or ""),
            "theme": str(raw.get("theme") or ""),
            "trig": round(safe_float(raw.get("trig"), 0.0), 2),
            "stop": round(safe_float(raw.get("stop"), 0.0), 2),
            "target": round(safe_float(raw.get("target"), 0.0), 2),
            "planned_pct": round(safe_float(raw.get("planned_pct"), 0.0), 1),
            "note": str(raw.get("note") or ""),
            "status": str(raw.get("status") or ("WAITING" if raw.get("symbol") else "EMPTY")),
            "locked_at": raw.get("locked_at"),
            "live_price": None,
            "live_chg_pct": None,
            "dist_to_trig_pct": None,
            "dist_to_stop_pct": None,
            "dist_to_target_pct": None,
            "track_signal": "EMPTY",
        }
        sym = slot["symbol"]
        if sym:
            q = quote_map.get(sym)
            live_px = round(safe_float(q["close"], slot["trig"]), 2) if q else slot["trig"]
            live_chg = round(safe_float(q["pct_chg"], 0.0), 2) if q else 0.0
            slot["live_price"] = live_px
            slot["live_chg_pct"] = live_chg
            slot["dist_to_trig_pct"] = safe_pct_change(live_px, slot["trig"], 0.0) if slot["trig"] > 0 else 0.0
            slot["dist_to_stop_pct"] = safe_pct_change(live_px, slot["stop"], 0.0) if slot["stop"] > 0 else 0.0
            slot["dist_to_target_pct"] = (
                safe_pct_change(slot["target"], live_px, 0.0) if live_px > 0 and slot["target"] > 0 else 0.0
            )

            if slot["stop"] > 0 and live_px <= slot["stop"]:
                slot["track_signal"] = "STOP_BREACHED"
            elif slot["target"] > 0 and live_px >= slot["target"]:
                slot["track_signal"] = "TARGET_HIT"
            elif slot["trig"] > 0 and abs(safe_div(live_px - slot["trig"], slot["trig"], 1.0)) <= 0.025:
                slot["track_signal"] = "IN_STRIKE"
            else:
                slot["track_signal"] = "WAITING"
        enriched.append(slot)
    return enriched


def _compute_ledger_analytics(trade_logs: list[dict[str, Any]]) -> dict[str, Any]:
    a_logs = [x for x in trade_logs if x.get("mode") == "A_CORE_PULLBACK"]
    b_logs = [x for x in trade_logs if x.get("mode") == "B_CHASE_LAGGARD"]

    def _stats(items: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(items)
        if n == 0:
            return {"count": 0, "win_rate": 0.0, "avg_pnl": 0.0, "cum_return": 0.0}
        wins = sum(1 for x in items if safe_float(x.get("pnl_pct"), 0.0) > 0)
        pnls = [safe_float(x.get("pnl_pct"), 0.0) for x in items]
        equity = 1.0
        for p in pnls:
            equity *= max(0.05, 1.0 + p / 100.0)
        return {
            "count": n,
            "win_rate": round(safe_div(wins, n, 0.0) * 100.0, 1),
            "avg_pnl": round(safe_div(sum(pnls), n, 0.0), 2),
            "cum_return": round((equity - 1.0) * 100.0, 2),
        }

    ordered = sorted(trade_logs, key=lambda x: str(x.get("trade_date") or ""))
    labels: list[str] = ["初始基准"]
    curve_a: list[float] = [0.0]
    curve_b: list[float] = [0.0]
    eq_a = 1.0
    eq_b = 1.0
    for item in ordered:
        pnl = safe_float(item.get("pnl_pct"), 0.0)
        if item.get("mode") == "A_CORE_PULLBACK":
            eq_a *= max(0.05, 1.0 + pnl / 100.0)
        else:
            eq_b *= max(0.05, 1.0 + pnl / 100.0)
        labels.append(f"{str(item.get('trade_date', ''))[5:]} {item.get('name', '')}")
        curve_a.append(round((eq_a - 1.0) * 100.0, 2))
        curve_b.append(round((eq_b - 1.0) * 100.0, 2))

    return {
        "type_a": _stats(a_logs),
        "type_b": _stats(b_logs),
        "scissor_chart": {
            "labels": labels,
            "curve_a_pct": curve_a,
            "curve_b_pct": curve_b,
        },
    }


def load_risk_book(db: DuckDBClient, user_id: str) -> dict[str, Any]:
    ensure_user_risk_book(db, user_id, seed_demo=(user_id == "user-demo-trader"))
    row = db.fetchone_dict("SELECT * FROM user_risk_book WHERE user_id = ?", [user_id])
    assert row is not None
    sop_picks = (
        json.loads(row["sop_picks_json"]) if isinstance(row["sop_picks_json"], str) else (row["sop_picks_json"] or [])
    )
    raw_slots = json.loads(row["slots_json"]) if isinstance(row["slots_json"], str) else (row["slots_json"] or [])
    raw_logs = (
        json.loads(row["trade_logs_json"])
        if isinstance(row["trade_logs_json"], str)
        else (row["trade_logs_json"] or [])
    )
    return {
        "user_id": user_id,
        "sop_regime": str(row.get("sop_regime") or ""),
        "sop_theme": str(row.get("sop_theme") or ""),
        "sop_picks": sop_picks,
        "slots": _enrich_slots_with_live_tracking(db, raw_slots),
        "trade_logs": raw_logs,
        "analytics": _compute_ledger_analytics(raw_logs),
        "updated_at": str(row.get("updated_at") or ""),
    }


def save_risk_book(db: DuckDBClient, user_id: str, body: RiskBookPayload) -> dict[str, Any]:
    blocked_rows = db.fetchall_dicts(
        "SELECT DISTINCT UPPER(symbol) AS sym, name, pool_role FROM stock_selection_pool WHERE pool_role IN ('WATCH_META', 'REJECT')"
    )
    blocked_map = {str(r["sym"]): (str(r["name"]), str(r["pool_role"])) for r in blocked_rows}
    for sl in body.slots:
        sym = sl.symbol.strip().upper()
        if sym and sym in blocked_map:
            b_name, b_role = blocked_map[sym]
            raise HTTPException(
                status_code=422,
                detail=f"风控物理拦截：{b_name}({sym}) 属于 {b_role} 玄学退潮/淘汰后排反例，禁止锁入五格仓位槽！",
            )

    ensure_user_risk_book(db, user_id, seed_demo=False)
    slots_clean = [s.model_dump() for s in body.slots[:5]]
    while len(slots_clean) < 5:
        slots_clean.append({"slot_idx": len(slots_clean), "symbol": "", "status": "EMPTY"})

    logs_clean = [lg.model_dump() for lg in body.trade_logs]
    db.execute(
        """
        UPDATE user_risk_book
        SET sop_regime = ?, sop_theme = ?, sop_picks_json = ?,
            slots_json = ?, trade_logs_json = ?, updated_at = ?
        WHERE user_id = ?
        """,
        [
            body.sop_regime,
            body.sop_theme,
            json.dumps(body.sop_picks, ensure_ascii=False),
            json.dumps(slots_clean, ensure_ascii=False),
            json.dumps(logs_clean, ensure_ascii=False),
            datetime.now(UTC).replace(tzinfo=None),
            user_id,
        ],
    )
    write_audit_log(
        db,
        category="user_action",
        action="risk_book_save",
        actor_user_id=user_id,
        resource_type="risk_book",
        resource_id=user_id,
        detail={"active_slots": sum(1 for s in slots_clean if s.get("symbol")), "trade_logs_count": len(logs_clean)},
    )
    return load_risk_book(db, user_id)


def settle_slot_to_trade_log(
    db: DuckDBClient,
    user_id: str,
    slot_idx: int,
    body: ConvertSlotToLogRequest,
) -> dict[str, Any]:
    if slot_idx < 0 or slot_idx > 4:
        raise HTTPException(status_code=400, detail="仓位槽编号必须为 0~4")
    state = load_risk_book(db, user_id)
    slots = state["slots"]
    target_slot = slots[slot_idx]
    if not target_slot.get("symbol"):
        raise HTTPException(status_code=400, detail="该仓位槽为空，无法转为交割日志")

    pnl_pct = safe_pct_change(body.exit_price, body.entry_price, 0.0)
    latest_td = str(
        db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
        or db.fetch_scalar("SELECT MAX(trade_date) FROM market_pulse_daily")
        or "2026-11-27"
    )
    new_entry = {
        "id": f"log-{uuid.uuid4().hex[:8]}",
        "trade_date": latest_td,
        "symbol": target_slot["symbol"],
        "name": target_slot["name"] or target_slot["symbol"],
        "mode": body.mode,
        "entry_price": round(body.entry_price, 2),
        "exit_price": round(body.exit_price, 2),
        "pnl_pct": pnl_pct,
        "note": body.note or f"由五格盯盘计划 #{slot_idx + 1} 跟踪结算转入",
    }

    trade_logs = list(state["trade_logs"]) + [new_entry]
    if body.clear_slot:
        slots[slot_idx] = {
            "slot_idx": slot_idx,
            "symbol": "",
            "name": "",
            "theme": "",
            "trig": 0.0,
            "stop": 0.0,
            "target": 0.0,
            "planned_pct": 0.0,
            "note": "",
            "status": "EMPTY",
            "locked_at": None,
        }

    db.execute(
        """
        UPDATE user_risk_book
        SET slots_json = ?, trade_logs_json = ?, updated_at = ?
        WHERE user_id = ?
        """,
        [
            json.dumps(slots, ensure_ascii=False),
            json.dumps(trade_logs, ensure_ascii=False),
            datetime.now(UTC).replace(tzinfo=None),
            user_id,
        ],
    )
    write_audit_log(
        db,
        category="user_action",
        action="risk_book_save",
        actor_user_id=user_id,
        resource_type="risk_book",
        resource_id=f"{user_id}:{slot_idx}",
        detail={"op": "convert_log", "symbol": new_entry["symbol"], "pnl_pct": pnl_pct},
    )
    return load_risk_book(db, user_id)
