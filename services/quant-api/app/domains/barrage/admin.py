"""Administrator-only operations. User identities stay inside the moderation boundary."""

from datetime import timedelta
from typing import Any

from fastapi import HTTPException

from app.auth.security import AuthUser
from app.domains.admin.settings_store import (
    barrage_enabled,
    barrage_strategy_signals_enabled,
    set_barrage_enabled,
    set_barrage_strategy_signals_enabled,
)
from app.domains.audit.logger import write_audit_log
from app.domains.barrage.moderation import clean_text
from app.domains.barrage.schemas import (
    BarrageActionResponse,
    BarrageMuteItem,
    BarrageMuteRequest,
    BarrageSettingsResponse,
)
from app.domains.barrage.service import timestamp, utc_now
from app.domains.barrage.strategy_signals import STRATEGY_SIGNAL_USER_ID
from app.infra.redis_client import RedisRuntime
from app.infra.redis_keys import BARRAGE_EVENTS_CHANNEL
from app.storage.duckdb_client import DuckDBClient


def _audit(
    db: DuckDBClient,
    actor: AuthUser,
    action: str,
    resource: str,
    target: str | None = None,
    **detail: Any,
) -> None:
    write_audit_log(
        db,
        category="admin_action",
        action=action,
        actor_user_id=actor.user_id,
        actor_username=actor.username,
        resource_type="barrage",
        resource_id=resource,
        target_user_id=target,
        detail=detail,
    )


def delete_barrage_message(
    db: DuckDBClient,
    rt: RedisRuntime,
    message_id: str,
    actor: AuthUser,
) -> BarrageActionResponse:
    with db.oltp_transaction() as tx:
        row = tx.execute_returning_one(
            """UPDATE barrage_messages SET is_deleted = TRUE, deleted_by = ?
               WHERE message_id = ? AND is_deleted = FALSE RETURNING channel, user_id""",
            [actor.user_id, message_id],
        )
        if not row:
            raise HTTPException(404, "弹幕不存在或已撤回")
        _audit(tx, actor, "barrage_delete", message_id, row["user_id"])
    rt.publish_event(
        {"type": "barrage_delete", "message_id": message_id, "channel": row["channel"]},
        channel=BARRAGE_EVENTS_CHANNEL,
    )
    return BarrageActionResponse(ok=True)


def _mute_item(row: dict[str, Any]) -> BarrageMuteItem:
    return BarrageMuteItem.model_validate(
        {
            **row,
            "created_at": timestamp(row["created_at"]),
            "muted_until": timestamp(row["muted_until"]) if row["muted_until"] else None,
        }
    )


def list_barrage_mutes(db: DuckDBClient) -> list[BarrageMuteItem]:
    rows = db.fetchall_dicts(
        """SELECT m.*, u.username, u.display_name FROM barrage_mutes m JOIN users u ON u.user_id = m.user_id
           WHERE m.muted_until IS NULL OR m.muted_until > ? ORDER BY m.created_at DESC""",
        [utc_now()],
    )
    return [_mute_item(row) for row in rows]


def mute_barrage_user(
    db: DuckDBClient,
    rt: RedisRuntime,
    body: BarrageMuteRequest,
    actor: AuthUser,
) -> BarrageMuteItem:
    if bool(body.user_id) == bool(body.message_id):
        raise HTTPException(422, "请选择一条弹幕或一个账户")
    with db.oltp_transaction() as tx:
        uid = body.user_id
        if body.message_id:
            uid = tx.fetch_scalar(
                "SELECT user_id FROM barrage_messages WHERE message_id = ?", [body.message_id]
            )
            if not uid:
                raise HTTPException(404, "弹幕不存在")
        if uid == STRATEGY_SIGNAL_USER_ID:
            raise HTTPException(400, "系统策略播报不可禁言，可在设置中关闭策略出股弹幕")
        lock = " FOR UPDATE" if hasattr(tx, "oltp") else ""
        target = tx.fetchone_dict(
            "SELECT user_id, username, display_name, role FROM users WHERE user_id = ?" + lock, [uid]
        )
        if not target:
            raise HTTPException(404, "账户不存在")
        if uid == actor.user_id or target["role"] == "admin":
            raise HTTPException(403, "不可禁言自己或其他管理员")
        now = utc_now()
        delta = {"10m": timedelta(minutes=10), "24h": timedelta(hours=24)}.get(body.duration)
        until = now + delta if delta else None
        reason = clean_text(body.reason)
        tx.execute(
            """INSERT OR REPLACE INTO barrage_mutes (user_id, muted_until, reason, muted_by, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            [uid, until, reason, actor.user_id, now],
        )
        _audit(tx, actor, "barrage_mute", body.message_id or uid, uid, duration=body.duration, reason=reason)
    return _mute_item(
        {
            **target,
            "muted_until": until,
            "reason": reason,
            "muted_by": actor.user_id,
            "created_at": now,
        }
    )


def unmute_barrage_user(db: DuckDBClient, user_id: str, actor: AuthUser) -> BarrageActionResponse:
    with db.oltp_transaction() as tx:
        if not tx.execute_returning_one(
            "DELETE FROM barrage_mutes WHERE user_id = ? RETURNING user_id", [user_id]
        ):
            raise HTTPException(404, "未找到禁言记录")
        _audit(tx, actor, "barrage_unmute", user_id, user_id)
    return BarrageActionResponse(ok=True)


def update_barrage_settings(
    db: DuckDBClient,
    rt: RedisRuntime,
    *,
    enabled: bool | None = None,
    strategy_signals_enabled: bool | None = None,
    actor: AuthUser,
) -> BarrageSettingsResponse:
    changes = {}
    with db.oltp_transaction() as tx:
        if enabled is not None:
            changes["enabled"] = set_barrage_enabled(tx, enabled, updated_by=actor.user_id)
        if strategy_signals_enabled is not None:
            changes["strategy_signals_enabled"] = set_barrage_strategy_signals_enabled(
                tx, strategy_signals_enabled, updated_by=actor.user_id
            )
        resource = f"barrage_{next(iter(changes))}" if len(changes) == 1 else "barrage"
        _audit(tx, actor, "barrage_config", resource, **changes)
        current = BarrageSettingsResponse(
            enabled=barrage_enabled(tx), strategy_signals_enabled=barrage_strategy_signals_enabled(tx)
        )
    rt.publish_event({"type": "barrage_config", **current.model_dump()}, channel=BARRAGE_EVENTS_CHANNEL)
    return current
