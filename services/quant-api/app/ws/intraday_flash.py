"""Real-Time Snapshot Quote, Anomaly Flash, Monitor Rule & AI Sentinel WebSocket (/ws/v1/intraday-flash).

Commercial Invariants:
- Authenticates via HttpOnly cookie (`pgc_access_token`) first, with optional `?token=` fallback.
- Subscribes to Redis Pub/Sub (`pgc:intraday:events`) so `quant-worker` broadcasts fan out across
  all stateless API replicas in real time.
- NEVER fabricates intraday price drift (zero sine-wave simulation) or triggers alerts from fake prices.
- Unauthenticated visitors receive public market flashes/snapshots only (zero demo-account leak).
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.auth.security import ACCESS_COOKIE_NAME, verify_token_session
from app.config import get_settings
from app.domains.audit.presence import record_user_activity
from app.domains.market.directory_service import normalize_symbol
from app.infra.redis_client import CONTROL_EVENTS_CHANNEL, INTRADAY_EVENTS_CHANNEL, get_redis_runtime
from app.services.agent_service import _quant_sentinel_fallback
from app.services.monitor_service import (
    compute_snapshot_vol_mult_map,
    evaluate_rules_for_ticks,
)
from app.storage.duckdb_client import get_db
from app.utils.math_safe import safe_float

router = APIRouter()


def _detect_ashare_session() -> dict[str, str]:
    now_cn = datetime.now(UTC).timestamp() + 8 * 3600
    dt = datetime.fromtimestamp(now_cn, tz=UTC)
    hhmm = dt.hour * 60 + dt.minute
    weekday = dt.weekday()
    if weekday >= 5:
        return {"session": "CLOSED", "label": "休市·收盘快照"}
    if 9 * 60 + 15 <= hhmm < 9 * 60 + 25:
        return {"session": "AUCTION", "label": "集合竞价·快照"}
    if 9 * 60 + 30 <= hhmm <= 11 * 60 + 30:
        return {"session": "MORNING", "label": "早盘·快照同步"}
    if 13 * 60 <= hhmm <= 15 * 60:
        return {"session": "AFTERNOON", "label": "午盘·快照同步"}
    return {"session": "POST_MARKET", "label": "盘后·收盘快照"}


def _collect_user_oltp_symbols(db: Any, user_id: str) -> list[str]:
    """Load user's CN_A watchlist, research pool & monitor rule symbols purely from OLTP."""
    if not user_id:
        return []
    seen: list[str] = []
    seen_set: set[str] = set()
    queries = (
        (
            "SELECT symbol FROM user_watchlists WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'",
            [user_id],
        ),
        ("SELECT symbol FROM user_research_pool WHERE user_id = ?", [user_id]),
        (
            "SELECT symbol FROM monitor_rules WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'",
            [user_id],
        ),
    )
    for sql, params in queries:
        for row in db.fetchall_dicts(sql, params):
            sym = normalize_symbol(str(row.get("symbol") or ""))
            if sym and sym not in seen_set:
                seen_set.add(sym)
                seen.append(sym)
    return seen


