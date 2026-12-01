"""Real-Time Intraday Flash, Real-Price Tick, Monitor Rule Trigger & AI Sentinel WebSocket (/ws/v1/intraday-flash)."""

from __future__ import annotations

import asyncio
import json
import math
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.auth.security import decode_access_token
from app.services.agent_service import _quant_sentinel_fallback
from app.services.monitor_service import evaluate_rules_for_ticks
from app.storage.duckdb_client import get_db
from app.utils.math_safe import safe_float, safe_pct_change

router = APIRouter()


def _detect_ashare_session() -> dict[str, str]:
    now_cn = datetime.now(UTC).timestamp() + 8 * 3600
    dt = datetime.fromtimestamp(now_cn, tz=UTC)
    hhmm = dt.hour * 60 + dt.minute
    weekday = dt.weekday()
    if weekday >= 5:
        return {"session": "CLOSED", "label": "休市·收盘数据"}
    if 9 * 60 + 15 <= hhmm < 9 * 60 + 25:
        return {"session": "AUCTION", "label": "集合竞价"}
    if 9 * 60 + 30 <= hhmm <= 11 * 60 + 30:
        return {"session": "MORNING", "label": "早盘交易"}
    if 13 * 60 <= hhmm <= 15 * 60:
        return {"session": "AFTERNOON", "label": "午盘交易"}
    return {"session": "POST_MARKET", "label": "盘后·收盘数据"}


