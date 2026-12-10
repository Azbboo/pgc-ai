"""Real-Time Stock Monitoring Rule Engine (Price Below/Above, Stop-Loss, Surge, Volume Spike)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.domains.membership.entitlement import get_user_entitlement
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float, safe_pct_change

RULE_LABELS: dict[str, str] = {
    "PRICE_BELOW": "到价低吸提醒",
    "PRICE_ABOVE": "突破价位提醒",
    "STOP_LOSS": "破位止损预警",
    "PCT_SURGE": "盘中急拉异动",
    "VOL_SPIKE": "盘中放量倍增",
}

_CN_TZ = ZoneInfo("Asia/Shanghai")


def intraday_elapsed_trading_fraction(
    trade_date: str,
    *,
    now_cn: datetime | None = None,
) -> float:
    """Return elapsed fraction of the 240-minute A-share continuous session (1.0 for closed/historical dates)."""
    cn = now_cn.astimezone(_CN_TZ) if (now_cn is not None and now_cn.tzinfo is not None) else (
        now_cn.replace(tzinfo=_CN_TZ) if now_cn is not None else datetime.now(_CN_TZ)
    )
    if str(trade_date)[:10] != cn.date().isoformat() or cn.weekday() >= 5:
        return 1.0
    hhmm = cn.hour * 60 + cn.minute
    if hhmm < 9 * 60 + 30 or hhmm >= 15 * 60:
        return 1.0
    if hhmm < 11 * 60 + 30:
        elapsed = max(1, hhmm - (9 * 60 + 30))
        return elapsed / 240.0
    if hhmm < 13 * 60:
        return 120.0 / 240.0
    elapsed = 120 + (hhmm - 13 * 60)
    return min(240, max(1, elapsed)) / 240.0


def compute_snapshot_vol_mult_map(
    db: DuckDBClient,
    trade_date: str,
    symbols: list[str],
    *,
    now_cn: datetime | None = None,
) -> dict[str, float]:
    """Compute real 5-day time-normalized volume ratio (`vol_mult`) purely from OLAP tables."""
    clean_syms = list(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
    if not clean_syms or not trade_date:
        return {}
    td_str = str(trade_date)[:10]
    session_frac = intraday_elapsed_trading_fraction(td_str, now_cn=now_cn)
    ph = ",".join(["?"] * len(clean_syms))
    out: dict[str, float] = {}

    prev_tds = [
        str(r["td"])[:10]
        for r in db.fetchall_dicts(
            """
            SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
            FROM screener_daily_snapshot
            WHERE trade_date < ?
            ORDER BY trade_date DESC
            LIMIT 5
            """,
            [td_str],
        )
    ]
    if prev_tds:
        cur_rows = db.fetchall_dicts(
            f"""
            SELECT UPPER(symbol) AS sym, vol, amount_yi
            FROM screener_daily_snapshot
            WHERE trade_date = ? AND UPPER(symbol) IN ({ph})
            """,
            [td_str, *clean_syms],
        )
        prev_ph = ",".join(["?"] * len(prev_tds))
        prev_rows = db.fetchall_dicts(
            f"""
            SELECT UPPER(symbol) AS sym, AVG(vol) AS avg_vol, AVG(amount_yi) AS avg_amt
            FROM screener_daily_snapshot
            WHERE CAST(trade_date AS VARCHAR) IN ({prev_ph}) AND UPPER(symbol) IN ({ph})
            GROUP BY UPPER(symbol)
            """,
            [*prev_tds, *clean_syms],
        )
        prev_map = {str(r["sym"]): r for r in prev_rows}
        for cr in cur_rows:
            sym = str(cr["sym"])
            pr = prev_map.get(sym)
            if not pr:
                continue
            cur_v = safe_float(cr.get("vol"), 0.0)
            avg_v = safe_float(pr.get("avg_vol"), 0.0) * session_frac
            if cur_v > 0 and avg_v > 0:
                out[sym] = round(safe_div(cur_v, avg_v, 0.0), 2)
                continue
            cur_a = safe_float(cr.get("amount_yi"), 0.0)
            avg_a = safe_float(pr.get("avg_amt"), 0.0) * session_frac
            if cur_a > 0 and avg_a > 0.005:
                out[sym] = round(safe_div(cur_a, avg_a, 0.0), 2)

    missing = [s for s in clean_syms if s not in out]
    if missing:
        m_ph = ",".join(["?"] * len(missing))
        dq_rows = db.fetchall_dicts(
            f"""
            SELECT UPPER(symbol) AS sym, vol_mult_5d
            FROM daily_quotes
            WHERE trade_date = ? AND UPPER(symbol) IN ({m_ph})
            """,
            [td_str, *missing],
        )
        for dr in dq_rows:
            vm = safe_float(dr.get("vol_mult_5d"), 0.0)
            if vm > 0:
                out[str(dr["sym"])] = round(vm, 2)
    return out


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
                    SELECT UPPER(symbol) AS sym, close AS live_price, pct_chg AS live_pct
                    FROM screener_daily_snapshot
                    WHERE trade_date = ? AND UPPER(symbol) IN ({ph})
                    """,
                    [str(snap_td), *sym_list],
                )
                vol_map = compute_snapshot_vol_mult_map(db, str(snap_td), sym_list)
                quote_map = {
                    str(r["sym"]): {
                        **r,
                        "live_vol": vol_map.get(str(r["sym"])),
                    }
                    for r in snap_rows
                }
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
                "over_limit_paused": is_enabled and (rid not in active_ids),
                "live_price": round(live_px, 2) if live_px > 0 else None,
                "live_pct": round(safe_float(r.get("live_pct"), 0.0), 2) if r.get("live_pct") is not None else None,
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
        elif rtype == "VOL_SPIKE":
            vol_m = safe_float(tick.get("vol_mult"), 0.0)
            if vol_m > 0 and thr > 0 and vol_m >= thr:
                hit = True
                msg = f"【盘中放量】{r['name']} 当前量比 {vol_m:.2f}倍 已达设定阈值 {thr:.1f}倍"

        if hit:
            alert_obj: dict[str, Any] = {
                "rule_id": str(r["rule_id"]),
                "symbol": sym,
                "name": str(r["name"]),
                "rule_type": rtype,
                "severity": severity,
                "live_price": px,
                "live_pct": pct,
                "message": msg,
            }
            if rtype == "VOL_SPIKE":
                alert_obj["live_vol"] = round(safe_float(tick.get("vol_mult"), 0.0), 2)
            alerts.append(alert_obj)
    return alerts