def _build_tick_items(quotes: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    ticks: list[dict[str, Any]] = []
    tick_map: dict[str, dict[str, Any]] = {}
    for q in quotes:
        px = safe_float(q.get("close"), 0.0)
        if px <= 0:
            continue
        sym = str(q["symbol"]).upper()
        real_close = round(px, 2)
        real_pct = round(safe_float(q.get("pct_chg"), 0.0), 2)
        tick_obj: dict[str, Any] = {
            "symbol": sym,
            "price": real_close,
            "pct_chg": real_pct,
            "vwap": real_close,
            "is_snapshot": True,
        }
        if q.get("vol_mult") is not None:
            tick_obj["vol_mult"] = round(safe_float(q.get("vol_mult"), 0.0), 2)
        ticks.append(tick_obj)
        tick_map[sym] = tick_obj
    return ticks, tick_map


def _load_real_snapshot_feed(
    db: Any,
    user_id: str,
    subscribed_symbols: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load real stored quotes & anomaly flashes without hybrid SQL or fabricating prices."""
    target_syms: list[str] = []
    target_set: set[str] = set()
    for s in subscribed_symbols or []:
        norm = normalize_symbol(s)
        if norm and norm not in target_set:
            target_set.add(norm)
            target_syms.append(norm)
    for s in _collect_user_oltp_symbols(db, user_id):
        if s not in target_set:
            target_set.add(s)
            target_syms.append(s)
    target_syms = target_syms[:80]

    snap_td = db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot")
    if snap_td is not None:
        snap_str = str(snap_td)
        if target_syms:
            ph = ",".join(["?"] * len(target_syms))
            quotes = db.fetchall_dicts(
                f"""
                SELECT symbol, name, close, prev_close, pct_chg
                FROM screener_daily_snapshot
                WHERE trade_date = ? AND UPPER(symbol) IN ({ph})
                LIMIT 80
                """,
                [snap_str, *target_syms],
            )
        else:
            quotes = db.fetchall_dicts(
                """
                SELECT symbol, name, close, prev_close, pct_chg
                FROM screener_daily_snapshot
                WHERE trade_date = ?
                ORDER BY amount_yi DESC
                LIMIT 20
                """,
                [snap_str],
            )
        vol_map = compute_snapshot_vol_mult_map(
            db, snap_str, [str(q["symbol"]) for q in quotes if q.get("symbol")]
        )
        for q in quotes:
            vm = vol_map.get(str(q.get("symbol") or "").upper())
            if vm is not None:
                q["vol_mult"] = vm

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
        return quotes, flashes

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
        "SELECT symbol, name, close, prev_close, pct_chg, vol_mult_5d AS vol_mult FROM daily_quotes WHERE trade_date = ? LIMIT 40",
        [latest_td],
    )
    return quotes, flashes


async def _pubsub_forwarder(
    websocket: WebSocket,
    effective_uid: str,
    effective_sid: str,
    force_closed: asyncio.Event,
    snapshot_dirty: asyncio.Event,
) -> None:
    """Forward intraday Pub/Sub events and immediate `force_logout` control frames."""
    rt = get_redis_runtime(get_settings())
    async for ch, event in rt.subscribe_multi([INTRADAY_EVENTS_CHANNEL, CONTROL_EVENTS_CHANNEL]):
        if ch == CONTROL_EVENTS_CHANNEL:
            if not effective_uid:
                continue
            if event.get("type") == "force_logout" and str(event.get("user_id") or "") == effective_uid:
                target_sid = event.get("session_id")
                if not target_sid or str(target_sid) == effective_sid:
                    try:
                        await websocket.send_json(
                            {
                                "type": "force_logout",
                                "reason": str(event.get("reason") or "会话已被强制下线"),
                            }
                        )
                        await websocket.close(code=4001)
                    except Exception:
                        pass
                    force_closed.set()
                    return
            continue
        if event.get("type") == "snapshot_updated":
            snapshot_dirty.set()
            continue
        target_uid = event.get("target_user_id")
        if target_uid and str(target_uid) != effective_uid:
            continue
        payload = {k: v for k, v in event.items() if k != "target_user_id"}
        await websocket.send_json(payload)


@router.websocket("/ws/v1/intraday-flash")
async def intraday_flash_ws(
    websocket: WebSocket,
    token: str | None = Query(default=None),
    replay: bool = Query(default=False),
) -> None:
    await websocket.accept()
    db = get_db()
    settings = get_settings()
    rt = get_redis_runtime(settings)
    raw_token = websocket.cookies.get(ACCESS_COOKIE_NAME) or token
    effective_uid = ""
    effective_sid = ""
    if raw_token:
        verified = verify_token_session(db, raw_token, settings, rt)
        if verified is None:
            try:
                await websocket.send_json(
                    {"type": "force_logout", "reason": "登录状态已失效，请重新登录"}
                )
                await websocket.close(code=4001)
            except Exception:
                pass
            return
        user, _ver, effective_sid = verified
        effective_uid = user.user_id
        record_user_activity(db, effective_uid, rt=rt, settings=settings)

    session_info = _detect_ashare_session()
    await websocket.send_json(
        {
            "type": "session_status",
            **session_info,
            "mode": "replay" if replay else "snapshot",
            "synthetic_ticks": False,
        }
    )

    subscribed_symbols: list[str] = []
    quotes, flashes = _load_real_snapshot_feed(db, effective_uid, subscribed_symbols)
    force_closed = asyncio.Event()
    snapshot_dirty = asyncio.Event()
    pubsub_task = asyncio.create_task(
        _pubsub_forwarder(websocket, effective_uid, effective_sid, force_closed, snapshot_dirty)
    )
    step = 0
    rules_evaluated_once = False
    try:
        while not force_closed.is_set():
            receive_task = asyncio.create_task(websocket.receive_text())
            close_task = asyncio.create_task(force_closed.wait())
            snap_task = asyncio.create_task(snapshot_dirty.wait())
            done, pending = await asyncio.wait(
                {receive_task, close_task, snap_task},
                timeout=4.0,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
                try:
                    await t
                except BaseException:
                    pass

            for t in done:
                if not t.cancelled():
                    _ = t.exception()

            if force_closed.is_set() or close_task in done:
                return

            force_push_ticks = False
            if snap_task in done and snapshot_dirty.is_set():
                snapshot_dirty.clear()
                quotes, flashes = _load_real_snapshot_feed(db, effective_uid, subscribed_symbols)
                force_push_ticks = True

            if receive_task in done:
                try:
                    raw_msg = receive_task.result()
                    msg = json.loads(raw_msg)
                    if msg.get("type") == "ping":
                        if effective_uid:
                            record_user_activity(db, effective_uid, rt=rt, settings=settings)
                        await websocket.send_json({"type": "pong", "ts": datetime.now(UTC).isoformat()})
                        continue
                    if msg.get("type") == "subscribe":
                        raw_syms = msg.get("symbols") or []
                        if isinstance(raw_syms, list):
                            subscribed_symbols = [
                                s for s in (normalize_symbol(str(x)) for x in raw_syms) if s
                            ][:20]
                            quotes, flashes = _load_real_snapshot_feed(db, effective_uid, subscribed_symbols)
                            force_push_ticks = True
                    elif msg.get("type") in ("set_replay", "set_simulate"):
                        replay = bool(msg.get("replay", False))
                        await websocket.send_json(
                            {
                                "type": "session_status",
                                **_detect_ashare_session(),
                                "mode": "replay" if replay else "snapshot",
                                "synthetic_ticks": False,
                            }
                        )
                        continue
                except json.JSONDecodeError:
                    pass

            ticks, tick_map = _build_tick_items(quotes)

            if ticks and (step == 0 or force_push_ticks):
                await websocket.send_json(
                    {
                        "type": "vwap_tick",
                        "seq": step,
                        "timestamp": datetime.now(UTC).isoformat(),
                        "ticks": ticks,
                    }
                )
            elif step % 5 == 0:
                await websocket.send_json({"type": "heartbeat", **_detect_ashare_session()})

            if flashes and step % 3 == 0 and (step // 3) < len(flashes):
                ev = flashes[step // 3]
                ev_payload = {
                    "event_id": f"{ev['event_id']}-snap-{step}",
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

            if effective_uid and tick_map and not rules_evaluated_once:
                rules_evaluated_once = True
                rule_alerts = evaluate_rules_for_ticks(db, effective_uid, tick_map)
                for ra in rule_alerts[:2]:
                    await websocket.send_json({"type": "rule_triggered", **ra})

            step += 1
    except WebSocketDisconnect:
        return
    except Exception:
        return
    finally:
        pubsub_task.cancel()
        try:
            await pubsub_task
        except BaseException:
            pass
