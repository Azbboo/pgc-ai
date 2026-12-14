"""Register each market feed before the socket advertises it as connected."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

import redis.asyncio as aioredis

if TYPE_CHECKING:
    from app.infra.redis_client import RedisRuntime

Event = tuple[str, dict[str, Any]]
Messages = AsyncIterator[Event]


def _decode(msg: dict[str, Any] | None) -> Event | None:
    if not msg or msg.get("type") != "message":
        return None
    try:
        value = json.loads(str(msg["data"]))
    except (KeyError, ValueError):
        return None
    return (str(msg.get("channel", "")), value) if isinstance(value, dict) else None


@asynccontextmanager
async def channel_messages(
    runtime: RedisRuntime, channels: Sequence[str], *, poll_timeout: float = 1.0
) -> AsyncIterator[Messages]:
    targets = list(dict.fromkeys(str(ch) for ch in channels if str(ch).strip()))
    if not targets:
        raise ValueError("No stream channels")

    if runtime.redis_url:
        async with (
            aioredis.from_url(runtime.redis_url, decode_responses=True) as client,
            client.pubsub() as bus,
        ):
            # subscribe() writes a command. Wait for Redis to ACK all requested channels
            # before yielding control to the caller sending session_status.
            pending = set(targets)
            early: list[Event] = []
            async with asyncio.timeout(5):
                await bus.subscribe(*targets)
                while pending:
                    msg = await bus.get_message(ignore_subscribe_messages=False, timeout=poll_timeout)
                    if msg and msg.get("type") == "subscribe":
                        pending.discard(str(msg["channel"]))
                    elif event := _decode(msg):
                        early.append(event)

            async def remote() -> Messages:
                for item in early:
                    yield item
                while True:
                    msg = await bus.get_message(ignore_subscribe_messages=True, timeout=poll_timeout)
                    if event := _decode(msg):
                        yield event

            yield remote()
        return

    queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=512)
    entry = (asyncio.get_running_loop(), queue)

    async def local() -> Messages:
        while True:
            yield await queue.get()

    with runtime._sub_lock:
        for name in targets:
            runtime._local_multi_subs.setdefault(name, set()).add(entry)
    try:
        yield local()
    finally:
        with runtime._sub_lock:
            for name in targets:
                subscribers = runtime._local_multi_subs.get(name)
                if subscribers:
                    subscribers.discard(entry)
