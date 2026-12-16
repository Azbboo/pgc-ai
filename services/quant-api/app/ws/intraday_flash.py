"""Real-Time Snapshot Quote, Anomaly Flash, Monitor Rule & AI Sentinel WebSocket (/ws/v1/intraday-flash).

Commercial Invariants:
- Authenticates with the HttpOnly access cookie only.
- Subscribes to Redis Pub/Sub (`pgc:intraday:events`) so `quant-worker` broadcasts fan out across
  all stateless API replicas in real time.
- NEVER fabricates intraday price drift (zero sine-wave simulation) or triggers alerts from fake prices.
- Guests can receive public snapshots only if explicitly allowed by the workspace.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from functools import partial
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.auth.security import ACCESS_COOKIE_NAME, verify_token_session
from app.config import get_settings
from app.domains.admin.settings_store import guest_workspace_enabled
from app.domains.audit.presence import record_user_activity
from app.domains.market import completed, sessions
from app.domains.market.directory_service import normalize_symbol
from app.domains.market.marks import display_marks
from app.domains.market.pulse_fields import observed
from app.infra.channel_stream import Messages
from app.infra.redis_client import CONTROL_EVENTS_CHANNEL, INTRADAY_EVENTS_CHANNEL, get_redis_runtime
from app.services.agent_service import _quant_sentinel_fallback
from app.storage.duckdb_client import get_db
from app.utils.math_safe import safe_float
from app.ws.market_connection import MarketConnection, accept_market_socket, market_connection

router = APIRouter()


def _detect_ashare_session() -> dict[str, str]:
    at = sessions.now_cn()
    minute = at.hour * 60 + at.minute
    if at.year not in sessions.CONFIRMED:
        return {"session": "CLOSED", "label": "日历待核 · 历史快照"}
    if not sessions.session_day(at.date()):
        return {"session": "CLOSED", "label": "休市 · 收盘快照"}
    if minute < 555:
        return {"session": "PRE_MARKET", "label": "盘前 · 收盘快照"}
    if minute < 570:
        return {"session": "AUCTION", "label": "集合竞价 · 等待开盘" if minute < 565 else "等待开盘"}
    if minute < 690:
        return {"session": "MORNING", "label": "早盘 · 行情快照"}
    if minute < 780:
        return {"session": "BREAK", "label": "午休 · 行情快照"}
    if minute < 900:
        label = "午盘" if minute < 870 else "尾盘" if minute < 897 else "收盘竞价"
        return {"session": "AFTERNOON", "label": f"{label} · 行情快照"}
    if minute < 905:
        return {"session": "POST_MARKET", "label": "盘后 · 等待收盘核对"}
    return {"session": "POST_MARKET", "label": "盘后 · 收盘快照"}


def _collect_user_oltp_symbols(db: Any, user_id: str) -> list[str]:
    """Load user's CN_A watchlist, research pool & monitor rule symbols purely from OLTP."""
    if not user_id or user_id == "user-demo-trader":
        return []
    seen: list[str] = []
    seen_set: set[str] = set()
    queries = (
        (
            "SELECT symbol FROM user_watchlists WHERE user_id = ? AND COALESCE(market, 'CN_A') = 'CN_A'",
            [user_id],
        ),
        ("""SELECT symbol FROM user_research_pool p WHERE user_id = ? AND NOT EXISTS (
            SELECT 1 FROM user_battle_plan_meta m WHERE m.user_id=p.user_id AND m.symbol=p.symbol
              AND m.plan_status IN ('AI_PENDING','AI_ARCHIVED'))""", [user_id]),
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


def _build_tick_items(quotes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ticks: list[dict[str, Any]] = []
    for q in quotes:
        px = observed(q.get("price"), positive=True)
        if not px or not q.get("quote_day"):
            continue
        tick_obj = {
            "symbol": q["symbol"],
            "price": px,
            "pct_chg": q.get("chg"),
            "vwap": None,
            "is_snapshot": True,
            "trade_date": q["quote_day"],
            "synced_at": q.get("synced_at"),
            "vol_mult": q.get("volMult"),
        }
        ticks.append(tick_obj)
    return ticks


def _load_real_snapshot_feed(
    db: Any,
    user_id: str,
    subscribed_symbols: list[str] | None = None,
    *,
    replay: bool = False,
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

    snap_td = completed.latest(db) if replay or not target_syms else None
    if not target_syms and snap_td:
        target_syms = [
            s["symbol"]
            for s in db.fetchall_dicts(
                """SELECT symbol FROM screener_daily_snapshot WHERE trade_date=? AND close>0
               ORDER BY amount_yi DESC LIMIT 20""",
                [snap_td],
            )
        ]
    marks = display_marks(db, target_syms)
    quotes = [{"symbol": sym, **row} for sym, row in marks.items()]
    if not replay:
        return quotes, []
    if snap_td is not None:
        snap_str = str(snap_td)
        lp_flashes = db.fetchall_dicts(
            """
            SELECT lp.symbol, lp.name, lp.first_time, lp.limit_times, lp.fd_amount_yi, lp.is_break, lp.pct_chg,
                   COALESCE(d.industry, '行业待核') AS industry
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
                "event_id": f"lp-{snap_str}-{r['symbol']}",
                "event_time": str(r.get("first_time") or "—")[:5],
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
                "detail_note": f"{snap_str} · 所属「{r['industry']}」，涨停与炸板快照回放。",
            }
            for r in lp_flashes
        ]
        return quotes, flashes

    return quotes, []


async def _pubsub_forwarder(
    messages: Messages,
    stream: MarketConnection,
    effective_uid: str,
    effective_sid: str,
    snapshot_dirty: asyncio.Event,
) -> None:
    """Forward intraday Pub/Sub events and immediate `force_logout` control frames."""
    websocket = stream.socket
    async for ch, event in messages:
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
                    stream.closed.set()
                    return
            continue
        if event.get("type") == "snapshot_updated":
            snapshot_dirty.set()
            continue
        target_uid = event.get("target_user_id")
        if event.get("type") == "rule_triggered" and not target_uid:
            continue
        if target_uid and str(target_uid) != effective_uid:
            continue
        if target_uid:
            await stream.recheck()
        payload = {k: v for k, v in event.items() if k != "target_user_id"}
        await websocket.send_json(payload)


@router.websocket("/ws/v1/intraday-flash")
async def intraday_flash_ws(
    websocket: WebSocket,
    replay: bool = Query(default=False),
) -> None:
    settings = get_settings()
    if not await accept_market_socket(websocket, settings):
        return
    db = get_db()
    rt = get_redis_runtime(settings)
    raw_token = websocket.cookies.get(ACCESS_COOKIE_NAME)
    effective_uid = ""
    effective_sid = ""
    if raw_token:
        verified = verify_token_session(db, raw_token, settings, rt)
        if verified is None:
            try:
                await websocket.send_json({"type": "force_logout", "reason": "登录状态已失效，请重新登录"})
                await websocket.close(code=4001)
            except Exception:
                pass
            return
        user, _ver, effective_sid = verified
        if user.must_change_password:
            await websocket.close(code=1008)
            return
        effective_uid = user.user_id
        record_user_activity(db, effective_uid, rt=rt, settings=settings)

    if not effective_uid and not guest_workspace_enabled(db):
        await websocket.close(code=4001, reason="请登录后查看行情")
        return

    channels = [INTRADAY_EVENTS_CHANNEL, CONTROL_EVENTS_CHANNEL]
    snapshot_dirty = asyncio.Event()
    session = _detect_ashare_session()
    greeting = {
        "type": "session_status", **session,
        "mode": "replay" if replay else "snapshot", "synthetic_ticks": False,
    }
    forward = partial(_pubsub_forwarder, snapshot_dirty=snapshot_dirty)
    try:
        async with market_connection(
            websocket, rt, channels, effective_uid, effective_sid, greeting, forward,
            db=db, settings=settings, token=raw_token,
        ) as stream:
            subscribed_symbols: list[str] = []
            quotes, flashes = await asyncio.to_thread(
                _load_real_snapshot_feed, db, effective_uid, subscribed_symbols, replay=replay
            )
            step = 0
            while not stream.closed.is_set():
                if not effective_uid and not guest_workspace_enabled(db):
                    await websocket.close(code=4001, reason="请登录后查看行情")
                    return
                raw_msg = await stream.read(4.0, snapshot_dirty)
                if stream.closed.is_set():
                    return
                # A steady flow of ticks or pings must not postpone a phase transition.
                current = _detect_ashare_session()
                changed = current != session
                if changed:
                    session = current
                    await websocket.send_json({"type": "heartbeat", **session})
                force_push_ticks = False
                if snapshot_dirty.is_set():
                    snapshot_dirty.clear()
                    quotes, flashes = await asyncio.to_thread(
                        _load_real_snapshot_feed, db, effective_uid, subscribed_symbols, replay=replay
                    )
                    force_push_ticks = True

                if raw_msg is not None:
                    try:
                        msg = json.loads(raw_msg)
                        if not isinstance(msg, dict):
                            continue
                        if msg.get("type") == "ping":
                            if effective_uid:
                                await stream.recheck()
                                record_user_activity(db, effective_uid, rt=rt, settings=settings)
                            await websocket.send_json({"type": "pong", "ts": datetime.now(UTC).isoformat()})
                            continue
                        if msg.get("type") == "subscribe":
                            raw_syms = msg.get("symbols") or []
                            if isinstance(raw_syms, list):
                                subscribed_symbols = [
                                    s for s in (normalize_symbol(str(x)) for x in raw_syms) if s
                                ][:20]
                                quotes, flashes = await asyncio.to_thread(
                                    _load_real_snapshot_feed, db, effective_uid, subscribed_symbols, replay=replay
                                )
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

                if stream.closed.is_set():
                    return
                ticks = _build_tick_items(quotes)

                if ticks and (step == 0 or force_push_ticks):
                    # These ticks can include symbols from the user's private watchlist.
                    await stream.recheck()
                    await websocket.send_json(
                        {
                            "type": "vwap_tick",
                            "seq": step,
                            "timestamp": datetime.now(UTC).isoformat(),
                            "ticks": ticks,
                        }
                    )
                elif not changed and step % 5 == 0:
                    await websocket.send_json({"type": "heartbeat", **session})

                if replay and flashes and step % 3 == 0 and (step // 3) < len(flashes):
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

                # A subscription is only a read. The worker evaluates fresh, verified
                # snapshots once and publishes the targeted alerts through Pub/Sub.
                step += 1
    except (WebSocketDisconnect, asyncio.CancelledError):
        return
    except Exception:
        try:
            await websocket.close(code=1013, reason="行情连接暂时中断，请稍后重试")
        except Exception:
            pass
