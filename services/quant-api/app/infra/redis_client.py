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
from collections.abc import AsyncIterator, Sequence
from typing import Any

import redis
import redis.asyncio as aioredis

from app.config import Settings, get_settings
from app.infra.channel_stream import channel_messages
from app.infra.redis_cache import RedisCacheMixin
from app.infra.redis_flight import RedisFlightMixin
from app.infra.redis_keys import (
    CONTROL_EVENTS_CHANNEL,
    INTRADAY_EVENTS_CHANNEL,
    PRESENCE_ONLINE_KEY,
    US_ALERT_CHANNEL,
    US_ALL_CHANNELS,
    US_FLOW_CHANNEL,
    US_TICK_CHANNEL,
    WORKER_COMMAND_QUEUE_KEY,
    WORKER_COMMANDS_CHANNEL,
    entitlement_cache_key,
    llm_day_quota_key,
    llm_guest_quota_key,
    llm_hour_quota_key,
    login_ratelimit_key,
    login_user_ratelimit_key,
    revoked_sid_key,
    us_chain_key,
    us_flow_recent_key,
    us_quote_key,
    us_sf_key,
    us_structure_key,
    user_auth_cache_key,
)
from app.infra.redis_ops import RedisSecurityOpsMixin
from app.infra.worker_commands import WorkerCommandsMixin

logger = logging.getLogger("pgc_ai.redis_runtime")

__all__ = [
    "CONTROL_EVENTS_CHANNEL",
    "INTRADAY_EVENTS_CHANNEL",
    "PRESENCE_ONLINE_KEY",
    "US_ALERT_CHANNEL",
    "US_ALL_CHANNELS",
    "US_FLOW_CHANNEL",
    "US_TICK_CHANNEL",
    "WORKER_COMMANDS_CHANNEL",
    "WORKER_COMMAND_QUEUE_KEY",
    "RedisRuntime",
    "entitlement_cache_key",
    "get_redis_runtime",
    "llm_day_quota_key",
    "llm_guest_quota_key",
    "llm_hour_quota_key",
    "login_ratelimit_key",
    "login_user_ratelimit_key",
    "reset_redis_runtime",
    "revoked_sid_key",
    "us_chain_key",
    "us_flow_recent_key",
    "us_quote_key",
    "us_sf_key",
    "us_structure_key",
    "user_auth_cache_key",
]

_SINGLE_QUOTA_CONSUME_LUA = """
local k = KEYS[1]
local lim = tonumber(ARGV[1])
local win = tonumber(ARGV[2])
local units = tonumber(ARGV[3]) or 1
if units < 1 then units = 1 end
local cur = tonumber(redis.call('GET', k) or '0') or 0
local ttl = tonumber(redis.call('TTL', k)) or -2
if ttl == -1 then
    redis.call('EXPIRE', k, win)
    ttl = win
elseif ttl < 0 then
    ttl = win
end
if (cur + units) > lim then
    return {0, math.max(0, lim - cur), math.max(1, ttl)}
end
local nxt = redis.call('INCRBY', k, units)
if nxt == units or tonumber(redis.call('TTL', k)) < 0 then
    redis.call('EXPIRE', k, win)
    ttl = win
end
return {1, math.max(0, lim - nxt), math.max(1, ttl)}
"""

_SINGLE_QUOTA_REFUND_LUA = """
local k = KEYS[1]
local units = tonumber(ARGV[1]) or 1
if units < 1 then return 0 end
local cur = tonumber(redis.call('GET', k) or '0') or 0
if cur <= 0 then return 0 end
if cur <= units then
    redis.call('SET', k, 0, 'KEEPTTL')
    return 0
end
return redis.call('DECRBY', k, units)
"""