@router.websocket("/ws/v1/intraday-flash")
async def intraday_flash_ws(
    websocket: WebSocket,
    token: str | None = Query(default=None),
    simulate: bool = Query(default=True),
) -> None:
    await websocket.accept()
    db = get_db()
    user = decode_access_token(token) if token else None
    effective_uid = user.user_id if user else "user-demo-trader"

    session_info = _detect_ashare_session()
    await websocket.send_json({"type": "session_status", **session_info, "simulate": simulate})

    # Anchor WebSocket base prices to REAL `screener_daily_snapshot` (never stale fake seed prices!)
    snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if snap_td is not None:
        snap_str = str(snap_td)
        quotes = db.fetchall_dicts(
            """
            SELECT s.symbol, s.name, s.close, s.prev_close, s.pct_chg
            FROM screener_daily_snapshot s
            WHERE s.trade_date = ?
              AND (
                UPPER(s.symbol) IN (SELECT UPPER(symbol) FROM user_watchlists WHERE user_id = ?)
                OR UPPER(s.symbol) IN (SELECT UPPER(symbol) FROM user_research_pool WHERE user_id = ?)
                OR UPPER(s.symbol) IN (SELECT UPPER(symbol) FROM monitor_rules WHERE user_id = ?)
              )
            LIMIT 60
            """,
            [snap_str, effective_uid, effective_uid, effective_uid],
        )
        # Build real intraday flash events from today's real limit_pool_history
        lp_flashes = db.fetchall_dicts(
            """
            SELECT lp.symbol, lp.name, lp.first_time, lp.limit_times, lp.fd_amount_yi, lp.is_break, lp.pct_chg,
                   COALESCE(d.industry, '热门主线') AS industry
            FROM limit_pool_history lp
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(lp.symbol)
            WHERE lp.trade_date = ? AND lp.limit_type = 'u' AND UPPER(lp.name) NOT LIKE '%ST%'
            ORDER BY lp.is_break ASC, lp.limit_times DESC, lp.fd_amount_yi DESC
            LIMIT 16
            """,
            [snap_str],
        )
        flashes = [
            {
                "event_id": f"lp-{r['symbol']}",
                "event_time": str(r.get("first_time") or "10:00")[:5],
                "theme_id": str(r["industry"]),
                "sector_name": str(r["industry"]),
                "anomaly_kind": "BLEED" if r.get("is_break") else "IGNITE",
                "sector_gain_pct": round(safe_float(r.get("pct_chg"), 0.0), 2),
                "zt_count": int(r.get("limit_times") or 1),
                "igniter_symbol": str(r["symbol"]),
                "headline": (
                    f"{r['name']} 盘中炸板分歧（现涨 {safe_float(r['pct_chg']):+.2f}%），注意板块承接"
                    if r.get("is_break")
                    else f"{r['name']} {str(r.get('first_time') or '')[:5]} 封死 {int(r.get('limit_times') or 1)} 板（封单 {safe_float(r.get('fd_amount_yi')):.2f} 亿）"
                ),
                "detail_note": f"所属「{r['industry']}」，实盘涨停/炸板异动追踪。",
            }
            for r in lp_flashes
        ]
    else:
        latest_td = str(db.fetch_scalar("SELECT MAX(trade_date) FROM market_pulse_daily") or "2026-11-27")
        flashes = db.fetchall_dicts(
            """
            SELECT event_id, event_time, theme_id, sector_name, anomaly_kind,
                   sector_gain_pct, zt_count, igniter_symbol, headline, detail_note
            FROM sector_anomalies
            WHERE trade_date = ?
            ORDER BY event_time ASC
            """,
            [latest_td],
        )
        quotes = db.fetchall_dicts(
            "SELECT symbol, name, close, prev_close, pct_chg FROM daily_quotes WHERE trade_date = ?",
            [latest_td],
        )

    step = 0
    is_live_hours = session_info["session"] in ("AUCTION", "MORNING", "AFTERNOON")
    try:
        while True:
            try:
                raw_msg = await asyncio.wait_for(websocket.receive_text(), timeout=4.0)
                msg = json.loads(raw_msg)
                if msg.get("type") == "ping":
                    await websocket.send_json({"type": "pong", "ts": datetime.now(UTC).isoformat()})
                    continue
                if msg.get("type") == "set_simulate":
                    simulate = bool(msg.get("simulate", True))
                    await websocket.send_json({"type": "session_status", **_detect_ashare_session(), "simulate": simulate})
                    continue
            except TimeoutError:
                pass
            except json.JSONDecodeError:
                pass

            if not simulate:
                await websocket.send_json({"type": "heartbeat", **_detect_ashare_session()})
                continue

            # During closed hours keep price strictly anchored to real close (tiny 0.0% drift so real price never distorts)
            wave = math.sin(step * 0.65) * (0.004 if is_live_hours else 0.0)
            ticks: list[dict[str, Any]] = []
            tick_map: dict[str, dict[str, Any]] = {}
            for q in quotes:
                sym = str(q["symbol"]).upper()
                base_c = safe_float(q["close"], 10.0)
                prev_c = safe_float(q["prev_close"], base_c)
                is_20cm = sym.startswith(("300", "301", "688", "689"))
                limit_ratio = 0.20 if is_20cm else 0.10
                limit_up_px = math.floor(prev_c * (1.0 + limit_ratio) * 100.0) / 100.0
                limit_down_px = math.ceil(prev_c * (1.0 - limit_ratio) * 100.0) / 100.0
                raw_px = round(max(0.01, base_c * (1.0 + wave)), 2)
                px = min(limit_up_px, max(limit_down_px, raw_px)) if wave != 0 else round(base_c, 2)
                tick_obj = {
                    "symbol": sym,
                    "price": px,
                    "pct_chg": safe_pct_change(px, prev_c, safe_float(q.get("pct_chg"), 0.0)),
                    "vwap": round(max(0.01, (px + base_c) / 2.0), 2),
                }
                ticks.append(tick_obj)
                tick_map[sym] = tick_obj

            if ticks:
                await websocket.send_json(
                    {
                        "type": "vwap_tick",
                        "seq": step,
                        "timestamp": datetime.now(UTC).isoformat(),
                        "ticks": ticks,
                    }
                )

            if flashes and step % 3 == 0:
                ev = flashes[(step // 3) % len(flashes)]
                ev_payload = {
                    "event_id": f"{ev['event_id']}-rt-{step}",
                    "event_time": str(ev["event_time"]),
                    "theme_id": str(ev["theme_id"]),
                    "sector_name": str(ev["sector_name"]),
                    "anomaly_kind": str(ev["anomaly_kind"]),
                    "sector_gain_pct": round(safe_float(ev["sector_gain_pct"]), 2),
                    "zt_count": int(ev.get("zt_count") or 0),
                    "igniter_symbol": ev.get("igniter_symbol"),
                    "headline": str(ev["headline"]),
                    "detail_note": str(ev.get("detail_note") or ""),
                }
                await websocket.send_json({"type": "anomaly_flash", "event": ev_payload})

                if step % 6 == 0:
                    brief = _quant_sentinel_fallback(db, ev.get("igniter_symbol"), str(ev["headline"]))
                    await websocket.send_json(
                        {
                            "type": "sentinel_push",
                            "id": f"sent-{step}",
                            "symbol": ev.get("igniter_symbol") or "",
                            "title": f"{ev['sector_name']} · 盯盘哨兵研判",
                            "content": brief,
                            "ts": str(ev["event_time"]),
                        }
                    )

            if step % 4 == 1 and tick_map:
                rule_alerts = evaluate_rules_for_ticks(db, effective_uid, tick_map)
                for ra in rule_alerts[:2]:
                    await websocket.send_json({"type": "rule_triggered", **ra})

            step += 1
    except WebSocketDisconnect:
        return
    except Exception:
        return
