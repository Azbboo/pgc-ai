"""Member-owned inbox. Group repeat observations without changing the original fact time."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.monitor.preferences import (
    Market,
    Row,
    delivery,
    from_stamp,
    preferences,
    stamp,
    utcnow,
)
from app.storage.duckdb_client import DuckDBClient

MAX_PAGE = 40


def _digest(fields: list) -> str:
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()[:32]


def record_alert(
    db: DuckDBClient, owner: str, market: Market, payload: Row, *, at: datetime, policy: Row | None = None
) -> Row | None:
    """Only called by verified ingestion or a user-confirmed action. Returns a push for a new group."""
    if not owner or owner == "user-demo-trader" or not at.tzinfo:
        return None
    moment = at.astimezone(UTC).replace(tzinfo=None)
    config = policy or preferences(db, owner, market)
    priority = int(payload["priority"])
    if priority not in (1, 2, 3, 4):
        return None
    start = from_stamp(config.get("away_from"))
    end = from_stamp(config.get("away_until"))
    away_window = (
        config.get("away_from") if start and start <= moment and (not end or moment <= end) else None
    )
    key = _digest(
        [
            owner,
            market,
            payload["symbol"],
            payload["rule_type"],
            payload.get("threshold"),
            payload.get("plan_version"),
            payload.get("subject"),
            priority,
            at.date().isoformat(),
        ]
    )
    previous = db.fetchone_dict(
        """SELECT event_id, first_at, last_at, snooze_until, payload FROM user_alert_history
           WHERE user_id = ? AND market = ? AND fingerprint = ? ORDER BY last_at DESC LIMIT 1""",
        [owner, market, key],
    )
    silent = False
    raw = json.dumps({**payload, "away_window": away_window}, ensure_ascii=False, allow_nan=False)
    cooldown = timedelta(minutes=config["settings"]["cooldown"])
    if previous:
        if market == "US" and payload.get("market_time"):
            last_time = json.loads(previous["payload"]).get("market_time")
            if last_time and last_time >= payload["market_time"]:
                return None
        if previous["last_at"] >= moment or payload.get("source") in ("shift", "ignition"):
            return None
        silent = bool(previous["snooze_until"] and previous["snooze_until"] > moment)
        if (silent or previous["first_at"] + cooldown > moment) and json.loads(previous["payload"]).get(
            "away_window"
        ) == away_window:
            db.execute(
                """UPDATE user_alert_history SET last_at = ?, hits = hits + 1, payload = ?
                   WHERE user_id = ? AND market = ? AND event_id = ? AND last_at < ?""",
                [moment, raw, owner, market, previous["event_id"], moment],
            )
            return None
    event_id = _digest([key, stamp(moment)])
    row = db.execute_returning_one(
        """INSERT INTO user_alert_history
           (user_id,market,event_id,fingerprint,symbol,priority,payload,first_at,last_at,snooze_until)
           VALUES (?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(user_id,market,event_id) DO NOTHING RETURNING event_id""",
        [
            owner,
            market,
            event_id,
            key,
            payload["symbol"],
            priority,
            raw,
            moment,
            moment,
            previous["snooze_until"] if previous and silent else None,
        ],
    )
    if not row:
        return None
    if payload.get("rule_id") and payload.get("source") == "rule":
        db.execute(
            """UPDATE monitor_rules SET last_triggered_at = ?
               WHERE user_id = ? AND market = ? AND rule_id = ?
                 AND (last_triggered_at IS NULL OR last_triggered_at < ?)""",
            [moment, owner, market, payload["rule_id"], moment],
        )
    flags = (
        delivery(config, priority, moment)
        if not silent and not payload.get("is_delayed")
        else {"interrupt": False, "sound": False, "desktop": False}
    )
    return {**payload, "event_id": event_id, "observed_at": stamp(moment), **flags}


def _entry(row: Row, now: datetime) -> Row:
    return {
        **json.loads(row["payload"]),
        "id": row["event_id"],
        "first_at": stamp(row["first_at"]),
        "last_at": stamp(row["last_at"]),
        "hits": row["hits"],
        "read": bool(row["read_at"]),
        "snooze_until": stamp(row["snooze_until"]),
        "snoozed": bool(row["snooze_until"] and row["snooze_until"] > now),
        "feedback": row["feedback"],
    }


def inbox(
    db: DuckDBClient, owner: str, market: Market, view: str, cursor: str | None, *, count_only: bool = False
) -> Row:
    policy = preferences(db, owner, market)
    full_policy = policy.copy()
    policy.pop("away_rules", None)
    policy.pop("away_coverage", None)
    now = utcnow()
    start = from_stamp(policy.get("away_from"))
    end = from_stamp(policy.get("away_until")) or now
    base = " FROM user_alert_history WHERE user_id = ? AND market = ?"
    params: list = [owner, market]
    unread = " AND read_at IS NULL AND (snooze_until IS NULL OR snooze_until <= ?)"
    count = db.fetch_scalar("SELECT COUNT(*)" + base + unread, [*params, now])
    result = {"policy": policy, "unread": count, "as_of": stamp(now)}
    if count_only:
        return result
    if market == "CN_A" and (start or view == "away"):
        from app.domains.monitor.away import coverage

        result["coverage"] = coverage(db, owner, full_policy, now)
    return {**result, **events(db, owner, market, view, cursor, now, start, end)}


def events(
    db: DuckDBClient,
    owner: str,
    market: Market,
    view: str,
    cursor: str | None,
    now: datetime,
    start: datetime | None,
    end: datetime,
) -> Row:
    result: Row = {}
    base = " FROM user_alert_history WHERE user_id = ? AND market = ?"
    params: list = [owner, market]
    unread = " AND read_at IS NULL AND (snooze_until IS NULL OR snooze_until <= ?)"
    away = " AND last_at BETWEEN ? AND ?"
    totals = (
        db.fetchall_dicts(
            "SELECT priority, COUNT(*) AS n" + base + away + " GROUP BY priority", [*params, start, end]
        )
        if start
        else []
    )
    away_total = sum(row["n"] for row in totals)
    if start:
        result["away_counts"] = {str(row["priority"]): row["n"] for row in totals}
    if view == "away":
        if not start:
            return {**result, "items": [], "cursor": None, "away_total": 0}
        base += away
        params.extend([start, end])
    elif view == "unread":
        base += unread
        params.append(now)
    elif view == "later":
        base += " AND snooze_until > ?"
        params.append(now)
    elif view == "priority":
        base += " AND priority <= 2"
    if cursor:
        anchor = db.fetchone_dict(
            "SELECT last_at FROM user_alert_history WHERE user_id=? AND market=? AND event_id=?",
            [owner, market, cursor],
        )
        if not anchor:
            raise HTTPException(400, "请刷新提醒记录")
        base += " AND (last_at < ? OR (last_at = ? AND event_id < ?))"
        params.extend([anchor["last_at"], anchor["last_at"], cursor])
    rows = db.fetchall_dicts(
        "SELECT *" + base + " ORDER BY last_at DESC,event_id DESC LIMIT ?",
        [*params, MAX_PAGE + 1],
    )
    return {
        **result,
        "away_total": away_total,
        "items": [_entry(r, now) for r in rows[:MAX_PAGE]],
        "cursor": rows[MAX_PAGE - 1]["event_id"] if len(rows) > MAX_PAGE else None,
    }


class AlertAction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    market: Market
    action: Literal["read", "later", "resume", "useful", "noise", "clear"]
    event_ids: list[Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]] = Field(min_length=1, max_length=100)
    minutes: Literal[15, 60, 240] | None = None

    @model_validator(mode="after")
    def valid(self):
        if (self.action == "later") != bool(self.minutes) or len(set(self.event_ids)) != len(self.event_ids):
            raise ValueError("请核对提醒和暂缓时长")
        return self


def handle_alerts(db: DuckDBClient, owner: str, action: AlertAction) -> Row:
    now = utcnow()
    ids = action.event_ids
    marker = ",".join("?" for _ in ids)
    extra: list = []
    if action.action == "read":
        fields, values = "read_at=?, snooze_until=NULL", [now]
        changed = "read_at IS NULL OR snooze_until IS NOT NULL"
    elif action.action in ("later", "resume"):
        fields, values = (
            "read_at=NULL, snooze_until=?",
            [now + timedelta(minutes=action.minutes) if action.minutes else None],
        )
        changed, extra = "read_at IS NOT NULL OR snooze_until IS DISTINCT FROM ?", values
    else:
        fields, values = "feedback=?", [None if action.action == "clear" else action.action]
        changed, extra = "feedback IS DISTINCT FROM ?", values
    # Copy the exact observation, not a join to a mutable, coalesced notification at review time.
    with db.oltp_transaction() as tx:
        rows = tx.execute_returning_dicts(
            f"""UPDATE user_alert_history SET {fields}
                WHERE user_id=? AND market=? AND event_id IN ({marker}) AND ({changed})
                RETURNING event_id,symbol,last_at,hits,payload,snooze_until""",
            [*values, owner, action.market, *ids, *extra],
        )
        if rows:
            tx.executemany(
                """INSERT INTO user_alert_actions
                   (user_id,market,action_id,event_id,symbol,action,observed_at,hits,payload,
                    snooze_until,recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                [
                    [
                        owner,
                        action.market,
                        uuid4().hex,
                        row["event_id"],
                        row["symbol"],
                        action.action,
                        row["last_at"],
                        row["hits"],
                        row["payload"],
                        row["snooze_until"],
                        now,
                    ]
                    for row in rows
                ],
            )
    return {"affected": len(rows)}