class RedisRuntime(RedisFlightMixin, RedisCacheMixin, RedisSecurityOpsMixin, WorkerCommandsMixin):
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
        self._mem_lists: dict[str, tuple[float, list[str]]] = {}
        self._mem_quotas: dict[str, tuple[float, int]] = {}
        self._mem_zsets: dict[str, dict[str, float]] = {}
        self._key_locks_guard = threading.Lock()
        self._key_locks: dict[str, threading.Lock] = {}

        # In-process Pub/Sub subscriber registry (used when REDIS_URL is unset)
        self._sub_lock = threading.Lock()
        self._local_subs: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]]] = {}
        self._local_multi_subs: dict[
            str, set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[tuple[str, dict[str, Any]]]]]
        ] = {}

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

    def set_json(self, key: str, value: Any, *, ttl_seconds: float = 60.0, shared: bool = False) -> bool:
        raw = json.dumps(value, ensure_ascii=False)
        if self._sync_client is not None:
            try:
                stored = self._sync_client.setex(key, max(1, int(ttl_seconds)), raw)
                return bool(stored) or (stored is None and self._sync_client.get(key) == raw)
            except Exception:
                if shared:
                    return False
        if shared and self.redis_url:
            return False
        with self._mem_lock:
            self._mem_cache[key] = (time.time() + max(1.0, ttl_seconds), raw)
        return True

    def acquire_single_flight(self, key: str, *, ttl_seconds: float = 120.0) -> bool:
        """Acquire a non-blocking distributed lock / debounce key (Redis SET NX EX + in-memory fallback)."""
        ttl = max(1, int(ttl_seconds))
        if self._sync_client is not None:
            try:
                return bool(self._sync_client.set(key, "1", nx=True, ex=ttl))
            except Exception:
                pass
        with self._mem_lock:
            now = time.time()
            entry = self._mem_cache.get(key)
            if entry and entry[0] > now:
                return False
            self._mem_cache[key] = (now + float(ttl), "1")
            return True

    def release_single_flight(self, key: str) -> None:
        """Release a lock key previously acquired via `acquire_single_flight`."""
        self.delete_key(key)

    def acquire_lease(self, key: str, ttl_seconds: float) -> str | None:
        """A configured but unavailable lock service must not elect a local writer."""
        token = uuid.uuid4().hex
        ttl = max(1, int(ttl_seconds))
        if self._sync_client is not None or self.redis_url:
            try:
                return token if self._sync_client.set(key, token, nx=True, ex=ttl) else None
            except Exception:
                return None
        with self._mem_lock:
            now = time.time()
            if self._mem_cache.get(key, (0, ""))[0] > now:
                return None
            self._mem_cache[key] = (now + ttl, token)
            return token

    def _owned(self, key: str, token: str, ttl: int | None) -> bool:
        if not token:
            return False
        if self._sync_client is not None or self.redis_url:
            try:
                if ttl is None:
                    return self._sync_client.get(key) == token
                script = """
                    if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
                    if ARGV[2] == '0' then return redis.call('DEL', KEYS[1]) end
                    return redis.call('EXPIRE', KEYS[1], ARGV[2])
                """
                return bool(self._sync_client.eval(script, 1, key, token, ttl))
            except Exception:
                return False
        with self._mem_lock:
            now = time.time()
            expires, owner = self._mem_cache.get(key, (0, ""))
            if owner != token or expires <= now:
                return False
            if ttl == 0:
                del self._mem_cache[key]
            elif ttl is not None:
                self._mem_cache[key] = (now + ttl, token)
            return True

    def holds_lease(self, key: str, token: str) -> bool:
        return self._owned(key, token, None)

    def renew_lease(self, key: str, token: str, ttl_seconds: float) -> bool:
        return self._owned(key, token, max(1, int(ttl_seconds)))

    def release_lease(self, key: str, token: str) -> bool:
        return self._owned(key, token, 0)

    # --- 3. Fixed/Sliding-Window Quota & Rate Limiter ---
    def eval_shared(self, script: str, keys: tuple[str, ...], args: tuple[Any, ...]) -> Any:
        """Run an atomic operation that requires the shared server, propagating unavailability."""
        if self._sync_client is None:
            raise ConnectionError("Shared cache unavailable")
        return self._sync_client.eval(script, len(keys), *keys, *args)

    def consume_quota(
        self,
        bucket_key: str,
        *,
        limit: int,
        window_seconds: int = 3600,
        units: int = 1,
        shared: bool = False,
    ) -> tuple[bool, int, int]:
        """Atomically check & consume `units` from `bucket_key`. Returns (allowed, remaining, reset_seconds)."""
        cost = max(0, int(units))
        if cost == 0:
            used, ttl = self.get_quota_usage(bucket_key)
            return True, max(0, limit - used), max(1, ttl or window_seconds)
        if limit <= 0:
            return False, 0, window_seconds

        if self._sync_client is not None:
            try:
                res = self._sync_client.eval(
                    _SINGLE_QUOTA_CONSUME_LUA,
                    1,
                    bucket_key,
                    str(int(limit)),
                    str(max(1, int(window_seconds))),
                    str(cost),
                )
                if isinstance(res, list | tuple) and len(res) >= 3:
                    return bool(int(res[0])), max(0, int(res[1])), max(1, int(res[2]))
            except Exception:
                pass

        if shared:
            return False, 0, window_seconds
        now = time.time()
        with self._mem_lock:
            exp_ts, cnt = self._mem_quotas.get(bucket_key, (0.0, 0))
            if now >= exp_ts:
                exp_ts = now + window_seconds
                cnt = 0
            if cnt + cost > limit:
                self._mem_quotas[bucket_key] = (exp_ts, cnt)
                return False, max(0, limit - cnt), max(1, int(exp_ts - now))
            cnt += cost
            self._mem_quotas[bucket_key] = (exp_ts, cnt)
            return True, max(0, limit - cnt), max(1, int(exp_ts - now))

    def refund_quota(self, bucket_key: str, *, units: int = 1) -> None:
        """Best-effort refund of previously reserved `units` into `bucket_key` (clamped at 0)."""
        amt = max(0, int(units))
        if amt <= 0:
            return
        if self._sync_client is not None:
            try:
                self._sync_client.eval(_SINGLE_QUOTA_REFUND_LUA, 1, bucket_key, str(amt))
                return
            except Exception:
                pass
        now = time.time()
        with self._mem_lock:
            entry = self._mem_quotas.get(bucket_key)
            if entry and now < entry[0]:
                self._mem_quotas[bucket_key] = (entry[0], max(0, entry[1] - amt))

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
            multi_subs = list(self._local_multi_subs.get(channel, set()))
        for loop, queue in subs:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, payload)
                delivered += 1
            except Exception:
                pass
        for loop, multi_queue in multi_subs:
            try:
                loop.call_soon_threadsafe(multi_queue.put_nowait, (channel, payload))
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

    async def subscribe_multi(
        self,
        channels: Sequence[str],
        *,
        poll_timeout: float = 1.0,
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """Yield `(channel, payload)` pairs across multiple channels (Redis Pub/Sub or local queue)."""
        if not any(str(ch).strip() for ch in channels):
            return
        async with channel_messages(self, channels, poll_timeout=poll_timeout) as messages:
            async for event in messages:
                yield event

    def clear_local_state(self) -> None:
        with self._mem_lock:
            self._mem_cache.clear()
            self._mem_lists.clear()
            self._mem_quotas.clear()
            self._mem_zsets.clear()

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
