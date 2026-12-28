"""Hot-list cooldown. Redis compares the exact prior value, never a rendered Lua float."""

import json
import threading
from typing import Any

from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

_UNAVAILABLE = (ConnectionError, TimeoutError, RedisConnectionError, RedisTimeoutError)
_HOT_CLAIM_LUA = """
local state = redis.call('GET', KEYS[1])
if not state then return {'ok', '0', '0'} end
local row = cjson.decode(state)
local streak = tostring(row.streak or 0)
if tonumber(row.cooldown_until or 0) > tonumber(ARGV[1]) then
    return {'cooling', streak, state}
end
if redis.call('SET', KEYS[2], ARGV[2], 'NX', 'EX', tonumber(ARGV[3])) then
    return {'probe', streak, state}
end
return {'busy', streak, state}
"""
_HOT_COMMIT_LUA = """
local probing = ARGV[6] == '1'
if probing and redis.call('GET', KEYS[2]) ~= ARGV[2] then return 0 end
local actual = redis.call('GET', KEYS[1]) or '0'
if probing then redis.call('DEL', KEYS[2]) end
if actual ~= ARGV[3] then return 0 end
if ARGV[1] == 'ok' then
    redis.call('DEL', KEYS[1])
else
    redis.call('SET', KEYS[1], ARGV[4], 'EX', tonumber(ARGV[5]))
end
return 1
"""
_LOCAL_HOT_LOCK = threading.RLock()
_LOCAL_HOT_STATE: dict[str, tuple[float, str]] = {}
# Remember the local version at claim time. A failed Redis commit may establish
# backoff only if this process hasn't since taken ownership or changed state.
_SHARED_PROBES = {}
_LIMIT = 128


def reset_hotstock_local_cooldowns() -> None:
    with _LOCAL_HOT_LOCK:
        _LOCAL_HOT_STATE.clear()
        _SHARED_PROBES.clear()


def _hot_keys(kind: str, historical: bool, td_compact: str) -> tuple[str, str]:
    base = f"pgc:meoz:cool:hotstock:{'hist' if historical else 'live'}:{kind}:{td_compact}"
    return base, f"{base}:probe"


def _put(store, key, expiry, data):
    if (store is _LOCAL_HOT_STATE or store is _SHARED_PROBES) and len(store) >= _LIMIT and key not in store:
        store.pop(min(store, key=lambda k: store[k][0]))
    store[key] = (expiry, data)


def _current(store, key, now):
    if key in store and store[key][0] <= now:
        store.pop(key)
    return store.get(key, (0, None))[1]


def _mem_claim(store, lock, sk, pk, now, tok, pttl):
    with lock:
        raw = _current(store, sk, now)
        if not raw:
            return "ok", 0, 0
        state = json.loads(raw)
        streak = state["streak"]
        version = state["updated_at"]
        if state["cooldown_until"] > now:
            return "cooling", streak, version
        if _current(store, pk, now):
            return "busy", streak, version
        _put(store, pk, now + pttl, tok)
        return "probe", streak, version


def _claim_hotstock(rt: Any, sk: str, pk: str, now: float, tok: str, pttl: int = 30):
    if not (rt.is_redis_enabled or rt.redis_url):
        return (*_mem_claim(rt._mem_cache, rt._mem_lock, sk, pk, now, tok, pttl), True)
    try:
        action, streak, version = rt.eval_shared(_HOT_CLAIM_LUA, (sk, pk), (str(now), tok, str(pttl)))
    except _UNAVAILABLE:
        with _LOCAL_HOT_LOCK:
            claim = _mem_claim(_LOCAL_HOT_STATE, _LOCAL_HOT_LOCK, sk, pk, now, tok, pttl)
            if claim[0] in ("ok", "probe"):
                _SHARED_PROBES.pop(pk, None)
            return (*claim, False)
    if action == "probe":
        with _LOCAL_HOT_LOCK:
            _put(_SHARED_PROBES, pk, now + pttl, (tok, _LOCAL_HOT_STATE.get(sk)))
    return action, int(streak), version, True


