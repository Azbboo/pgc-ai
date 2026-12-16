"""Connection lifetime and cleanup shared by the two independent quote feeds."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

from anyio import CancelScope
from fastapi import WebSocket

from app.config import Settings
from app.infra.channel_stream import Messages, channel_messages
from app.infra.redis_client import RedisRuntime

Forward = Callable[[Messages, WebSocket, str, str, asyncio.Event], Awaitable[None]]


async def accept_market_socket(socket: WebSocket, settings: Settings) -> bool:
    origins = socket.headers.getlist("origin")
    if origins and (len(origins) != 1 or origins[0] not in settings.cors_origin_list()):
        await socket.close(code=1008)
        return False
    await socket.accept()
    return True


class MarketConnection:
    def __init__(self, socket: WebSocket, forwarder: asyncio.Task[None], closed: asyncio.Event):
        self.socket = socket
        self.forwarder = forwarder
        self.closed = closed
        self.receiver: asyncio.Task[str] | None = None

    async def read(self, seconds: float, refresh: asyncio.Event | None = None) -> str | None:
        # A refresh must not cancel a reader that may be consuming a client's subscription.
        if self.receiver is None:
            self.receiver = asyncio.create_task(self.socket.receive_text())
        waiting: set[asyncio.Task[Any]] = {self.receiver, self.forwarder}
        changed = asyncio.create_task(refresh.wait()) if refresh is not None else None
        if changed:
            waiting.add(changed)
        try:
            done, _ = await asyncio.wait(waiting, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
            if self.forwarder in done:
                self.forwarder.result()
                if not self.closed.is_set():
                    raise ConnectionError("market subscription ended")
                return None
            if self.receiver in done:
                message = self.receiver.result()
                self.receiver = None
                return message
            return None
        finally:
            if changed:
                await _release(changed)


async def _release(*tasks: asyncio.Task[Any] | None) -> None:
    active = [task for task in tasks if task is not None]
    for task in active:
        if not task.done():
            task.cancel()
    with CancelScope(shield=True):
        await asyncio.gather(*active, return_exceptions=True)


@asynccontextmanager
async def market_connection(
    socket: WebSocket,
    runtime: RedisRuntime,
    channels: Sequence[str],
    user: str,
    session: str,
    greeting: dict[str, Any],
    forward: Forward,
    *,
    include_viewer_id: bool = True,
) -> AsyncIterator[MarketConnection]:
    stack = AsyncExitStack()
    try:
        messages = await stack.enter_async_context(channel_messages(runtime, channels))
        # The browser checks the authenticated account before accepting any market data.
        await socket.send_json({**greeting, "viewer_id": user or None} if include_viewer_id else greeting)
        closed = asyncio.Event()
        task = asyncio.create_task(forward(messages, socket, user, session, closed))
        stream = MarketConnection(socket, task, closed)
        try:
            yield stream
        finally:
            await _release(stream.receiver, task)
    finally:
        # ASGI servers can cancel the request while the Redis client is releasing its pool.
        with CancelScope(shield=True):
            await stack.aclose()
