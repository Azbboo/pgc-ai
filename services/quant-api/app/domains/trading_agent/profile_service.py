"""Read-only defaults and versioned member consent for postmarket candidates."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.domains.audit.logger import write_audit_log
from app.domains.trading_agent.schemas import TradingProfileUpdateRequest
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]

DEFAULTS: Row = {
    "capital_tier": "MID",
    "primary_style": "emotion_cycle",
    "preferred_style": "short_mainline",
    "max_single_pos_pct": 25.0,
    "max_drawdown_alert_pct": 10.0,
    "enable_intraday_sentinel": True,
    "enable_auction_check": True,
    "auto_sync_enabled": False,
    "sync_watchlist": True,
    "sync_research_pool": False,
    "sync_review_plan": False,
    "watchlist_retention_days": 3,
}
DESTINATIONS = ("sync_watchlist", "sync_research_pool", "sync_review_plan")


def _latest(db: DuckDBClient, uid: str) -> Row:
    return (
        db.fetchone_dict(
            """SELECT revision,payload,recorded_at FROM user_advisor_profile_versions
           WHERE user_id=? ORDER BY revision DESC LIMIT 1""",
            [uid],
        )
        or {}
    )


def _permitted(current: Row, event: Row) -> bool:
    if not current["auto_sync_enabled"] or not event:
        return False
    saved = json.loads(event["payload"])["after"]
    return all(
        current[k] == saved[k] for k in ("auto_sync_enabled", "watchlist_retention_days", *DESTINATIONS)
    )


def get_trading_profile(db: DuckDBClient, user_id: str) -> Row:
    uid = (user_id or "").strip()
    fallback = {
        **DEFAULTS,
        "user_id": uid,
        "revision": 0,
        "last_synced_run_id": "",
        "last_synced_trade_date": None,
        "authorized_at": None,
    }
    if not uid or uid == "user-demo-trader":
        return fallback
    row = db.fetchone_dict("SELECT * FROM user_trading_profiles WHERE user_id=?", [uid])
    if not row:
        return fallback
    latest = _latest(db, uid)
    current = {**fallback, **{k: v for k, v in row.items() if k in DEFAULTS and v is not None}}
    # Older versions created profiles with sync enabled on read. They have no approval receipt.
    current["auto_sync_enabled"] = _permitted(current, latest)
    current.update(
        revision=latest.get("revision", 0),
        last_synced_run_id=row.get("last_synced_run_id") or "",
        last_synced_trade_date=str(row["last_synced_trade_date"])
        if row.get("last_synced_trade_date")
        else None,
        authorized_at=json.loads(latest["payload"])["authorized_at"]
        if current["auto_sync_enabled"]
        else None,
    )
    return current


def lock_member(tx: DuckDBClient, uid: str) -> None:
    suffix = " FOR UPDATE" if hasattr(tx, "oltp") else ""
    member = tx.fetchone_dict("SELECT username,status FROM users WHERE user_id=?" + suffix, [uid])
    if (
        uid == "user-demo-trader"
        or not uid
        or not member
        or member["status"] != "active"
        or member["username"].strip().lower() in {"demo", "anonymous", "guest"}
    ):
        raise HTTPException(403, "请先登录有效的个人账户")


def update_trading_profile(db: DuckDBClient, user_id: str, updates: Row) -> Row:
    uid = user_id.strip()
    request = TradingProfileUpdateRequest.model_validate(updates)
    changes = request.model_dump(exclude_unset=True, exclude_none=True, include=set(DEFAULTS))
    now = datetime.now(UTC).replace(tzinfo=None)
    with db.oltp_transaction() as tx:
        lock_member(tx, uid)
        profile = get_trading_profile(tx, uid)
        if profile["revision"] != request.revision:
            raise HTTPException(409, "其他页面已保存新设置，请刷新后重新核对")
        before = {k: profile[k] for k in DEFAULTS}
        after = {**before, **changes}
        if after == before:
            return profile
        authorized = profile["authorized_at"]
        if not after["auto_sync_enabled"]:
            authorized = None
        elif not any(after[k] for k in DESTINATIONS):
            raise HTTPException(422, "请至少选择一个接收位置，或关闭盘后同步")
        elif not before["auto_sync_enabled"] or any(
            before[k] != after[k] for k in (*DESTINATIONS, "watchlist_retention_days")
        ):
            if not request.sync_confirmed:
                raise HTTPException(422, "请核对接收位置和保留时间后明确授权")
            authorized = now.replace(tzinfo=UTC).isoformat()
        version = request.revision + 1
        summary = {"before": before, "after": after, "authorized_at": authorized}
        inserted = tx.execute_returning_one(
            """INSERT INTO user_advisor_profile_versions(user_id, revision, payload, recorded_at)
               VALUES (?,?,?,?) ON CONFLICT (user_id,revision) DO NOTHING RETURNING revision""",
            [uid, version, json.dumps(summary, ensure_ascii=False, allow_nan=False), now],
        )
        if not inserted:
            raise HTTPException(409, "授权已变更，请刷新后查看最新设置")
        # The only dynamic columns are the fixed server-side profile keys.
        columns = ", ".join(DEFAULTS)
        params = ",".join("?" for _ in DEFAULTS)
        patch = ",".join(f"{k}=EXCLUDED.{k}" for k in DEFAULTS)
        tx.execute(
            f"""INSERT INTO user_trading_profiles(user_id,{columns},updated_at) VALUES (?,{params},?)
                ON CONFLICT(user_id) DO UPDATE SET {patch}, updated_at=EXCLUDED.updated_at""",
            [uid, *after.values(), now],
        )
        write_audit_log(
            tx,
            category="user_action",
            action="advisor_profile_saved",
            actor_user_id=uid,
            resource_type="advisor_profile",
            resource_id=uid,
            detail={"revision": version, "changes": list(changes)},
        )
        return get_trading_profile(tx, uid)


def profile_history(db: DuckDBClient, owner: str) -> list[Row]:
    rows = db.fetchall_dicts(
        """SELECT revision,payload,recorded_at FROM user_advisor_profile_versions
           WHERE user_id=? ORDER BY revision DESC LIMIT 30""",
        [owner],
    )
    return [
        {
            **json.loads(row["payload"]),
            "revision": row["revision"],
            "at": row["recorded_at"].replace(tzinfo=UTC).isoformat(),
        }
        for row in rows
    ]
