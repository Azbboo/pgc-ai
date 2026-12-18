"""Single-flight request coalescing and legacy debounce keys."""

import time
import uuid
from collections.abc import Callable
from typing import Any, TypeVar

import redis

from app.infra.redis_keys import us_sf_key

T = TypeVar("T")


class RedisFlightMixin:
    @staticmethod
    def resolve_sf_lock_key(key: str, lock_key: str | None = None) -> str:
        if lock_key:
            return lock_key
        if key.startswith("pgc:us:"):
            return us_sf_key(key)
        return f"sf:lock:{key}"

    # --- 2. Distributed Single-Flight Anti-Stampede Lock ---
    def single_flight(
        self,
        key: str,
        loader: Callable[[], T],
        *,
        ttl_seconds: float = 60.0,
        lock_timeout_seconds: float = 15.0,
        lock_key: str | None = None,
        cache_predicate: Callable[[Any], bool] | None = None,
        cache_writer: Callable[[T], Any] | None = None,
    ) -> T:
        """Coalesce concurrent cold misses for `key` into a single upstream call."""

        def store(val):
            if cache_writer:
                cache_writer(val)
            else:
                self.set_json(key, val, ttl_seconds=ttl_seconds)

        should_cache = cache_predicate or (lambda v: v is not None)
        cached = self.get_json(key)
        if cached is not None and should_cache(cached):
            return cached

        local_lock = self._get_key_lock(key)
        with local_lock:
            cached = self.get_json(key)
            if cached is not None and should_cache(cached):
                return cached

            if self._sync_client is not None:
                dist_lock_key = self.resolve_sf_lock_key(key, lock_key=lock_key)
                token = uuid.uuid4().hex
                deadline = time.time() + lock_timeout_seconds
                acquired = False
                redis_failed = False
                try:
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
                            if cached is not None and should_cache(cached):
                                return cached
                    except redis.RedisError:
                        redis_failed = True

                    if not redis_failed:
                        val = loader()
                        if should_cache(val):
                            store(val)
                        return val
                finally:
                    if acquired:
                        if hasattr(self._sync_client, "eval"):
                            self.release_lease(dist_lock_key, token)
                        else:
                            # Legacy single-flight adapters expose only GET and DELETE.
                            try:
                                if self._sync_client.get(dist_lock_key) == token:
                                    self._sync_client.delete(dist_lock_key)
                            except Exception:
                                pass

            val = loader()
            if should_cache(val):
                store(val)
            return val
