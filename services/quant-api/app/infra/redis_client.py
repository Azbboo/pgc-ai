"""Redis Infrastructure Runtime: Hot Cache, Single-Flight Anti-Stampede Lock, Quota Limiter & Pub/Sub Bus.

- When `REDIS_URL` is configured, all operations use real Redis (sync + async Pub/Sub) so multi-worker
  API pods and standalone `quant-worker` share caches, locks, quotas, and real-time broadcasts.
- When `REDIS_URL` is unset (local dev / offline unit tests), transparently uses an in-process
  thread-safe equivalent with identical semantics.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any, TypeVar

import redis
import redis.asyncio as aioredis

from app.config import Settings, get_settings

logger = logging.getLogger("pgc_ai.redis_runtime")

T = TypeVar("T")

INTRADAY_EVENTS_CHANNEL = "pgc:intraday:events"


class RedisRuntime:
    """Unified Redis / in-memory runtime providing cache, Single-Flight, quota, and Pub/Sub."""

    def __init__(self, redis_url: str = "") -> None:
        self.redis_url = redis_url.strip()
        self._sync_client: redis.Redis | None = None
        if self.redis_url:
            try:
                self._sync_client = redis.Redis.from_url(
                    self.redis_url,
                    decode_responses=True,
                    socket_connect_timeout=2.0,
                    socket_timeout=3.0,
                )
            except Exception:
                self._sync_client = None

        self._mem_lock = threading.RLock()
        self._mem_cache: dict[str, tuple[float, str]] = {}
        self._mem_quotas: dict[str, tuple[float, int]] = {}
        self._key_locks_guard = threading.Lock()
        self._key_locks: dict[str, threading.Lock] = {}

        # In-process Pub/Sub subscriber registry (used when REDIS_URL is unset)
        self._sub_lock = threading.Lock()
        self._local_subs: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]]] = {}

    @property
    def is_redis_enabled(self) -> bool:
        return self._sync_client is not None

    def _get_key_lock(self, key: str) -> threading.Lock:
        with self._key_locks_guard:
            lk = self._key_locks.get(key)
            if lk is None:
                lk = threading.Lock()
                self._key_locks[key] = lk
            return lk

    # --- 1. JSON Hot Cache ---
    def get_json(self, key: str) -> Any | None:
        if self._sync_client is not None:
            try:
                raw = self._sync_client.get(key)
                return json.loads(raw) if raw is not None else None
            except Exception:
                pass
        with self._mem_lock:
            entry = self._mem_cache.get(key)
            if not entry:
                return None
            exp_ts, raw = entry
            if time.time() > exp_ts:
                self._mem_cache.pop(key, None)
                return None
            return json.loads(raw)

    def set_json(self, key: str, value: Any, *, ttl_seconds: float = 60.0) -> None:
        raw = json.dumps(value, ensure_ascii=False)
        if self._sync_client is not None:
            try:
                self._sync_client.setex(key, max(1, int(ttl_seconds)), raw)
                return
            except Exception:
                pass
        with self._mem_lock:
            self._mem_cache[key] = (time.time() + max(1.0, ttl_seconds), raw)

    # --- 2. Distributed Single-Flight Anti-Stampede Lock ---
    def single_flight(
        self,
        key: str,
        loader: Callable[[], T],
        *,
        ttl_seconds: float = 60.0,
        lock_timeout_seconds: float = 15.0,
    ) -> T:
        """Coalesce concurrent cold misses for `key` into a single upstream call."""
        cached = self.get_json(key)
        if cached is not None:
            return cached

        local_lock = self._get_key_lock(key)
        with local_lock:
            cached = self.get_json(key)
            if cached is not None:
                return cached

            if self._sync_client is not None:
                dist_lock_key = f"sf:lock:{key}"
                token = uuid.uuid4().hex
                deadline = time.time() + lock_timeout_seconds
                acquired = False
                try:
                    while time.time() < deadline:
                        acquired = bool(
                            self._sync_client.set(
                                dist_lock_key,
                                token,
                                nx=True,
                                px=int(lock_timeout_seconds * 1000),
                            )
                        )
                        if acquired:
                            break
                        time.sleep(0.05)
                        cached = self.get_json(key)
                        if cached is not None:
                            return cached
                    val = loader()
                    self.set_json(key, val, ttl_seconds=ttl_seconds)
                    return val
                except Exception:
                    pass
                finally:
                    if acquired:
                        try:
                            if self._sync_client.get(dist_lock_key) == token:
                                self._sync_client.delete(dist_lock_key)
                        except Exception:
                            pass

            val = loader()
            self.set_json(key, val, ttl_seconds=ttl_seconds)
            return val

    # --- 3. Fixed/Sliding-Window Quota & Rate Limiter ---
    def consume_quota(
        self,
        bucket_key: str,
        *,
        limit: int,
        window_seconds: int = 3600,
    ) -> tuple[bool, int, int]:
        """Consume 1 unit from `bucket_key`. Returns (allowed, remaining, reset_seconds)."""
        if limit <= 0:
            return False, 0, window_seconds

        if self._sync_client is not None:
            try:
                pipe = self._sync_client.pipeline()
                pipe.incr(bucket_key)
                pipe.ttl(bucket_key)
                count, ttl = pipe.execute()
                count_i = int(count)
                ttl_i = int(ttl)
                if count_i == 1 or ttl_i < 0:
                    self._sync_client.expire(bucket_key, window_seconds)
                    ttl_i = window_seconds
                allowed = count_i <= limit
                return allowed, max(0, limit - count_i), max(1, ttl_i)
            except Exception:
                pass

        now = time.time()
        with self._mem_lock:
            exp_ts, cnt = self._mem_quotas.get(bucket_key, (0.0, 0))
            if now >= exp_ts:
                exp_ts = now + window_seconds
                cnt = 0
            cnt += 1
            self._mem_quotas[bucket_key] = (exp_ts, cnt)
            allowed = cnt <= limit
            return allowed, max(0, limit - cnt), max(1, int(exp_ts - now))

    # --- 4. Pub/Sub Event Bus (Worker -> Multi-Replica WebSocket Fan-Out) ---
    def publish_event(self, payload: dict[str, Any], *, channel: str = INTRADAY_EVENTS_CHANNEL) -> int:
        raw = json.dumps(payload, ensure_ascii=False)
        if self._sync_client is not None:
            try:
                return int(self._sync_client.publish(channel, raw))
            except Exception:
                pass

        delivered = 0
        with self._sub_lock:
            subs = list(self._local_subs.get(channel, set()))
        for loop, queue in subs:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, payload)
                delivered += 1
            except Exception:
                pass
        return delivered

    async def subscribe_events(
        self,
        *,
        channel: str = INTRADAY_EVENTS_CHANNEL,
        poll_timeout: float = 1.0,
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield live event payloads published on `channel` (Redis Pub/Sub or local queue)."""
        if self.redis_url:
            client = aioredis.from_url(self.redis_url, decode_responses=True)
            pubsub = client.pubsub()
            try:
                await pubsub.subscribe(channel)
                while True:
                    msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=poll_timeout)
                    if msg and msg.get("type") == "message":
                        try:
                            data = json.loads(str(msg["data"]))
                            if isinstance(data, dict):
                                yield data
                        except Exception:
                            continue
                    else:
                        await asyncio.sleep(0.05)
            finally:
                try:
                    await pubsub.unsubscribe(channel)
                    await pubsub.close()
                    await client.aclose()
                except Exception:
                    pass
            return

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        entry = (loop, queue)
        with self._sub_lock:
            self._local_subs.setdefault(channel, set()).add(entry)
        try:
            while True:
                item = await queue.get()
                yield item
        finally:
            with self._sub_lock:
                subs = self._local_subs.get(channel)
                if subs:
                    subs.discard(entry)

    def clear_local_state(self) -> None:
        with self._mem_lock:
            self._mem_cache.clear()
            self._mem_quotas.clear()

    def close(self) -> None:
        if self._sync_client is not None:
            try:
                self._sync_client.close()
            except Exception:
                pass
            self._sync_client = None


_runtime_lock = threading.Lock()
_runtime_instance: RedisRuntime | None = None


def get_redis_runtime(settings: Settings | None = None) -> RedisRuntime:
    global _runtime_instance
    if _runtime_instance is None:
        with _runtime_lock:
            if _runtime_instance is None:
                cfg = settings or get_settings()
                _runtime_instance = RedisRuntime(cfg.redis_url)
    return _runtime_instance


def reset_redis_runtime(new_runtime: RedisRuntime | None = None) -> None:
    global _runtime_instance
    with _runtime_lock:
        if _runtime_instance is not None and _runtime_instance is not new_runtime:
            _runtime_instance.close()
        _runtime_instance = new_runtime
