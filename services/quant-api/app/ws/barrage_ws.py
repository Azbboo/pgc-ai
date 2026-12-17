"""Cookie-authenticated lobby with a dedicated public event allowlist."""

import asyncio
import json
from typing import Any
from uuid import uuid4

from anyio import CancelScope
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocketState

from app.auth.security import ACCESS_COOKIE_NAME, verify_token_session
from app.config import get_settings
from app.domains.admin.settings_store import (
    barrage_enabled,
    barrage_strategy_signals_enabled,
    guest_workspace_enabled,
)
from app.domains.barrage.presence import LEASE_SECONDS, online_count
from app.domains.barrage.schemas import BarrageMessageItem
from app.infra.channel_stream import Messages
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import BARRAGE_EVENTS_CHANNEL, CONTROL_EVENTS_CHANNEL
from app.storage.duckdb_client import get_db
from app.ws.market_connection import MarketConnection, accept_market_socket, market_connection

router = APIRouter()
_CHANNELS = ("ALL", "CN_A", "US")


async def _logout(socket: WebSocket) -> None:
    await socket.send_json({"type": "force_logout", "reason": "登录状态已失效，请重新登录"})
    await socket.close(code=4001)


def _revoked(event: dict[str, Any], uid: str, sid: str) -> bool:
    if not uid:
        return False
    kind = event.get("type")
    target, session = event.get("user_id"), event.get("session_id")
    if kind == "session_revoked":
        return bool(sid) and session == sid and (not target or target == uid)
    if kind == "user_revoked":
        return target == uid
    return kind == "force_logout" and target == uid and (not session or session == sid)


class Subscription:
    channel = "ALL"

    def frame(self, event: dict[str, Any], uid: str) -> dict[str, Any] | None:
        kind = event.get("type")
        if kind == "barrage_config":
            flags = {
                key: event[key]
                for key in ("enabled", "strategy_signals_enabled")
                if isinstance(event.get(key), bool)
            }
            return {"type": kind, **flags} if flags else None
        channel = event.get("channel")
        if channel not in _CHANNELS or (self.channel != "ALL" and channel not in ("ALL", self.channel)):
            return None
        if kind == "barrage_new" and isinstance(event.get("item"), dict):
            # Local subscribers share one event object. Never mutate it or forward its private envelope.
            try:
                item = BarrageMessageItem.model_validate(
                    {
                        **event["item"],
                        "is_self": event["item"].get("stance") != "SIGNAL"
                        and bool(uid)
                        and event.get("_sender_uid") == uid,
                    }
                )
            except ValidationError:
                return None
            if item.channel == channel:
                return {"type": kind, "channel": channel, "item": item.model_dump()}
        mid = event.get("message_id")
        if isinstance(mid, str):
            if kind == "barrage_delete":
                return {"type": kind, "channel": channel, "message_id": mid}
            if kind == "barrage_react" and isinstance(event.get("like_count"), int):
                return {
                    "type": kind,
                    "channel": channel,
                    "message_id": mid,
                    "like_count": event["like_count"],
                }
        return None

    async def forward(
        self,
        messages: Messages,
        stream: MarketConnection,
        uid: str,
        sid: str,
    ) -> None:
        async for topic, event in messages:
            if topic == CONTROL_EVENTS_CHANNEL:
                if _revoked(event, uid, sid):
                    await _logout(stream.socket)
                    stream.closed.set()
                    return
            elif topic == BARRAGE_EVENTS_CHANNEL and (frame := self.frame(event, uid)):
                target = event.get("target_user_id")
                if target and target != uid:
                    continue
                if target or frame["type"] == "barrage_new":
                    await stream.recheck()
                await stream.socket.send_json(frame)


@router.websocket("/ws/v1/barrage")
async def barrage_ws(websocket: WebSocket) -> None:
    settings = get_settings()
    if not await accept_market_socket(websocket, settings):
        return
    if "token" in websocket.query_params:
        await websocket.close(code=4001)
        return
    db = get_db()
    rt = get_redis_runtime(settings)
    token = websocket.cookies.get(ACCESS_COOKIE_NAME)
    uid = sid = ""
    if token is not None:
        verified = await run_in_threadpool(verify_token_session, db, token, settings, rt)
        if not verified:
            await _logout(websocket)
            return
        if verified[0].must_change_password:
            await websocket.close(code=1008)
            return
        uid, sid = verified[0].user_id, verified[2]
    elif not await run_in_threadpool(guest_workspace_enabled, db):
        await websocket.close(code=4001, reason="请登录后查看弹幕")
        return

    connection = uuid4().hex
    subscription = Subscription()
    try:
        greeting = {
            "type": "barrage_ready",
            "enabled": await run_in_threadpool(barrage_enabled, db),
            "strategy_signals_enabled": await run_in_threadpool(barrage_strategy_signals_enabled, db),
            "online_count": await run_in_threadpool(online_count, rt, connection),
        }
        async with market_connection(
            websocket,
            rt,
            [BARRAGE_EVENTS_CHANNEL, CONTROL_EVENTS_CHANNEL],
            uid,
            sid,
            greeting,
            subscription.forward,
            db=db,
            settings=settings,
            token=token,
            include_viewer_id=False,
        ) as stream:
            loop = asyncio.get_running_loop()
            next_check = loop.time() + LEASE_SECONDS / 3
            while not stream.closed.is_set():
                raw = await stream.read(max(0, next_check - loop.time()))
                if stream.closed.is_set():
                    return
                try:
                    msg = json.loads(raw) if raw and len(raw) <= 1024 else {}
                except ValueError:
                    msg = {}
                ping = isinstance(msg, dict) and msg.get("type") == "ping"
                if ping or loop.time() >= next_check:
                    if token is None and not await run_in_threadpool(guest_workspace_enabled, db):
                        await _logout(websocket)
                        return
                    count = await run_in_threadpool(online_count, rt, connection)
                    next_check = loop.time() + LEASE_SECONDS / 3
                    if ping and not stream.closed.is_set():
                        await stream.recheck()
                        await websocket.send_json({"type": "pong", "online_count": count})
                if isinstance(msg, dict) and msg.get("type") == "channel" and msg.get("channel") in _CHANNELS:
                    subscription.channel = msg["channel"]
    except (WebSocketDisconnect, asyncio.CancelledError):
        return
    except Exception:
        if websocket.client_state == websocket.application_state == WebSocketState.CONNECTED:
            await websocket.close(code=1013, reason="弹幕连接暂时中断，请稍后重试")
    finally:
        with CancelScope(shield=True):
            await run_in_threadpool(online_count, rt, connection, remove=True)
