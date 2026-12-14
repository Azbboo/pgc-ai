"""A dated review can cite the frozen record of an event, never today's plan or notebook text."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel

from app.domains.market import sessions
from app.domains.market.pulse_fields import local_pulses
from app.domains.monitor.trail import ACTIONS
from app.domains.review.personal_trades import Account
from app.storage.duckdb_client import DuckDBClient

LIMIT = 8
PLAN = {
    "save": "保存预案",
    "check": "核验情景",
    "connect": "共用预案",
    "archive": "归档预案",
    "restore": "恢复预案",
}
ALERT = {1: "个人风险", 2: "确认计划", 3: "跟踪变化", 4: "一般动态"}


class MarketClose(BaseModel):
    state: Literal["closed", "missing", "pending", "calendar", "rest"]
    pct: float | None = None
    up: int | None = None
    down: int | None = None
    turnover: float | None = None


class RecapFact(BaseModel):
    at: datetime
    label: str
    symbol: str
    text: str
    version: int | None = None
    read: bool | None = None


class DailyRecap(BaseModel):
    day: date
    account: Account
    as_of: datetime
    close: MarketClose
    plans: list[RecapFact]
    plans_total: int
    notes: list[RecapFact]
    notes_total: int
    alerts: list[RecapFact]
    alerts_total: int
    alerts_read: int
    responses: list[RecapFact]
    responses_total: int


def _close(db: DuckDBClient, day: date, now: datetime) -> MarketClose:
    if day.year not in sessions.CONFIRMED:
        return MarketClose(state="calendar")
    if not sessions.session_day(day):
        return MarketClose(state="rest")
    if day > sessions.closed_through(now):
        return MarketClose(state="pending")
    recent = local_pulses(db, 1, until=day.isoformat())
    if not recent or recent[0]["iso"] != day.isoformat():
        return MarketClose(state="missing")
    row = recent[0]
    return MarketClose(state="closed", pct=row["shPct"], up=row["zt"], down=row["dt"], turnover=row["amtYi"])


def _at(r: dict) -> datetime:
    return r["recorded_at"].replace(tzinfo=UTC)


def _plan(r: dict) -> RecapFact:
    data = json.loads(r["payload"])
    terms = data["terms"]
    text = terms["goal"]
    if r["action"] == "check" and data.get("checked_scenario") is not None:
        index = data["checked_scenario"]
        memo = data.get("checks", {}).get(str(index), {}).get("memo")
        text = " · ".join(filter(None, [terms["scenarios"][index]["label"], memo or text]))
    return RecapFact(
        at=_at(r),
        label=PLAN.get(r["action"], "预案变化"),
        symbol=r["symbol"],
        text=text,
        version=r["revision"],
    )


def _note(r: dict) -> RecapFact:
    draft = json.loads(r["payload"])["draft"]
    return RecapFact(
        at=_at(r),
        label="记录判断" if r["revision"] == 1 else "修订判断",
        symbol=draft["symbol"],
        text=draft["title"] + " · " + (r.get("reason") or draft["thesis"]),
        version=r["revision"],
    )


def _alert(r: dict) -> RecapFact:
    data = json.loads(r["payload"])
    return RecapFact(
        at=_at(r),
        label=ALERT.get(r["priority"], "个人提醒"),
        symbol=r["symbol"],
        text=data.get("message") or "当时未留存说明",
        read=bool(r["read_at"]),
    )


def _count(rows: list[dict]) -> int:
    return int(rows[0]["total"]) if rows else 0


def recap(db: DuckDBClient, owner: str, account: Account, day: date) -> DailyRecap:
    now = sessions.now_cn()
    if day > now.date() or day == date.min:
        raise HTTPException(400, "请选择今天或过去的日期")
    opening = datetime.combine(day, time.min, sessions.CN).astimezone(UTC).replace(tzinfo=None)
    cutoff = min(
        opening + timedelta(days=1), now.astimezone(UTC).replace(tzinfo=None) + timedelta(microseconds=1)
    )
    plans = []
    notes = []
    alerts = []
    responses = []
    # Member-wide A-share decisions are not a simulation's observations or a single book's fills.
    if account == "actual":
        args = [owner, opening, cutoff, LIMIT]
        plans = db.fetchall_dicts(
            """SELECT revision,symbol,action,payload,recorded_at,COUNT(*) OVER() AS total
               FROM user_plan_versions WHERE user_id=? AND recorded_at>=? AND recorded_at<?
               ORDER BY recorded_at DESC,revision DESC,plan_id LIMIT ?""",
            args,
        )
        notes = db.fetchall_dicts(
            """SELECT revision,reason,payload,recorded_at,COUNT(*) OVER() AS total
               FROM user_thesis_versions WHERE user_id=? AND recorded_at>=? AND recorded_at<?
               ORDER BY recorded_at DESC,revision DESC,note_id LIMIT ?""",
            args,
        )
        alerts = db.fetchall_dicts(
            """SELECT priority,symbol,payload,read_at,last_at AS recorded_at,
                      COUNT(*) OVER() AS total,COUNT(read_at) OVER() AS opened
               FROM user_alert_history WHERE user_id=? AND market='CN_A' AND last_at>=? AND last_at<?
               ORDER BY priority,last_at DESC,event_id LIMIT ?""",
            args,
        )
        responses = db.fetchall_dicts(
            """SELECT symbol,action,payload,recorded_at,COUNT(*) OVER() AS total
               FROM user_alert_actions WHERE user_id=? AND market='CN_A'
               AND recorded_at>=? AND recorded_at<? AND observed_at<=recorded_at
               ORDER BY recorded_at DESC,action_id LIMIT ?""",
            args,
        )
    return DailyRecap(
        day=day,
        account=account,
        as_of=now,
        close=_close(db, day, now),
        plans=[_plan(r) for r in plans],
        plans_total=_count(plans),
        notes=[_note(r) for r in notes],
        notes_total=_count(notes),
        alerts=[_alert(r) for r in alerts],
        alerts_total=_count(alerts),
        responses=[
            RecapFact(
                at=_at(row),
                symbol=row["symbol"],
                label=ACTIONS.get(row["action"], "处理提醒"),
                text=json.loads(row["payload"]).get("message") or "当时未留存说明",
            )
            for row in responses
        ],
        responses_total=_count(responses),
        alerts_read=int(alerts[0]["opened"]) if alerts else 0,
    )
