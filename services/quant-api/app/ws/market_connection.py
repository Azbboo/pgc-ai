"""Connection lifetime, live session checks and cleanup for the market and lobby feeds."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from functools import partial
from time import monotonic
from typing import Any

from anyio import CancelScope
from fastapi import WebSocket, WebSocketDisconnect

from app.auth.security import verify_token_session
from app.config import Settings
from app.infra.channel_stream import Messages, channel_messages
from app.infra.redis_client import RedisRuntime
from app.storage.duckdb_client import DuckDBClient


async def accept_market_socket(socket: WebSocket, settings: Settings) -> bool:
    origins = socket.headers.getlist("origin")
    if origins and (len(origins) != 1 or origins[0] not in settings.cors_origin_list()):
        await socket.close(code=1008)
        return False
    await socket.accept()
    return True


class MarketConnection:
    def __init__(
        self, socket: WebSocket, db: DuckDBClient, token: str | None, settings: Settings, runtime: RedisRuntime
    ):
        self.socket = socket
        self.closed = asyncio.Event()
        self.forwarder: asyncio.Task[None]
        self.receiver: asyncio.Task[str] | None = None
        self._verify = partial(verify_token_session, db, token, settings, runtime) if token else None
        self._next_check = 0.0

    async def recheck(self) -> None:
        if self._verify is None:
            return  # Public guest subscriptions have their own workspace policy.
        verified = await asyncio.to_thread(self._verify)
        if self.closed.is_set():
            raise WebSocketDisconnect(code=1008)
        if verified is None or verified[0].must_change_password:
            self.closed.set()
            await self.socket.close(code=1008)
            raise WebSocketDisconnect(code=1008)
        self._next_check = monotonic() + 15

    async def read(self, seconds: float, refresh: asyncio.Event | None = None) -> str | None:
        # A refresh must not cancel a reader that may be consuming a client's subscription.
        if self.receiver is None:
            self.receiver = asyncio.create_task(self.socket.receive_text())
        waiting: set[asyncio.Task[Any]] = {self.receiver, self.forwarder}
        changed = asyncio.create_task(refresh.wait()) if refresh is not None else None
        if changed:
            waiting.add(changed)
        try:
            if self._verify:
                seconds = min(seconds, max(0.0, self._next_check - monotonic()))
            done, _ = await asyncio.wait(waiting, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
            if self.forwarder in done:
                self.forwarder.result()
                if not self.closed.is_set():
                    raise ConnectionError("market subscription ended")
                return None
            # Also check on busy connections where reads never time out.
            if self._verify and monotonic() >= self._next_check:
                await self.recheck()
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


Forward = Callable[[Messages, MarketConnection, str, str], Awaitable[None]]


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
    db: DuckDBClient,
    settings: Settings,
    token: str | None,
    include_viewer_id: bool = True,
) -> AsyncIterator[MarketConnection]:
    stack = AsyncExitStack()
    try:
        messages = await stack.enter_async_context(channel_messages(runtime, channels))
        # A revocation may have been published between the handshake and the subscription ACK.
        stream = MarketConnection(socket, db, token, settings, runtime)
        await stream.recheck()
        # The browser checks the authenticated account before accepting any market data.
        await socket.send_json({**greeting, "viewer_id": user or None} if include_viewer_id else greeting)
        stream.forwarder = asyncio.create_task(forward(messages, stream, user, session))
        try:
            yield stream
        finally:
            await _release(stream.receiver, stream.forwarder)
    finally:
        # ASGI servers can cancel the request while the Redis client is releasing its pool.
        with CancelScope(shield=True):
            await stack.aclose()
