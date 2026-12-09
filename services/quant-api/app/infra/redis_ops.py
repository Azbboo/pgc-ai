"""Security, presence, rate-limit, entitlement & control-plane operations mixin for RedisRuntime."""

from __future__ import annotations

import math
import time
import uuid
from typing import TYPE_CHECKING, Any

from app.infra.redis_keys import (
    CONTROL_EVENTS_CHANNEL,
    PRESENCE_ONLINE_KEY,
    ai_budget_cost_day_key,
    ai_budget_tokens_day_key,
    entitlement_cache_key,
    revoked_sid_key,
    session_token_version_key,
    user_auth_cache_key,
)

if TYPE_CHECKING:
    import threading

    import redis

_SLIDING_WINDOW_CONSUME_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local cutoff = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local win = tonumber(ARGV[4])
local member = ARGV[5]

redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local count = redis.call('ZCARD', key)
if count < limit then
    redis.call('ZADD', key, now, member)
    redis.call('EXPIRE', key, win)
    return {1, limit - (count + 1), 0}
end
local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
local oldest_score = now
if oldest and #oldest >= 2 then
    oldest_score = tonumber(oldest[2]) or now
end
local retry = math.ceil((oldest_score + win) - now)
if retry < 1 then retry = 1 end
if retry > win then retry = win end
return {0, 0, retry}
"""

_DUAL_QUOTA_CONSUME_LUA = """
local hk, dk = KEYS[1], KEYS[2]
local h_lim, d_lim = tonumber(ARGV[1]), tonumber(ARGV[2])
local h_win, d_win = tonumber(ARGV[3]), tonumber(ARGV[4])
local units = tonumber(ARGV[5]) or 1
if units < 1 then units = 1 end
local h_cur = tonumber(redis.call('GET', hk) or '0') or 0
local h_ttl = tonumber(redis.call('TTL', hk)) or -2
if h_ttl == -1 then
    redis.call('EXPIRE', hk, h_win)
    h_ttl = h_win
elseif h_ttl < 0 then
    h_ttl = h_win
end
if (h_cur + units) > h_lim then return {0, 'hour', h_cur, h_ttl, 0, d_win} end
local d_cur = tonumber(redis.call('GET', dk) or '0') or 0
local d_ttl = tonumber(redis.call('TTL', dk)) or -2
if d_ttl == -1 then
    redis.call('EXPIRE', dk, d_win)
    d_ttl = d_win
elseif d_ttl < 0 then
    d_ttl = d_win
end
if (d_cur + units) > d_lim then return {0, 'day', h_cur, h_ttl, d_cur, d_ttl} end
local h_new = redis.call('INCRBY', hk, units)
if h_new == units or tonumber(redis.call('TTL', hk)) < 0 then
    redis.call('EXPIRE', hk, h_win)
    h_ttl = h_win
end
local d_new = redis.call('INCRBY', dk, units)
if d_new == units or tonumber(redis.call('TTL', dk)) < 0 then
    redis.call('EXPIRE', dk, d_win)
    d_ttl = d_win
end
return {1, '', h_new, h_ttl, d_new, d_ttl}
"""

_DUAL_QUOTA_REFUND_LUA = """
local hk, dk = KEYS[1], KEYS[2]
local units = tonumber(ARGV[1]) or 1
if units < 1 then return 0 end
for _, k in ipairs({hk, dk}) do
    local cur = tonumber(redis.call('GET', k) or '0') or 0
    if cur > 0 then
        if cur <= units then
            redis.call('SET', k, 0, 'KEEPTTL')
        else
            redis.call('DECRBY', k, units)
        end
    end
