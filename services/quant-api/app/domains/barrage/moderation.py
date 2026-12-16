"""Plain text policy and atomic, per-member sliding limits."""

import re
import unicodedata
from hashlib import sha256
from time import time

from fastapi import HTTPException
from redis.exceptions import RedisError

from app.infra.redis_client import RedisRuntime
from app.infra.redis_keys import barrage_cooldown_key, barrage_dup_key, barrage_minute_rate_key

_CONTROLS = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
_LINK = re.compile(
    r"https?://|www\.|[a-z0-9-]+\.(?:com|cn|net|org|io|co|me|cc|app|top|vip|biz|info|xyz|club|"
    r"link|site|online|shop|tv|hk|us|ai|pro|ly|gg|tech|dev|ru|uk|de|jp|tw|中国)(?![a-z0-9])",
    re.I,
)
_PROMO = re.compile(
    r"加(?:我|个|下)?(?:微|[vw]|群|q)|微[信芯]|企微|薇信|(?<![a-z0-9$])[vw]x(?:[:号]|[a-z0-9_]|$)|"
    r"(?<![a-z0-9$])(?:qq|扣扣)(?:[:群号]|[0-9]|$)|带单|领牛股|进群|入群",
    re.I,
)
_LIMITS = {
    1: "发言太快，请 3 秒后再试",
    2: "本分钟发言已达上限，请稍后再试",
    3: "请勿短时间重复刷屏",
}


def clean_text(content: str) -> str:
    # Keep a word boundary between adjacent stock codes pasted from separate lines.
    content = re.sub(r"[\t-\r]+", " ", content)
    return " ".join(_CONTROLS.sub("", content).split())


def moderate_content(content: str) -> str:
    text = clean_text(content)
    if not 1 <= len(text) <= 60:
        raise HTTPException(422, "弹幕内容请控制在 1 至 60 字")
    normalized = unicodedata.normalize("NFKC", text)
    compact = re.sub(r"\s+", "", normalized)
    if _LINK.search(compact):
        raise HTTPException(422, "弹幕中请勿发布外部链接")
    if re.search(r"1[3-9]\d{9}", normalized) or _PROMO.search(compact):
        raise HTTPException(422, "弹幕中请勿发布联系方式或引流信息")
    return text


def anonymous_label(user_id: str, day_iso: str) -> str:
    digest = sha256(f"{user_id}:{day_iso}".encode()).hexdigest()
    return f"匿名交易员#{10 + int(digest, 16) % 90}"


# The server clock is shared by all API replicas. Rejected sends spend no quota.
_ADMIT = """
local cd, rate, dup = KEYS[1], KEYS[2], KEYS[3]
local t = redis.call('TIME')
local now = t[1]*1000 + math.floor(t[2]/1000)
redis.call('ZREMRANGEBYSCORE', rate, '-inf', now - 60000)
redis.call('ZREMRANGEBYSCORE', dup, '-inf', now - 30000)
if redis.call('EXISTS', cd) == 1 then return 1 end
if redis.call('ZCARD', rate) >= 12 then return 2 end
if redis.call('ZSCORE', dup, ARGV[1]) then return 3 end
redis.call('SET', cd, '1', 'EX', 3)
redis.call('ZADD', rate, now, tostring(now))
redis.call('EXPIRE', rate, 60)
redis.call('ZADD', dup, now, ARGV[1])
redis.call('EXPIRE', dup, 30)
return 0
"""


def _local_admit(rt: RedisRuntime, rate: str, dup: str, digest: str) -> int:
    with rt._mem_lock:
        now = time()
        hits = rt._mem_zsets.setdefault(rate, {})
        recent = rt._mem_zsets.setdefault(dup, {})
        for bucket, window in ((hits, 60), (recent, 30)):
            for key in list(bucket):
                if bucket[key] <= now - window:
                    del bucket[key]
        if hits and max(hits.values()) > now - 3:
            return 1
        if len(hits) >= 12:
            return 2
        if digest in recent:
            return 3
        hits[str(now)] = recent[digest] = now
        return 0


def enforce_rate_limit(rt: RedisRuntime, user_id: str, content: str) -> None:
    rate, dup = barrage_minute_rate_key(user_id), barrage_dup_key(user_id)
    digest = sha256(content.encode()).hexdigest()
    if rt._sync_client is not None:
        try:
            result = int(rt._sync_client.eval(_ADMIT, 3, barrage_cooldown_key(user_id), rate, dup, digest))
        except RedisError:
            result = _local_admit(rt, rate, dup, digest)
    else:
        result = _local_admit(rt, rate, dup, digest)
    if result:
        raise HTTPException(429, _LIMITS[result])
