"""Real-Time Stock Monitoring Rule Engine (Price Below/Above, Stop-Loss, Surge, Volume Spike)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from app.domains.market.marks import (
    compute_snapshot_vol_mult_map as compute_snapshot_vol_mult_map,
)
from app.domains.market.marks import (
    display_marks,
)
from app.domains.market.marks import (
    intraday_elapsed_trading_fraction as intraday_elapsed_trading_fraction,
)
from app.domains.market.pulse_fields import observed
from app.domains.membership.entitlement import get_user_entitlement
from app.domains.monitor.plan_rules import annotate_rules
from app.domains.monitor.quota_order import selected
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change

RULE_LABELS: dict[str, str] = {
    "PRICE_BELOW": "到价低吸提醒",
    "PRICE_ABOVE": "突破价位提醒",
    "STOP_LOSS": "破位止损预警",
    "PCT_SURGE": "盘中急拉异动",
    "VOL_SPIKE": "盘中放量倍增",
}


def ensure_demo_monitor_rules(db: DuckDBClient, user_id: str) -> None:
    if user_id != "user-demo-trader":
        return
    cnt = int(
        db.fetch_scalar(
            "SELECT COUNT(*) FROM monitor_rules WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'",
            [user_id],
        )
        or 0
    )
    if cnt > 0:
        return
    now = datetime.now(UTC).replace(tzinfo=None)
    demo_rules = [
        (
            "rule-demo-1",
            user_id,
            "CN_A",
            "EQUITY",
            "600410.SH",
            "华胜天成",
            "PRICE_BELOW",
            13.95,
            "回踩5日线附近低吸区",
            True,
            None,
            now,
        ),
        (
            "rule-demo-2",
            user_id,
            "CN_A",
            "EQUITY",
            "600410.SH",
            "华胜天成",
            "STOP_LOSS",
            12.10,
            "跌破强趋势底线无条件风控",
            True,
            None,
            now,
        ),
        (
            "rule-demo-3",
            user_id,
            "CN_A",
            "EQUITY",
            "300502.SZ",
            "新易盛",
            "PRICE_BELOW",
            138.00,
            "光模块中军回踩均价线低吸",
            True,
            None,
            now,
        ),
        (
            "rule-demo-4",
            user_id,
            "CN_A",
            "EQUITY",
            "688256.SH",
            "寒武纪",
            "PCT_SURGE",
            5.0,
            "国产算力芯片中军盘中强势拉升",
            True,
            None,
            now,
        ),
    ]
    db.executemany(
        """
        INSERT OR IGNORE INTO monitor_rules
        (rule_id, user_id, market, asset_class, symbol, name, rule_type, threshold, note, enabled, last_triggered_at, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        demo_rules,
    )


def list_monitor_rules(db: DuckDBClient, user_id: str) -> list[dict[str, Any]]:
    if not user_id or user_id == "user-demo-trader":
        return []
    rule_rows = db.fetchall_dicts(
        """
        SELECT rule_id, symbol, name, rule_type, threshold, note,
               enabled, last_triggered_at, created_at, meta_json
        FROM monitor_rules
        WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'
        ORDER BY created_at DESC, rule_id DESC
        """,
        [user_id],
    )
    annotate_rules(db, user_id, rule_rows)
    symbols = list(dict.fromkeys(r["symbol"].upper() for r in rule_rows if r.get("symbol")))
    marks = display_marks(db, symbols)
    rows = []
    for r in rule_rows:
        mark = marks.get(r["symbol"].upper(), {})
        rows.append(
            {
                **r,
                "live_price": mark.get("price"),
                "live_vol": mark.get("volMult"),
                "live_pct": mark.get("chg"),
                "quote_day": mark.get("quote_day"),
                "synced_at": mark.get("synced_at"),
            }
        )
    ent = get_user_entitlement(db, user_id)
    active_ids = {r["rule_id"] for r in selected(db, user_id, "CN_A", rows, ent)}

    out = []
    for r in rows:
        live_px = safe_float(r.get("live_price"), 0.0)
        live_vol_raw = r.get("live_vol")
        live_vol = round(safe_float(live_vol_raw, 0.0), 2) if live_vol_raw is not None else None
        thr = safe_float(r.get("threshold"), 0.0)
        rtype = str(r["rule_type"])
        rid = str(r["rule_id"])
        is_enabled = bool(r["enabled"])
        if live_px > 0 and thr > 0 and rtype in ("PRICE_BELOW", "PRICE_ABOVE", "STOP_LOSS"):
            dist = safe_pct_change(live_px, thr, 0.0)
        elif rtype == "VOL_SPIKE" and live_vol is not None and live_vol > 0 and thr > 0:
            dist = safe_pct_change(live_vol, thr, 0.0)
        else:
            dist = None
        out.append(
            {
                "rule_id": rid,
                "symbol": str(r["symbol"]),
                "name": str(r["name"]),
                "rule_type": rtype,
                "rule_label": RULE_LABELS.get(rtype, rtype),
                "threshold": round(thr, 2),
                "note": str(r.get("note") or ""),
                "enabled": is_enabled,
                "over_limit_paused": is_enabled and not r.get("plan_stale") and (rid not in active_ids),
                "plan_link": r.get("plan_link"),
                "plan_stale": bool(r.get("plan_stale")),
                "quote_day": r["quote_day"],
                "synced_at": r["synced_at"],
                "live_price": round(live_px, 2) if live_px > 0 else None,
                "live_pct": round(safe_float(r.get("live_pct"), 0.0), 2)
                if r.get("live_pct") is not None
                else None,
                "live_vol": live_vol,
                "dist_pct": dist,
                "last_triggered_at": str(r["last_triggered_at"]) if r.get("last_triggered_at") else None,
            }
        )
    return out


