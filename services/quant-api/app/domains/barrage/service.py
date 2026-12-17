"""Read and publish the shared feed. Only a connection can determine its own is_self flag."""

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.auth.security import AuthUser
from app.domains.admin.settings_store import barrage_enabled, barrage_strategy_signals_enabled
from app.domains.barrage.mentions import (
    compute_hot_symbols,
    hydrate_pct_chg,
    normalize_symbol,
    read_mentions,
    resolve_mentions,
)
from app.domains.barrage.moderation import anonymous_label, clean_text, enforce_rate_limit, moderate_content
from app.domains.barrage.presence import online_count
from app.domains.barrage.schemas import (
    BarrageFeedResponse,
    BarrageMessageItem,
    BarragePostRequest,
    BarrageReactResponse,
    Channel,
    SourceFilter,
)
from app.infra.redis_client import RedisRuntime
from app.infra.redis_keys import BARRAGE_EVENTS_CHANNEL
from app.storage.duckdb_client import DuckDBClient

_LOCAL = ZoneInfo("Asia/Shanghai")


def utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def timestamp(value: datetime) -> str:
    return value.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")


def _mute(db: DuckDBClient, uid: str, now: datetime) -> tuple[str | None, str]:
    row = (
        db.fetchone_dict(
            """SELECT muted_until, reason FROM barrage_mutes
           WHERE user_id = ? AND (muted_until IS NULL OR muted_until > ?)""",
            [uid, now],
        )
        if uid
        else None
    )
    if not row:
        return None, ""
    until = row["muted_until"]
    return (timestamp(until) if until else None), row["reason"] or ("暂时禁言" if until else "永久禁言")


def _require_enabled(db: DuckDBClient) -> None:
    if not barrage_enabled(db):
        raise HTTPException(403, "全站弹幕当前已暂停")


def _anonymous_author(uid: str, created: datetime) -> str:
    day = created.replace(tzinfo=UTC).astimezone(_LOCAL).date().isoformat()
    return anonymous_label(uid, day)


def _display_label(user: AuthUser) -> str:
    label = clean_text(user.display_name or user.username)
    # Check the whole name before truncating a potentially longer internal ID.
    if not label or (user.user_id and user.user_id.casefold() in label.casefold()):
        return "交易员"
    return label[:32]


def _public_item(row: dict[str, Any], viewer: str) -> BarrageMessageItem:
    # An anonymous row must remain private even if its stored display name is incorrect.
    signal = row["stance"] == "SIGNAL"
    anonymous = not signal and row["is_anonymous"]
    label = row["author_name"]
    if signal:
        label = label or "策略信号"
    elif anonymous:
        label = _anonymous_author(row["user_id"], row["created_at"])
    return BarrageMessageItem(
        message_id=row["message_id"],
        channel=row["channel"],
        author_label=label,
        is_anonymous=anonymous,
        is_self=not signal and bool(viewer) and viewer == row["user_id"],
        is_resonance=signal and (str(row["message_id"]).startswith("sig_r_") or label == "多策略共振"),
        content=row["content"],
        stance=row["stance"],
        symbol=row["symbol"],
        symbol_name=row["symbol_name"],
        symbol_market=row["symbol_market"],
        mentions=read_mentions(row),
        like_count=row["like_count"],
        liked_by_me=row["liked_by_me"],
        created_at=timestamp(row["created_at"]),
    )


def recent_barrage(
    db: DuckDBClient,
    rt: RedisRuntime,
    user: AuthUser | None,
    channel: Channel,
    symbol: str | None,
    limit: int,
    source: SourceFilter = "ALL",
) -> BarrageFeedResponse:
    uid = user.user_id if user else ""
    now = utc_now()
    until, reason = _mute(db, uid, now)
    where = "m.is_deleted = FALSE"
    params: list[Any] = []
    if channel != "ALL":
        where += " AND m.channel IN (?, 'ALL')"
        params.append(channel)
    # Count traders across the channel before applying source, stock or pagination filters.
    hot = db.fetchall_dicts(
        f"""SELECT m.mentions_json, m.stance, m.created_at FROM barrage_messages m
            WHERE {where} AND m.stance <> 'SIGNAL'
            AND m.created_at BETWEEN ? AND ? AND m.mentions_json <> '[]'""",
        [*params, now - timedelta(minutes=30), now],
    )
    if source == "SIGNAL":
        where += " AND m.stance = 'SIGNAL'"
    elif source == "TRADER":
        where += " AND m.stance <> 'SIGNAL'"
    if symbol and symbol.strip():
        key = normalize_symbol(symbol)
        # Match the exact symbol field, never a ticker prefix or a substring of a stock name.
        pattern = f'%"symbol":"{key}"%'
        if key.isdigit():
            where += """ AND (split_part(m.symbol, '.', 1) = ? OR
                       replace(m.mentions_json, ' ', '') LIKE ? OR replace(m.mentions_json, ' ', '') LIKE ?)"""
            params.extend([key, pattern, f'%"symbol":"{key}.%'])
        else:
            where += """ AND (m.symbol = ? OR replace(m.mentions_json, ' ', '') LIKE ?)"""
            params.extend([key, pattern])
    rows = db.fetchall_dicts(
        f"""SELECT m.message_id, m.channel, m.user_id, m.author_name, m.is_anonymous, m.content,
                   m.stance, m.symbol, m.symbol_name, m.symbol_market, m.mentions_json, m.like_count,
                   m.created_at, r.user_id IS NOT NULL AS liked_by_me FROM barrage_messages m
            LEFT JOIN barrage_reactions r ON r.message_id = m.message_id AND r.user_id = ?
            WHERE {where} ORDER BY m.created_at DESC, m.message_id DESC LIMIT ?""",
        [uid, *params, limit],
    )
    items = [_public_item(row, uid) for row in rows]
    hot_symbols = compute_hot_symbols(hot)
    mentions = [mention for item in items for mention in item.mentions]
    hydrate_pct_chg(db, rt, mentions + hot_symbols)
    return BarrageFeedResponse(
        enabled=barrage_enabled(db),
        strategy_signals_enabled=barrage_strategy_signals_enabled(db),
        channel=channel,
        online_count=online_count(rt),
        muted_until=until,
        mute_reason=reason,
        hot_symbols=hot_symbols,
        items=items,
    )