def _commit_hotstock(
    rt, sk, pk, *, ok, tok, exp_upd, is_probe, shared, next_streak=0, cooldown_s=0, now=0.0
) -> bool:
    ttl = max(7200, cooldown_s * 2)
    raw = (
        ""
        if ok
        else json.dumps(
            dict(version=tok, streak=next_streak, cooldown_until=now + cooldown_s, updated_at=now)
        )
    )
    external = bool(rt.is_redis_enabled or rt.redis_url)
    if shared and external:
        try:
            result = rt.eval_shared(
                _HOT_COMMIT_LUA,
                (sk, pk),
                ("ok" if ok else "fail", tok, str(exp_upd), raw, str(ttl), "1" if is_probe else "0"),
            )
        except _UNAVAILABLE:
            if ok:
                return False
            with _LOCAL_HOT_LOCK:
                if is_probe:
                    snapshot = _current(_SHARED_PROBES, pk, now)
                    if snapshot != (tok, _LOCAL_HOT_STATE.get(sk)):
                        return False
                    _SHARED_PROBES.pop(pk)
                local = _current(_LOCAL_HOT_STATE, sk, now)
                if _current(_LOCAL_HOT_STATE, pk, now):
                    return False
                if local and (not is_probe or json.loads(local)["cooldown_until"] > now):
                    return False
                _put(_LOCAL_HOT_STATE, sk, now + ttl, raw)
                return True
        with _LOCAL_HOT_LOCK:
            if _SHARED_PROBES.get(pk, (0, (None,)))[1][0] == tok:
                _SHARED_PROBES.pop(pk)
        return result == 1
    store, lock = (rt._mem_cache, rt._mem_lock) if shared else (_LOCAL_HOT_STATE, _LOCAL_HOT_LOCK)
    with lock:
        if is_probe:
            if _current(store, pk, now) != tok:
                return False
            store.pop(pk)
        state = _current(store, sk, now)
        if (json.loads(state)["updated_at"] if state else 0) != exp_upd:
            return False
        if ok:
            store.pop(sk, None)
        else:
            _put(store, sk, now + ttl, raw)
        return True


# The permission pause spans every kind and trading day. Republish an absolute
# deadline after failover, never another six hours for simply observing a pause.
_CAP_MS = 6 * 3600 * 1000
_CAP_LUA = """
local now = tonumber(ARGV[1])
local deadline = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local shared = redis.call('GET', KEYS[1])
local existing = 0
if shared then
    local row = cjson.decode(shared)
    if row.blocked then
        existing = tonumber(row.until_ms) or (now + redis.call('PTTL', KEYS[1]))
    end
end
deadline = math.min(now + limit, math.max(existing, deadline))
if deadline > now and (deadline > existing or existing > now + limit) then
    redis.call('SET', KEYS[1], cjson.encode({blocked=true,until_ms=deadline}), 'PX', deadline-now)
end
return deadline
"""


def permission_paused(rt, key, now, *, denied=False):
    """Keep one local deadline per runtime even when Redis comes back empty."""
    stamp = int(now * 1000)
    with rt._mem_lock:
        expiry, _ = rt._mem_cache.get(key, (0, None))
        deadline = min(stamp + _CAP_MS, round(expiry * 1000))
        if denied:
            deadline = stamp + _CAP_MS
    if rt.is_redis_enabled:
        try:
            deadline = int(rt.eval_shared(_CAP_LUA, (key,), (stamp, deadline, _CAP_MS)))
        except _UNAVAILABLE:
            pass
    with rt._mem_lock:
        current = rt._mem_cache.get(key, (0, None))[0]
        deadline = min(stamp + _CAP_MS, max(deadline, round(current * 1000)))
        if deadline <= stamp:
            rt._mem_cache.pop(key, None)
            return False
        rt._mem_cache[key] = (deadline / 1000, json.dumps({"blocked": True, "until_ms": deadline}))
        return True