def create_monitor_rule(
    db: DuckDBClient,
    user_id: str,
    symbol: str,
    name: str,
    rule_type: str,
    threshold: float,
    note: str = "",
    meta_json: str | None = None,
    *, refresh: bool = True,
) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    rid = f"rule-{uuid.uuid4().hex[:10]}"
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT INTO monitor_rules
        (rule_id, user_id, market, asset_class, symbol, name, rule_type, threshold, note, enabled, last_triggered_at, created_at, meta_json)
        VALUES (?, ?, 'CN_A', 'EQUITY', ?, ?, ?, ?, ?, TRUE, NULL, ?, ?)
        """,
        [
            rid,
            user_id,
            sym,
            name.strip() or sym,
            rule_type,
            round(safe_float(threshold), 2),
            note.strip()[:200],
            now,
            meta_json,
        ],
    )
    if not refresh:
        return {"rule_id":rid}
    rules = list_monitor_rules(db, user_id)
    hit = next((x for x in rules if x["rule_id"] == rid), None)
    if hit is not None:
        return hit
    return {
        "rule_id": rid,
        "symbol": sym,
        "name": name.strip() or sym,
        "rule_type": rule_type,
        "rule_label": RULE_LABELS.get(rule_type, rule_type),
        "threshold": round(safe_float(threshold), 2),
        "note": note.strip()[:200],
        "enabled": True,
        "over_limit_paused": False,
        "live_price": None,
        "live_pct": None,
        "dist_pct": None,
        "last_triggered_at": None,
    }


def evaluate_rules_for_ticks(
    db: DuckDBClient,
    user_id: str,
    tick_map: dict[str, dict[str, Any]],
    *, at:datetime|None=None, checked:list[dict[str, Any]]|None=None,
) -> list[dict[str, Any]]:
    """Evaluate the same eligible subset shown on the account and rule pages."""
    if not user_id or user_id == "user-demo-trader":
        return []
    rows = db.fetchall_dicts(
        "SELECT rule_id, symbol, name, rule_type, threshold, note, meta_json, created_at FROM monitor_rules "
        "WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' AND enabled = TRUE "
        "ORDER BY created_at ASC, rule_id ASC",
        [user_id],
    )
    annotate_rules(db, user_id, rows)
    rows = selected(db, user_id, "CN_A", rows, get_user_entitlement(db, user_id))
    # A batch collected before activation or repricing is not evidence for a new rule.
    moment=at.astimezone(UTC).replace(tzinfo=None) if at and at.tzinfo else at
    changed=set()
    if rows and moment:
        changed={r["resource_id"] for r in db.fetchall_dicts(
            """SELECT DISTINCT resource_id FROM audit_logs WHERE actor_user_id=?
               AND created_at>? AND resource_type='monitor_rule'
               AND action IN ('monitor_rule_toggle','monitor_rule_reprice')""",
            [user_id,moment])}
    alerts: list[dict[str, Any]] = []
    for r in rows:
        if moment and (not r.get("created_at") or r["created_at"]>moment or r["rule_id"] in changed):
            continue
        sym = str(r["symbol"]).upper()
        tick = tick_map.get(sym)
        if not tick:
            continue
        px = safe_float(tick.get("price"), 0.0)
        pct = observed(tick.get("pct_chg"))
        thr = safe_float(r["threshold"], 0.0)
        rtype = str(r["rule_type"])

        if px <= 0 or thr <= 0 or rtype not in RULE_LABELS:
            continue
        if rtype=="PCT_SURGE" and pct is None:
            continue
        if rtype=="VOL_SPIKE" and not observed(tick.get("vol_mult"),positive=True):
            continue
        if checked is not None:
            checked.append(r)
        hit = False
        severity = "gold"
        msg = ""
        if rtype == "PRICE_BELOW" and px > 0 and px <= thr:
            hit = True
            msg = f"{r['name']} 观测价 {px:.2f} 元，符合股价 ≤ {thr:.2f} 元"
        elif rtype == "STOP_LOSS" and px > 0 and px <= thr:
            hit = True
            severity = "danger"
            msg = f"{r['name']} 观测价 {px:.2f} 元，符合防守条件 ≤ {thr:.2f} 元"
        elif rtype == "PRICE_ABOVE" and px > 0 and px >= thr:
            hit = True
            msg = f"{r['name']} 观测价 {px:.2f} 元，符合股价 ≥ {thr:.2f} 元"
        elif rtype == "PCT_SURGE" and pct is not None and pct >= thr:
            hit = True
            msg = f"{r['name']} 涨幅 {pct:+.2f}%，符合涨幅 ≥ {thr:.2f}%"
        elif rtype == "VOL_SPIKE":
            vol_m = safe_float(tick.get("vol_mult"), 0.0)
            if vol_m > 0 and thr > 0 and vol_m >= thr:
                hit = True
                msg = f"{r['name']} 量比 {vol_m:.2f} 倍，符合量比 ≥ {thr:.2f} 倍"

        if hit:
            alert_obj: dict[str, Any] = {
                "rule_id": str(r["rule_id"]),
                "symbol": sym,
                "name": str(r["name"]),
                "rule_type": rtype,
                "severity": severity,
                "source": "rule",
                "threshold": thr,
                "priority": 1 if rtype == "STOP_LOSS" else 2 if r.get("plan_link") else 4,
                **(r.get("plan_link") or {}),
                "live_price": px,
                "live_pct": pct,
                "message": msg,
            }
            if rtype == "VOL_SPIKE":
                alert_obj["live_vol"] = round(safe_float(tick.get("vol_mult"), 0.0), 2)
            alerts.append(alert_obj)
    return alerts
