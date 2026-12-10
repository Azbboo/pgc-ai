"""Real-Time US Market & Options WebSocket Gateway (`/ws/us/options`).

- Authenticates via `?token=` query parameter first, then HttpOnly cookie (`pgc_access_token`).
  If token is absent or invalid/expired, falls back cleanly to guest mode (public market frames only).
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

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.auth.security import ACCESS_COOKIE_NAME, verify_token_session
from app.config import Settings, get_settings
from app.connectors.us_market import get_massive_adapter
from app.domains.audit.presence import record_user_activity
from app.domains.us_options.baseline_fixtures import get_ny_session_dict
from app.infra.redis_client import (
    CONTROL_EVENTS_CHANNEL,
    US_ALERT_CHANNEL,
    US_ALL_CHANNELS,
    get_redis_runtime,
)
from app.storage.duckdb_client import get_db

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
    websocket: WebSocket,
    effective_uid: str,
    effective_sid: str,
    force_closed: asyncio.Event,
) -> None:
    """Forward US Redis Pub/Sub frames and handle `force_logout` control messages."""
    rt = get_redis_runtime(get_settings())
    channels = [*US_ALL_CHANNELS, CONTROL_EVENTS_CHANNEL]
    async for ch, event in rt.subscribe_multi(channels):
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

        target_uid = event.get("target_user_id")
        if ch == US_ALERT_CHANNEL:
            if not target_uid or not effective_uid or str(target_uid) != effective_uid:
                continue
        elif target_uid and str(target_uid) != effective_uid:
            continue
        frame: dict[str, Any] = {k: v for k, v in event.items() if k != "target_user_id"}
        frame["synthetic_ticks"] = False
        await websocket.send_json(frame)


@router.websocket("/ws/us/options")
async def us_options_ws(
    websocket: WebSocket,
    token: str | None = Query(default=None),
) -> None:
    await websocket.accept()
    db = get_db()
    settings = get_settings()
    rt = get_redis_runtime(settings)

    raw_token = token if (token is not None and token.strip()) else websocket.cookies.get(ACCESS_COOKIE_NAME)
    effective_uid = ""
    effective_sid = ""
    if raw_token:
        verified = verify_token_session(db, raw_token, settings, rt)
        if verified is not None:
            user, _ver, effective_sid = verified
            effective_uid = user.user_id
            record_user_activity(db, effective_uid, rt=rt, settings=settings)

    is_delayed, delay_minutes, source_mode = _resolve_delay_meta(settings)
    force_closed = asyncio.Event()
    pubsub_task = asyncio.create_task(
        _us_pubsub_forwarder(websocket, effective_uid, effective_sid, force_closed)
    )
    receive_task: asyncio.Task[str] | None = None
    close_task: asyncio.Task[bool] | None = None
    try:
        await asyncio.sleep(0)
        await websocket.send_json(
            {
                "type": "session_status",
                "synthetic_ticks": False,
                "is_delayed": is_delayed,
                "delay_minutes": delay_minutes,
                "source_mode": source_mode,
                "session": get_ny_session_dict(),
            }
        )
        while not force_closed.is_set():
            receive_task = asyncio.create_task(websocket.receive_text())
            close_task = asyncio.create_task(force_closed.wait())
            done, pending = await asyncio.wait(
                {receive_task, close_task},
                timeout=15.0,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
                try:
                    await t
                except BaseException:
                    pass

            if receive_task in done and (force_closed.is_set() or close_task in done):
                try:
                    receive_task.result()
                except BaseException:
                    pass
                return

            if force_closed.is_set() or close_task in done:
                return

            if receive_task in done:
                try:
                    raw_msg = receive_task.result()
                    msg = json.loads(raw_msg)
                    if isinstance(msg, dict) and msg.get("type") == "ping":
                        if effective_uid:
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
    except WebSocketDisconnect:
        return
    except Exception:
        return
    finally:
        for task in (receive_task, close_task, pubsub_task):
            if task is None:
                continue
            if not task.done():
                task.cancel()
            try:
                await task
            except BaseException:
                pass