end
return 1
"""


class RedisSecurityOpsMixin:
    """Mixin adding presence ZSET, auth/entitlement cache, sid revocation, rate limit & Pub/Sub control."""

    _sync_client: redis.Redis | None
    _mem_lock: threading.RLock
    _mem_cache: dict[str, tuple[float, str]]
    _mem_quotas: dict[str, tuple[float, int]]
    _mem_zsets: dict[str, dict[str, float]]

    # Implemented by RedisRuntime
    def get_json(self, key: str) -> Any | None: ...
    def set_json(self, key: str, value: Any, *, ttl_seconds: float = 60.0) -> None: ...
    def delete_key(self, key: str) -> None: ...
    def publish_event(self, payload: dict[str, Any], *, channel: str = ...) -> int: ...

    # --- Presence ZSET (pgc:presence:online) ---
    def touch_presence(
        self,
        user_id: str,
        *,
        now_ts: float | None = None,
        throttle_seconds: int = 60,
        prune_older_than_seconds: int = 86400,
    ) -> bool:
        """Record user heartbeat in `pgc:presence:online` ZSET, throttled by `throttle_seconds`."""
        uid = user_id.strip()
        if not uid:
            return False
        now = float(now_ts if now_ts is not None else time.time())
        prune_before = now - max(60, prune_older_than_seconds)

        if self._sync_client is not None:
            try:
                if throttle_seconds > 0:
                    prev = self._sync_client.zscore(PRESENCE_ONLINE_KEY, uid)
                    if prev is not None and (now - float(prev)) < throttle_seconds:
                        return False
                pipe = self._sync_client.pipeline()
                pipe.zadd(PRESENCE_ONLINE_KEY, {uid: now})
                pipe.zremrangebyscore(PRESENCE_ONLINE_KEY, "-inf", prune_before)
                pipe.execute()
                return True
            except Exception:
                pass

        with self._mem_lock:
            zset = self._mem_zsets.setdefault(PRESENCE_ONLINE_KEY, {})
            prev_mem = zset.get(uid)
            if throttle_seconds > 0 and prev_mem is not None and (now - prev_mem) < throttle_seconds:
                return False
            zset[uid] = now
            stale = [member for member, score in zset.items() if score < prune_before]
            for member in stale:
                zset.pop(member, None)
            return True

    def count_online_users(self, *, within_seconds: int = 300, now_ts: float | None = None) -> int:
        now = float(now_ts if now_ts is not None else time.time())
        min_score = now - max(1, within_seconds)
        if self._sync_client is not None:
            try:
                return int(self._sync_client.zcount(PRESENCE_ONLINE_KEY, min_score, "+inf"))
            except Exception:
                pass
        with self._mem_lock:
            zset = self._mem_zsets.get(PRESENCE_ONLINE_KEY, {})
            return sum(1 for score in zset.values() if score >= min_score)

    def list_online_user_ids(self, *, within_seconds: int = 300, now_ts: float | None = None) -> list[str]:
        now = float(now_ts if now_ts is not None else time.time())
        min_score = now - max(1, within_seconds)
        if self._sync_client is not None:
            try:
                members = self._sync_client.zrangebyscore(PRESENCE_ONLINE_KEY, min_score, "+inf")
                return [str(m) for m in members]
            except Exception:
                pass
        with self._mem_lock:
            zset = self._mem_zsets.get(PRESENCE_ONLINE_KEY, {})
            return [m for m, score in sorted(zset.items(), key=lambda kv: kv[1], reverse=True) if score >= min_score]

    def remove_presence(self, user_id: str) -> None:
        uid = user_id.strip()
        if not uid:
            return
        if self._sync_client is not None:
            try:
                self._sync_client.zrem(PRESENCE_ONLINE_KEY, uid)
            except Exception:
                pass
        with self._mem_lock:
            zset = self._mem_zsets.get(PRESENCE_ONLINE_KEY)
            if zset is not None:
                zset.pop(uid, None)

    # --- Atomic Throttle Slot (e.g. 5-min DB last_active_at write-back) ---
    def acquire_throttle_slot(self, key: str, *, ttl_seconds: int) -> bool:
        ttl = max(1, int(ttl_seconds))
        if self._sync_client is not None:
            try:
                return bool(self._sync_client.set(key, "1", nx=True, ex=ttl))
            except Exception:
                pass
        now = time.time()
        with self._mem_lock:
            entry = self._mem_cache.get(key)
            if entry is not None and now < entry[0]:
                return False
            self._mem_cache[key] = (now + ttl, "1")
            return True

    # --- Sliding-Window Rate Limiter ---
    def check_sliding_window(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
        now_ts: float | None = None,
    ) -> tuple[bool, int, int]:
        """Inspect sliding window without consuming a hit. Returns (allowed, remaining, retry_after_seconds)."""
        if limit <= 0:
            return False, 0, max(1, window_seconds)
        now = float(now_ts if now_ts is not None else time.time())
        cutoff = now - max(1, window_seconds)

        if self._sync_client is not None:
            try:
                pipe = self._sync_client.pipeline()
                pipe.zremrangebyscore(key, "-inf", cutoff)
                pipe.zcard(key)
                pipe.zrange(key, 0, 0, withscores=True)
                _, count, oldest = pipe.execute()
                count_i = int(count)
                if count_i < limit:
                    return True, max(0, limit - count_i), 0
                oldest_score = float(oldest[0][1]) if oldest else now
                retry = max(1, min(window_seconds, math.ceil((oldest_score + window_seconds) - now)))
                return False, 0, retry
            except Exception:
                pass

        with self._mem_lock:
            zset = self._mem_zsets.setdefault(key, {})
            expired = [m for m, ts in zset.items() if ts <= cutoff]
            for m in expired:
                zset.pop(m, None)
            count_i = len(zset)
            if count_i < limit:
                return True, max(0, limit - count_i), 0
            oldest_score = min(zset.values()) if zset else now
            retry = max(1, min(window_seconds, math.ceil((oldest_score + window_seconds) - now)))
            return False, 0, retry

    def record_sliding_window_hit(
        self,
        key: str,
        *,
        window_seconds: int,
        now_ts: float | None = None,
    ) -> int:
        now = float(now_ts if now_ts is not None else time.time())
        cutoff = now - max(1, window_seconds)
        member = f"{now:.6f}:{uuid.uuid4().hex[:10]}"
        ttl = max(1, int(window_seconds))

        if self._sync_client is not None:
            try:
                pipe = self._sync_client.pipeline()
                pipe.zremrangebyscore(key, "-inf", cutoff)
                pipe.zadd(key, {member: now})
                pipe.expire(key, ttl)
                pipe.zcard(key)
                res = pipe.execute()
                return int(res[-1])
            except Exception:
                pass

        with self._mem_lock:
            zset = self._mem_zsets.setdefault(key, {})
            expired = [m for m, ts in zset.items() if ts <= cutoff]
            for m in expired:
                zset.pop(m, None)
            zset[member] = now
            return len(zset)

    def consume_sliding_window(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
        now_ts: float | None = None,
    ) -> tuple[bool, int, int]:
        """Atomically check and consume 1 sliding-window slot. Returns (allowed, remaining, retry_after)."""
        win = max(1, int(window_seconds))
        if limit <= 0:
            return False, 0, win
        now = float(now_ts if now_ts is not None else time.time())
        cutoff = now - win
        member = f"{now:.6f}:{uuid.uuid4().hex[:10]}"

        if self._sync_client is not None:
            try:
                res = self._sync_client.eval(
                    _SLIDING_WINDOW_CONSUME_LUA,
                    1,
                    key,
                    str(now),
                    str(cutoff),
                    str(int(limit)),
                    str(win),
                    member,
                )
                if isinstance(res, list | tuple) and len(res) >= 3:
                    return bool(int(res[0])), max(0, int(res[1])), max(0, int(res[2]))
            except Exception:
                pass

        with self._mem_lock:
            zset = self._mem_zsets.setdefault(key, {})
            expired = [m for m, ts in zset.items() if ts <= cutoff]
            for m in expired:
                zset.pop(m, None)
            count_i = len(zset)
            if count_i < limit:
                zset[member] = now
                return True, max(0, limit - (count_i + 1)), 0
            oldest_score = min(zset.values()) if zset else now
            retry = max(1, min(win, math.ceil((oldest_score + win) - now)))
            return False, 0, retry

    def clear_sliding_window(self, key: str) -> None:
        self.delete_key(key)

    # --- Quota Peek & Dual-Window Consume ---
    def get_quota_usage(self, bucket_key: str) -> tuple[int, int]:
        """Return `(used_count, ttl_seconds)` for a `consume_quota` bucket without mutating it."""
        if self._sync_client is not None:
            try:
                pipe = self._sync_client.pipeline()
                pipe.get(bucket_key)
                pipe.ttl(bucket_key)
                raw, ttl = pipe.execute()
                used = int(raw) if raw is not None else 0
                ttl_i = max(0, int(ttl)) if ttl is not None and int(ttl) > 0 else 0
                return used, ttl_i
            except Exception:
                pass

        now = time.time()
        with self._mem_lock:
            entry = self._mem_quotas.get(bucket_key)
            if not entry or now >= entry[0]:
                return 0, 0
            return entry[1], max(1, int(entry[0] - now))

    def consume_dual_quota(
        self,
        hour_key: str,
        hour_limit: int,
        day_key: str,
        day_limit: int,
        *,
        hour_window: int = 3600,
        day_window: int = 86400,
        units: int = 1,
    ) -> tuple[bool, int, int, str]:
        """Atomically check & consume `units` across hour + day buckets without burning one if the other rejects."""
        cost = max(0, int(units))
        if cost == 0:
            h_used, h_ttl = self.get_quota_usage(hour_key)
            d_used, d_ttl = self.get_quota_usage(day_key)
            rem = min(max(0, hour_limit - h_used), max(0, day_limit - d_used))
            rst = min(h_ttl or hour_window, d_ttl or day_window)
            return True, rem, max(1, rst), ""
        if hour_limit <= 0:
            return False, 0, max(1, hour_window), "hour"
        if day_limit <= 0:
            return False, 0, max(1, day_window), "day"

        h_win = max(1, int(hour_window))
        d_win = max(1, int(day_window))
        if self._sync_client is not None:
            try:
                res = self._sync_client.eval(
                    _DUAL_QUOTA_CONSUME_LUA,
                    2,
                    hour_key,
                    day_key,
                    str(int(hour_limit)),
                    str(int(day_limit)),
                    str(h_win),
                    str(d_win),
                    str(cost),
                )
                if isinstance(res, list | tuple) and len(res) >= 6:
                    allowed = bool(int(res[0]))
                    raw_win = res[1]
                    exceeded = raw_win.decode("utf-8") if isinstance(raw_win, bytes) else str(raw_win or "")
                    h_cnt, h_ttl, d_cnt, d_ttl = int(res[2]), int(res[3]), int(res[4]), int(res[5])
                    if not allowed:
                        rst = max(1, h_ttl if exceeded == "hour" else d_ttl)
                        return False, 0, rst, exceeded or "hour"
                    rem = min(max(0, hour_limit - h_cnt), max(0, day_limit - d_cnt))
                    return True, rem, max(1, min(h_ttl, d_ttl)), ""
            except Exception:
                pass

        now = time.time()
        with self._mem_lock:
            h_exp, h_cnt = self._mem_quotas.get(hour_key, (0.0, 0))
            if now >= h_exp:
                h_exp = now + hour_window
                h_cnt = 0
            d_exp, d_cnt = self._mem_quotas.get(day_key, (0.0, 0))
            if now >= d_exp:
                d_exp = now + day_window
                d_cnt = 0

            if h_cnt + cost > hour_limit:
                self._mem_quotas[hour_key] = (h_exp, h_cnt)
                return False, 0, max(1, int(h_exp - now)), "hour"
            if d_cnt + cost > day_limit:
                self._mem_quotas[day_key] = (d_exp, d_cnt)
                return False, 0, max(1, int(d_exp - now)), "day"

            h_cnt += cost
            d_cnt += cost
            self._mem_quotas[hour_key] = (h_exp, h_cnt)
            self._mem_quotas[day_key] = (d_exp, d_cnt)
            rem = min(max(0, hour_limit - h_cnt), max(0, day_limit - d_cnt))
            reset_s = max(1, min(int(h_exp - now), int(d_exp - now)))
            return True, rem, reset_s, ""

    def refund_dual_quota(self, hour_key: str, day_key: str, *, units: int = 1) -> None:
        """Best-effort refund of previously reserved `units` across hour + day buckets."""
        amt = max(0, int(units))
        if amt <= 0:
            return
        if self._sync_client is not None:
            try:
                self._sync_client.eval(_DUAL_QUOTA_REFUND_LUA, 2, hour_key, day_key, str(amt))
                return
            except Exception:
                pass
        now = time.time()
        with self._mem_lock:
            for k in (hour_key, day_key):
                entry = self._mem_quotas.get(k)
                if entry and now < entry[0]:
                    self._mem_quotas[k] = (entry[0], max(0, entry[1] - amt))

    def record_ai_budget_spend(
        self,
        day_iso: str,
        *,
        cost_cny: float,
        total_tokens: int,
    ) -> tuple[float, int]:
        """Atomically increment daily sitewide AI spend (milli-CNY) and token counter."""
        cost_milli = max(0, int(round(max(0.0, float(cost_cny)) * 1000.0)))
        toks = max(0, int(total_tokens))
        c_key = ai_budget_cost_day_key(day_iso)
        t_key = ai_budget_tokens_day_key(day_iso)
        ttl_s = 172800

        if self._sync_client is not None:
            try:
                pipe = self._sync_client.pipeline()
                if cost_milli > 0:
                    pipe.incrby(c_key, cost_milli)
                    pipe.expire(c_key, ttl_s)
                else:
                    pipe.get(c_key)
                if toks > 0:
                    pipe.incrby(t_key, toks)
                    pipe.expire(t_key, ttl_s)
                else:
                    pipe.get(t_key)
                res = pipe.execute()
                cur_milli = int(res[0] or 0)
                cur_toks = int(res[2] if cost_milli > 0 else res[1] or 0)
                return round(cur_milli / 1000.0, 4), cur_toks
            except Exception:
                pass

        now = time.time()
        with self._mem_lock:
            c_exp, c_val = self._mem_quotas.get(c_key, (0.0, 0))
            if now >= c_exp:
                c_exp, c_val = now + ttl_s, 0
            c_val += cost_milli
            self._mem_quotas[c_key] = (c_exp, c_val)

            t_exp, t_val = self._mem_quotas.get(t_key, (0.0, 0))
            if now >= t_exp:
                t_exp, t_val = now + ttl_s, 0
            t_val += toks
            self._mem_quotas[t_key] = (t_exp, t_val)
            return round(c_val / 1000.0, 4), int(t_val)

    def get_ai_budget_spend(self, day_iso: str) -> tuple[float, int]:
        """Return `(spent_cny, spent_tokens)` for UTC `day_iso`."""
        c_key = ai_budget_cost_day_key(day_iso)
        t_key = ai_budget_tokens_day_key(day_iso)
        if self._sync_client is not None:
            try:
                c_raw, t_raw = self._sync_client.mget(c_key, t_key)
                return round((int(c_raw or 0)) / 1000.0, 4), int(t_raw or 0)
            except Exception:
                pass
        now = time.time()
        with self._mem_lock:
            c_entry = self._mem_quotas.get(c_key)
            t_entry = self._mem_quotas.get(t_key)
            c_val = c_entry[1] if (c_entry and now < c_entry[0]) else 0
            t_val = t_entry[1] if (t_entry and now < t_entry[0]) else 0
            return round(c_val / 1000.0, 4), int(t_val)

    # --- Auth Cache, Revoked Session Blacklist, Entitlement Cache & Control Pub/Sub ---
    def get_auth_cache(self, user_id: str) -> dict[str, Any] | None:
        data = self.get_json(user_auth_cache_key(user_id))
        return data if isinstance(data, dict) else None

    def set_auth_cache(self, user_id: str, payload: dict[str, Any], *, ttl_seconds: float = 60.0) -> None:
        self.set_json(user_auth_cache_key(user_id), payload, ttl_seconds=ttl_seconds)

    def invalidate_auth_cache(self, user_id: str) -> None:
        self.delete_key(user_auth_cache_key(user_id))

    def revoke_session_id(self, session_id: str, *, ttl_seconds: int = 3600) -> None:
        sid = session_id.strip()
        if not sid:
            return
        self.set_json(revoked_sid_key(sid), {"revoked": True}, ttl_seconds=float(max(60, ttl_seconds)))

    def is_session_revoked(self, session_id: str) -> bool:
        sid = session_id.strip()
        if not sid:
            return False
        return self.get_json(revoked_sid_key(sid)) is not None

    def set_session_token_version(
        self, session_id: str, token_version: int, *, ttl_seconds: int = 86400 * 30
    ) -> None:
        sid = session_id.strip()
        if not sid or token_version < 1:
            return
        self.set_json(
            session_token_version_key(sid),
            {"ver": int(token_version)},
            ttl_seconds=float(max(60, ttl_seconds)),
        )

    def get_session_token_version(self, session_id: str) -> int | None:
        sid = session_id.strip()
        if not sid:
            return None
        data = self.get_json(session_token_version_key(sid))
        if isinstance(data, dict):
            raw_ver = data.get("ver")
            if isinstance(raw_ver, int) and not isinstance(raw_ver, bool) and raw_ver >= 1:
                return int(raw_ver)
        return None

    def get_entitlement_cache(self, user_id: str) -> dict[str, Any] | None:
        data = self.get_json(entitlement_cache_key(user_id))
        return data if isinstance(data, dict) else None

    def set_entitlement_cache(self, user_id: str, payload: dict[str, Any], *, ttl_seconds: float = 60.0) -> None:
        self.set_json(entitlement_cache_key(user_id), payload, ttl_seconds=ttl_seconds)

    def invalidate_entitlement_cache(self, user_id: str) -> None:
        self.delete_key(entitlement_cache_key(user_id))

    def publish_force_logout(
        self,
        user_id: str,
        *,
        session_id: str | None = None,
        reason: str = "会话已失效，请重新登录",
    ) -> int:
        return self.publish_event(
            {
                "type": "force_logout",
                "user_id": user_id,
                "session_id": session_id,
                "reason": reason,
            },
            channel=CONTROL_EVENTS_CHANNEL,
        )
