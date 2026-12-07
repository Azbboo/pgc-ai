"""Online presence tracking via Redis ZSET + throttled write-back to `users.last_active_at`."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from app.config import Settings
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient

logger = logging.getLogger("pgc_ai.presence")

ONLINE_WINDOW_SECONDS = 300
PRESENCE_TOUCH_THROTTLE_SECONDS = 60
DB_LAST_ACTIVE_THROTTLE_SECONDS = 300


def _db_sync_throttle_key(user_id: str) -> str:
    return f"pgc:presence:db_sync:{user_id}"


def record_user_activity(
    db: DuckDBClient | None,
    user_id: str,
    *,
    rt: RedisRuntime | None = None,
    settings: Settings | None = None,
    force: bool = False,
) -> None:
    """Update `pgc:presence:online` (60s throttle) and `users.last_active_at` (5-min throttle)."""
    uid = (user_id or "").strip()
    if not uid:
        return
    runtime = rt or get_redis_runtime(settings)
    try:
        runtime.touch_presence(
            uid,
            throttle_seconds=0 if force else PRESENCE_TOUCH_THROTTLE_SECONDS,
        )
    except Exception as exc:
        logger.warning("Failed to touch Redis presence for %s: %s", uid, exc)

    if db is None:
        return
    try:
        acquired = runtime.acquire_throttle_slot(
            _db_sync_throttle_key(uid),
            ttl_seconds=DB_LAST_ACTIVE_THROTTLE_SECONDS,
        )
        if force or acquired:
            now = datetime.now(UTC).replace(tzinfo=None)
            db.execute("UPDATE users SET last_active_at = ? WHERE user_id = ?", [now, uid])
    except Exception as exc:
        logger.warning("Failed to update users.last_active_at for %s: %s", uid, exc)


def clear_user_presence(
    user_id: str,
    *,
    rt: RedisRuntime | None = None,
    settings: Settings | None = None,
) -> None:
    uid = (user_id or "").strip()
    if not uid:
        return
    runtime = rt or get_redis_runtime(settings)
    try:
        runtime.remove_presence(uid)
        runtime.delete_key(_db_sync_throttle_key(uid))
    except Exception as exc:
        logger.warning("Failed to clear presence for %s: %s", uid, exc)


def get_online_user_ids(
    *,
    within_seconds: int = ONLINE_WINDOW_SECONDS,
    rt: RedisRuntime | None = None,
    settings: Settings | None = None,
) -> set[str]:
    runtime = rt or get_redis_runtime(settings)
    return set(runtime.list_online_user_ids(within_seconds=within_seconds))


def get_online_count(
    *,
    within_seconds: int = ONLINE_WINDOW_SECONDS,
    rt: RedisRuntime | None = None,
    settings: Settings | None = None,
) -> int:
    runtime = rt or get_redis_runtime(settings)
    return runtime.count_online_users(within_seconds=within_seconds)
