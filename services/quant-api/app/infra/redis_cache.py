"""JSON and capped list operations shared by the remote and local runtimes."""

import json
import time
from collections.abc import Callable
from typing import Any


class RedisCacheMixin:
    def set_json_if(self, key: str, value: Any, ttl: float, accept: Callable[[Any], bool]) -> bool:
        """Compare and replace without allowing a slower observer to rewind a cache."""
        if self._sync_client is None:
            with self._mem_lock:
                return accept(self.get_json(key)) and self.set_json(key, value, ttl_seconds=ttl, shared=True)
        try:
            with self._sync_client.pipeline() as pipe:
                pipe.watch(key)
                raw = pipe.get(key)
                if raw and not accept(json.loads(raw)):
                    return False
                pipe.multi()
                pipe.setex(key, max(1, int(ttl)), json.dumps(value, ensure_ascii=False))
                return bool(pipe.execute()[0])
        except Exception:
            return False

    # --- 1. JSON Hot Cache ---
    def get_json_many(self, keys: list[str]) -> dict[str, Any]:
        """Read several independent observations with a single timeout budget."""
        keys = list(dict.fromkeys(keys))
        if not keys:
            return {}
        if self._sync_client is None:
            return {key: self.get_json(key) for key in keys}
        try:
            raw = self._sync_client.mget(keys)
        except Exception:
            return {}
        result = {}
        for key, value in zip(keys, raw, strict=False):
            if value is not None:
                try:
                    result[key] = json.loads(value)
                except (TypeError, ValueError):
                    continue
        return result

    def delete_key(self, key: str) -> None:
        if self._sync_client is not None:
            try:
                self._sync_client.delete(key)
            except Exception:
                pass
        with self._mem_lock:
            self._mem_cache.pop(key, None)
            self._mem_lists.pop(key, None)
            self._mem_quotas.pop(key, None)
            self._mem_zsets.pop(key, None)

    def append_capped_json(
        self,
        key: str,
        item: Any,
        *,
        max_items: int = 200,
        ttl_seconds: float = 86400.0,
    ) -> list[Any]:
        """Prepend `item` to a bounded JSON list (newest first) in Redis or in-memory fallback."""
        cap = max(1, int(max_items))
        raw = json.dumps(item, ensure_ascii=False)
        if self._sync_client is not None:
            try:
                pipe = self._sync_client.pipeline()
                pipe.lpush(key, raw)
                pipe.ltrim(key, 0, cap - 1)
                pipe.expire(key, max(1, int(ttl_seconds)))
                pipe.lrange(key, 0, cap - 1)
                res = pipe.execute()
                items = res[-1] if res else []
                return [json.loads(x) for x in items]
            except Exception:
                pass

        with self._mem_lock:
            now = time.time()
            entry = self._mem_lists.get(key)
            existing = list(entry[1]) if entry and now <= entry[0] else []
            updated = [raw, *existing][:cap]
            self._mem_lists[key] = (now + max(1.0, ttl_seconds), updated)
            return [json.loads(x) for x in updated]

    def get_json_list(self, key: str, *, limit: int | None = None) -> list[Any]:
        """Read bounded JSON list (newest first) from Redis or in-memory fallback."""
        if limit is not None and limit <= 0:
            return []
        if self._sync_client is not None:
            try:
                end = (limit - 1) if limit is not None else -1
                items = self._sync_client.lrange(key, 0, end)
                return [json.loads(x) for x in items]
            except Exception:
                pass

        with self._mem_lock:
            entry = self._mem_lists.get(key)
            if not entry:
                return []
            exp_ts, raw_items = entry
            if time.time() > exp_ts:
                self._mem_lists.pop(key, None)
                return []
            sliced = raw_items[:limit] if limit is not None else raw_items
            return [json.loads(x) for x in sliced]
