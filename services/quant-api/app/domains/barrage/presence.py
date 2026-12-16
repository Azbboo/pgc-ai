"""One 60-second lease per socket, including separate tabs and guest connections."""

from time import time

from redis.exceptions import RedisError

from app.infra.redis_client import RedisRuntime
from app.infra.redis_keys import BARRAGE_ONLINE_KEY

LEASE_SECONDS = 60


def online_count(rt: RedisRuntime, connection: str = "", *, remove: bool = False) -> int:
    now = time()
    key = BARRAGE_ONLINE_KEY
    if rt._sync_client is not None:
        try:
            with rt._sync_client.pipeline() as pipe:
                pipe.zremrangebyscore(key, "-inf", now - LEASE_SECONDS)
                if remove:
                    pipe.zrem(key, connection)
                elif connection:
                    pipe.zadd(key, {connection: now})
                    pipe.expire(key, LEASE_SECONDS)
                pipe.zcard(key)
                return int(pipe.execute()[-1])
        except RedisError:
            pass
    with rt._mem_lock:
        online = rt._mem_zsets.setdefault(key, {})
        for member in [k for k, t in online.items() if t <= now - LEASE_SECONDS]:
            del online[member]
        if remove:
            online.pop(connection, None)
        elif connection:
            online[connection] = now
        return len(online)
