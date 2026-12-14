"""A single atomic receipt per run, sharing the interactive hour and day counters."""

import json
import time
from typing import Literal

from app.infra.redis_client import RedisRuntime
from app.infra.redis_keys import llm_day_quota_key, llm_hour_quota_key

# Redis 7 PEXPIRETIME reads the stored window ID without sampling the clock.
# A new window after expiry always has a later absolute expiry. Interactive
# consumers share these counters, so a separate side key could go stale.
# The receipt survives both counters, including a cancel that wins the race before reserve.
WINDOWS = (3600, 86400)
RECEIPT_TTL = 172800
_SCRIPT = """
local old=redis.call('GET', KEYS[3])
local operation=ARGV[1]
local cost=tonumber(ARGV[2])
if operation=='release' then
  if old and old~='released' then
    local entry=cjson.decode(old)
    for i=1,2 do
      local expiry=redis.call('PEXPIRETIME',KEYS[i])
      if expiry>0 and expiry==entry[i] then
        local used=tonumber(redis.call('GET',KEYS[i]) or '0')
        redis.call('DECRBY',KEYS[i],math.min(entry[3],used))
      end
    end
  end
  redis.call('SET',KEYS[3],'released','EX',ARGV[7])
  return 'released'
end
if old then
  if old=='released' then return 'released' end
  return 'held'
end
for i=1,2 do
  if tonumber(redis.call('GET',KEYS[i]) or '0')+cost>tonumber(ARGV[2+i]) then
    if i==1 then return 'hour' else return 'day' end
  end
end
local receipt={0,0,cost}
for i=1,2 do
  redis.call('INCRBY',KEYS[i],cost)
  if redis.call('PEXPIRETIME',KEYS[i])<0 then
    redis.call('EXPIRE',KEYS[i],ARGV[4+i])
  end
  receipt[i]=redis.call('PEXPIRETIME',KEYS[i])
end
redis.call('SET',KEYS[3],cjson.encode(receipt),'EX',ARGV[7])
return 'held'
"""


def adjust(
    rt: RedisRuntime,
    owner: str,
    attempt: str,
    action: Literal["hold", "release"],
    cost: int,
    hour: int = 0,
    day: int = 0,
) -> str:
    if cost <= 0:
        return "held" if action == "hold" else "released"
    counters = (llm_hour_quota_key(owner), llm_day_quota_key(owner))
    receipt = "pgc:quota:research:" + owner + ":" + attempt
    if rt.redis_url:
        # A configured shared deployment cannot safely fall back to a process-local counter.
        if not rt._sync_client:
            return "unavailable"
        try:
            result = rt._sync_client.eval(
                _SCRIPT, 3, *counters, receipt, action, cost, hour, day, *WINDOWS, RECEIPT_TTL
            )
            return str(result)
        except Exception:
            return "unavailable"
    now = time.time()
    with rt._mem_lock:
        old = rt._mem_cache.get(receipt)
        saved = old[1] if old and old[0] > now else None
        buckets = [rt._mem_quotas.get(k, (0.0, 0)) for k in counters]
        if action == "release":
            if saved and saved != "released":
                entry = json.loads(saved)
                for i, (expiry, used) in enumerate(buckets):
                    if expiry == entry[i] and expiry > now:
                        rt._mem_quotas[counters[i]] = (expiry, max(0, used - entry[2]))
            rt._mem_cache[receipt] = (now + RECEIPT_TTL, "released")
            return "released"
        if saved:
            return "released" if saved == "released" else "held"
        for i, (expiry, used) in enumerate(buckets):
            if expiry <= now:
                expiry, used = now + WINDOWS[i], 0
            if used + cost > (hour, day)[i]:
                return ("hour", "day")[i]
            buckets[i] = (expiry, used + cost)
        for key, bucket in zip(counters, buckets, strict=True):
            rt._mem_quotas[key] = bucket
        rt._mem_cache[receipt] = (now + RECEIPT_TTL, json.dumps([buckets[0][0], buckets[1][0], cost]))
        return "held"
