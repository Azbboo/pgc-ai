"""Real-Time Stock Monitoring Rule Engine (Price Below/Above, Stop-Loss, Surge, Volume Spike)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from app.domains.membership.entitlement import get_user_entitlement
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
        ("rule-demo-1", user_id, "CN_A", "EQUITY", "600410.SH", "华胜天成", "PRICE_BELOW", 13.95, "回踩5日线附近低吸区", True, None, now),
        ("rule-demo-2", user_id, "CN_A", "EQUITY", "600410.SH", "华胜天成", "STOP_LOSS", 12.10, "跌破强趋势底线无条件风控", True, None, now),
        ("rule-demo-3", user_id, "CN_A", "EQUITY", "300502.SZ", "新易盛", "PRICE_BELOW", 138.00, "光模块中军回踩均价线低吸", True, None, now),
        ("rule-demo-4", user_id, "CN_A", "EQUITY", "688256.SH", "寒武纪", "PCT_SURGE", 5.0, "国产算力芯片中军盘中强势拉升", True, None, now),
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
    ensure_demo_monitor_rules(db, user_id)
    rule_rows = db.fetchall_dicts(
        """
        SELECT rule_id, symbol, name, rule_type, threshold, note,
               enabled, last_triggered_at, created_at
        FROM monitor_rules
        WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'
        ORDER BY created_at DESC, rule_id DESC
        """,
        [user_id],
    )
    quote_map: dict[str, dict[str, Any]] = {}
    if rule_rows:
        sym_list = list(dict.fromkeys(str(r["symbol"]).upper() for r in rule_rows if r.get("symbol")))
        if sym_list:
            ph = ",".join(["?"] * len(sym_list))
            snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
            if snap_td is not None:
                snap_rows = db.fetchall_dicts(
                    f"""
                    SELECT UPPER(symbol) AS sym, close AS live_price, pct_chg AS live_pct, NULL AS live_vol
                    FROM screener_daily_snapshot
                    WHERE trade_date = ? AND UPPER(symbol) IN ({ph})
                    """,
                    [str(snap_td), *sym_list],
                )
                quote_map = {str(r["sym"]): r for r in snap_rows}
            else:
                latest_td = db.fetch_scalar("SELECT MAX(trade_date) FROM daily_quotes")
                if latest_td is not None:
                    dq_rows = db.fetchall_dicts(
                        f"""
                        SELECT UPPER(symbol) AS sym, close AS live_price, pct_chg AS live_pct, vol_mult_5d AS live_vol
                        FROM daily_quotes
                        WHERE trade_date = ? AND UPPER(symbol) IN ({ph})
                        """,
                        [str(latest_td), *sym_list],
                    )
                    quote_map = {str(r["sym"]): r for r in dq_rows}
    rows = [
        {
            **r,
            "live_price": (quote_map.get(str(r["symbol"]).upper()) or {}).get("live_price"),
            "live_pct": (quote_map.get(str(r["symbol"]).upper()) or {}).get("live_pct"),
            "live_vol": (quote_map.get(str(r["symbol"]).upper()) or {}).get("live_vol"),
        }
        for r in rule_rows
    ]
    ent = get_user_entitlement(db, user_id)
    is_unlimited = bool(ent.get("is_admin_bypass"))
    max_rules = max(0, int((ent.get("quotas") or {}).get("max_monitor_rules", 5)))
    enabled_rows = sorted(
        (r for r in rows if bool(r["enabled"])),
        key=lambda r: (str(r.get("created_at") or ""), str(r["rule_id"])),
    )
    active_ids = {
        str(r["rule_id"])
        for r in (enabled_rows if is_unlimited else enabled_rows[:max_rules])
    }

    out = []
    for r in rows:
        live_px = safe_float(r.get("live_price"), 0.0)
        thr = safe_float(r.get("threshold"), 0.0)
        rtype = str(r["rule_type"])
        rid = str(r["rule_id"])
        is_enabled = bool(r["enabled"])
        dist = safe_pct_change(live_px, thr, 0.0) if (live_px > 0 and thr > 0 and rtype in ("PRICE_BELOW", "PRICE_ABOVE", "STOP_LOSS")) else None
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
                "over_limit_paused": is_enabled and (rid not in active_ids),
                "live_price": round(live_px, 2) if live_px > 0 else None,
                "live_pct": round(safe_float(r.get("live_pct"), 0.0), 2) if r.get("live_pct") is not None else None,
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
) -> dict[str, Any]:
    sym = normalize_symbol(symbol)
    rid = f"rule-{uuid.uuid4().hex[:10]}"
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT INTO monitor_rules
        (rule_id, user_id, market, asset_class, symbol, name, rule_type, threshold, note, enabled, last_triggered_at, created_at)
        VALUES (?, ?, 'CN_A', 'EQUITY', ?, ?, ?, ?, ?, TRUE, NULL, ?)
        """,
        [rid, user_id, sym, name.strip() or sym, rule_type, round(safe_float(threshold), 2), note.strip()[:200], now],
    )
    rules = list_monitor_rules(db, user_id)
    hit = next((x for x in rules if x["rule_id"] == rid), None)
    if hit is not None:
        return hit
    if rules:
        return rules[0]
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
) -> list[dict[str, Any]]:
    """Evaluate earliest `max_monitor_rules` active monitoring rules against live ticks."""
    ensure_demo_monitor_rules(db, user_id)
    rows = db.fetchall_dicts(
        "SELECT rule_id, symbol, name, rule_type, threshold, note FROM monitor_rules "
        "WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A' AND enabled = TRUE "
        "ORDER BY created_at ASC, rule_id ASC",
        [user_id],
    )
    ent = get_user_entitlement(db, user_id)
    if not ent.get("is_admin_bypass"):
        max_rules = max(0, int((ent.get("quotas") or {}).get("max_monitor_rules", 5)))
        rows = rows[:max_rules]
    alerts: list[dict[str, Any]] = []
    for r in rows:
        sym = str(r["symbol"]).upper()
        tick = tick_map.get(sym)
        if not tick:
            continue
        px = safe_float(tick.get("price"), 0.0)
        pct = safe_float(tick.get("pct_chg"), 0.0)
        thr = safe_float(r["threshold"], 0.0)
        rtype = str(r["rule_type"])

        hit = False
        severity = "gold"
        msg = ""
        if rtype == "PRICE_BELOW" and px > 0 and px <= thr:
            hit = True
            msg = f"【到价低吸】{r['name']} 现价 {px:.2f} 已到达设定低吸线 {thr:.2f}"
        elif rtype == "STOP_LOSS" and px > 0 and px <= thr:
            hit = True
            severity = "danger"
            msg = f"【破位止损】{r['name']} 现价 {px:.2f} 跌破止损线 {thr:.2f}，注意严守纪律"
        elif rtype == "PRICE_ABOVE" and px > 0 and px >= thr:
            hit = True
            msg = f"【突破预警】{r['name']} 现价 {px:.2f} 突破目标压力位 {thr:.2f}"
        elif rtype == "PCT_SURGE" and pct >= thr:
            hit = True
            msg = f"【盘中急拉】{r['name']} 当前涨幅 {pct:+.2f}% 超过设定阈值 {thr:+.1f}%"

        if hit:
            alerts.append(
                {
                    "rule_id": str(r["rule_id"]),
                    "symbol": sym,
                    "name": str(r["name"]),
                    "rule_type": rtype,
                    "severity": severity,
                    "live_price": px,
                    "live_pct": pct,
                    "message": msg,
                }
            )
    return alerts