def _prune(db: DuckDBClient, rt: RedisRuntime, now: datetime) -> None:
    # Bound work on the write path. Lock messages before their reactions just like a toggle.
    try:
        if not rt.acquire_throttle_slot("pgc:barrage:prune", ttl_seconds=300):
            return
        with db.oltp_transaction() as tx:
            lock = " FOR UPDATE SKIP LOCKED" if hasattr(tx, "oltp") else ""
            expired = tx.fetchall_tuples(
                "SELECT message_id FROM barrage_messages WHERE created_at < ? ORDER BY created_at LIMIT 500"
                + lock,
                [now - timedelta(days=14)],
            )
            if expired:
                ids = [row[0] for row in expired]
                slots = ",".join("?" for _ in ids)
                tx.execute(f"DELETE FROM barrage_reactions WHERE message_id IN ({slots})", ids)
                tx.execute(f"DELETE FROM barrage_messages WHERE message_id IN ({slots})", ids)
    except Exception:
        logging.getLogger(__name__).warning("Barrage retention cleanup deferred")


def post_barrage_message(
    db: DuckDBClient,
    rt: RedisRuntime,
    body: BarragePostRequest,
    user: AuthUser,
) -> BarrageMessageItem:
    _require_enabled(db)
    now = utc_now()
    until, reason = _mute(db, user.user_id, now)
    if reason:
        duration = f"禁言至 {until}" if until else "永久禁言"
        raise HTTPException(403, f"您已被{duration}，原因：{reason}")
    content = moderate_content(body.content)
    mentions = resolve_mentions(db, content, body.symbol)
    enforce_rate_limit(rt, user.user_id, content)
    primary = mentions[0] if mentions else None
    item = BarrageMessageItem(
        message_id=uuid4().hex,
        channel=body.channel,
        content=content,
        stance=body.stance,
        author_label=_anonymous_author(user.user_id, now) if body.is_anonymous else _display_label(user),
        is_anonymous=body.is_anonymous,
        is_self=True,
        symbol=primary.symbol if primary else "",
        symbol_name=primary.name if primary else "",
        symbol_market=primary.market if primary else "",
        mentions=mentions,
        like_count=0,
        liked_by_me=False,
        created_at=timestamp(now),
    )
    encoded = json.dumps(
        [m.model_dump(exclude_none=True) for m in mentions], ensure_ascii=False, separators=(",", ":")
    )
    db.execute(
        """INSERT INTO barrage_messages
            (message_id, channel, user_id, author_name, is_anonymous, content, stance,
             symbol, symbol_name, symbol_market, mentions_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            item.message_id,
            item.channel,
            user.user_id,
            item.author_label,
            item.is_anonymous,
            item.content,
            item.stance,
            item.symbol,
            item.symbol_name,
            item.symbol_market,
            encoded,
            now,
        ],
    )
    # Price changes belong to the current observation, never to stored mention identities.
    hydrate_pct_chg(db, rt, item.mentions)
    rt.publish_event(
        {
            "type": "barrage_new",
            "channel": item.channel,
            "_sender_uid": user.user_id,
            "item": item.model_dump(exclude={"is_self"}),
        },
        channel=BARRAGE_EVENTS_CHANNEL,
    )
    _prune(db, rt, now)
    return item


def toggle_barrage_reaction(
    db: DuckDBClient,
    rt: RedisRuntime,
    message_id: str,
    user: AuthUser,
) -> BarrageReactResponse:
    with db.oltp_transaction() as tx:
        _require_enabled(tx)
        lock = " FOR UPDATE" if hasattr(tx, "oltp") else ""
        channel = tx.fetch_scalar(
            "SELECT channel FROM barrage_messages WHERE message_id = ? AND is_deleted = FALSE" + lock,
            [message_id],
        )
        if not channel:
            raise HTTPException(404, "弹幕不存在或已撤回")
        keys = [message_id, user.user_id]
        condition = "WHERE message_id = ? AND user_id = ?"
        liked = not tx.fetch_scalar("SELECT 1 FROM barrage_reactions " + condition, keys)
        if liked:
            tx.execute(
                "INSERT INTO barrage_reactions (message_id, user_id, created_at) VALUES (?, ?, ?)",
                [*keys, utc_now()],
            )
        else:
            tx.execute("DELETE FROM barrage_reactions " + condition, keys)
        tx.execute(
            """UPDATE barrage_messages SET like_count =
               (SELECT COUNT(*) FROM barrage_reactions WHERE message_id = ?) WHERE message_id = ?""",
            [message_id, message_id],
        )
        count = tx.fetch_scalar("SELECT like_count FROM barrage_messages WHERE message_id = ?", [message_id])
    rt.publish_event(
        {"type": "barrage_react", "message_id": message_id, "channel": channel, "like_count": count},
        channel=BARRAGE_EVENTS_CHANNEL,
    )
    return BarrageReactResponse(message_id=message_id, like_count=count, liked_by_me=liked)
