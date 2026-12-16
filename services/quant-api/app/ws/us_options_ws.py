"""Real-Time US Market & Options WebSocket Gateway (`/ws/us/options`).

- Authenticates with the HttpOnly access cookie only.
  Anonymous access to public frames is only available if explicitly enabled.
- Subscribes to `pgc:us:ticks`, `pgc:us:flow`, `pgc:us:alerts` (+ `pgc:control:events` for force_logout).
- User-scoped `rule_triggered` alerts are delivered ONLY to the matching authenticated user,
  with `target_user_id` stripped before transmission.
- NEVER fabricates synthetic price ticks (`synthetic_ticks: False` on every frame).
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.auth.security import ACCESS_COOKIE_NAME, verify_token_session
from app.config import Settings, get_settings
from app.connectors.us_market import get_massive_adapter
from app.domains.admin.settings_store import guest_workspace_enabled
from app.domains.audit.presence import record_user_activity
from app.domains.us_options.trading_clock import get_ny_session_dict
from app.infra.channel_stream import Messages
from app.infra.redis_client import (
    CONTROL_EVENTS_CHANNEL,
    US_ALERT_CHANNEL,
    US_ALL_CHANNELS,
    get_redis_runtime,
)
from app.storage.duckdb_client import get_db
from app.ws.market_connection import MarketConnection, accept_market_socket, market_connection

router = APIRouter()


def _resolve_delay_meta(settings: Settings) -> tuple[bool, int, str]:
    if not settings.has_massive_api_key():
        return True, 15, "starter_delayed"
    try:
        summary = get_massive_adapter(settings).status_summary()
        delayed = bool(summary.get("is_delayed", True))
        delay_mins = int(summary.get("delay_minutes", 15 if delayed else 0))
        mode = str(
            summary.get("effective_source_mode")
            or summary.get("source_mode")
            or ("starter_delayed" if delayed else "advanced_live")
        )
        return delayed, delay_mins, mode
    except Exception:
        return True, 15, "starter_delayed"


async def _us_pubsub_forwarder(
    messages: Messages,
    stream: MarketConnection,
    effective_uid: str,
    effective_sid: str,
) -> None:
    """Forward US Redis Pub/Sub frames and handle `force_logout` control messages."""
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

        target_uid = event.get("target_user_id")
        if ch == US_ALERT_CHANNEL or event.get("type") == "rule_triggered":
            if not target_uid or not effective_uid or str(target_uid) != effective_uid:
                continue
        elif target_uid and str(target_uid) != effective_uid:
            continue
        if target_uid:
            await stream.recheck()
        frame: dict[str, Any] = {k: v for k, v in event.items() if k != "target_user_id"}
        frame["synthetic_ticks"] = False
        await websocket.send_json(frame)


@router.websocket("/ws/us/options")
async def us_options_ws(
    websocket: WebSocket,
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
            await websocket.send_json({"type": "force_logout", "reason": "登录状态已失效，请重新登录"})
            await websocket.close(code=4001)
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

    is_delayed, delay_minutes, source_mode = _resolve_delay_meta(settings)
    channels = [*US_ALL_CHANNELS, CONTROL_EVENTS_CHANNEL]
    greeting = {
        "type": "session_status", "synthetic_ticks": False,
        "is_delayed": is_delayed, "delay_minutes": delay_minutes, "source_mode": source_mode,
        "session": get_ny_session_dict(),
    }
    try:
        async with market_connection(
            websocket, rt, channels, effective_uid, effective_sid, greeting, _us_pubsub_forwarder,
            db=db, settings=settings, token=raw_token,
        ) as stream:
            while not stream.closed.is_set():
                if not effective_uid and not guest_workspace_enabled(db):
                    await websocket.close(code=4001, reason="请登录后查看行情")
                    return
                raw_msg = await stream.read(15.0)
                if stream.closed.is_set():
                    return
                if raw_msg is not None:
                    try:
                        msg = json.loads(raw_msg)
                        if isinstance(msg, dict) and msg.get("type") == "ping":
                            if effective_uid:
                                await stream.recheck()
                                record_user_activity(db, effective_uid, rt=rt, settings=settings)
                            await websocket.send_json(
                                {
                                    "type": "pong",
                                    "synthetic_ticks": False,
                                    "is_delayed": is_delayed,
                                    "delay_minutes": delay_minutes,
                                    "ts": datetime.now(UTC).isoformat(),
                                    "session": get_ny_session_dict(),
                                }
                            )
                    except json.JSONDecodeError:
                        continue
                    continue

                await websocket.send_json(
                    {
                        "type": "heartbeat",
                        "synthetic_ticks": False,
                        "is_delayed": is_delayed,
                        "delay_minutes": delay_minutes,
                        "session": get_ny_session_dict(),
                    }
                )
    except (WebSocketDisconnect, asyncio.CancelledError):
        return
    except Exception:
        try:
            await websocket.close(code=1013, reason="行情连接暂时中断，请稍后重试")
        except Exception:
            pass
