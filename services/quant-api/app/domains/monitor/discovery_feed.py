"""A pull-only, bounded discovery feed. Feedback and saved evidence belong to one account."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Literal, Self

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.audit.logger import write_audit_log
from app.domains.monitor.discovery_review import evaluation_day, observe
from app.domains.monitor.market_shifts import (
    CN,
    days_through,
    fingerprint,
    focus_symbols,
    session_floor,
    shifts,
)
from app.domains.monitor.overnight import overnight
from app.domains.monitor.preferences import Row, preferences, stamp
from app.storage.duckdb_client import DuckDBClient


def _latest(db: DuckDBClient, owner: str, event: str | None = None) -> list[Row]:
    clause = "AND event_id=?" if event else ""
    return db.fetchall_dicts(
        f"""SELECT * FROM (
              SELECT *,row_number() OVER (PARTITION BY event_id ORDER BY revision DESC) AS n
              FROM user_discovery_decisions WHERE user_id=? AND market='CN_A' {clause}
            ) d WHERE n=1 ORDER BY recorded_at DESC, event_id""",
        [owner, event] if event else [owner],
    )


def _item(raw: Row, focus: set[str], revision: int = 0) -> Row:
    related = [c for c in raw["_members"] if c in focus]
    item = {k: v for k, v in raw.items() if not k.startswith("_")}
    item.update(
        symbols=list(dict.fromkeys(related + raw["_members"]))[:5],
        matched=related[:5],
        revision=revision,
    )
    item["receipt"] = fingerprint(item)
    return item


def _sources(db: DuckDBClient, now: datetime) -> tuple[list, Row, list[Row]]:
    days = days_through(db, now.astimezone(CN).date())
    window = overnight(db, now, days)
    return days, window, window["items"] + shifts(db, days)


def read_feed(db: DuckDBClient, owner: str, *, now: datetime | None = None) -> Row:
    now = now or datetime.now(UTC)
    limit = preferences(db, owner)["settings"]["discoveries"]
    days, window, candidates = _sources(db, now)
    focus = focus_symbols(db, owner)
    decisions = {r["event_id"]: r for r in _latest(db, owner)}
    items: list[Row] = []
    for r in candidates:
        decision = decisions.get(r["id"])
        if decision and decision["choice"] != "clear":
            continue
        items.append(_item(r, focus, decision["revision"] if decision else 0))
    related = [r for r in items if r["matched"]]
    outside = [r for r in items if not r["matched"]]
    picks = related[: max(0, limit - int(bool(outside)))]
    picks.extend(outside[: limit - len(picks)])
    archive = []
    dates = {}
    for d in decisions.values():
        if d["choice"] == "clear":
            continue
        original = json.loads(d["snapshot"])
        saved = d["recorded_at"]
        observation = None
        if d["choice"] in ("follow", "wait"):
            key = session_floor(saved.replace(tzinfo=UTC))
            if key not in dates:
                dates[key] = evaluation_day(db, saved, now)
            observation = observe(db, original, dates[key])
        archive.append(
            {
                **original,
                "revision": d["revision"],
                "choice": d["choice"],
                "comment": d["comment_text"],
                "saved": stamp(saved),
                "observation": observation,
            }
        )
        if len(archive) == 30:
            break
    return {
        "as_of": stamp(now),
        "day": str(days[0]) if days else None,
        "limit": limit,
        "items": picks,
        "archive": archive,
        "overnight": {**window, "items": [i for i in items if i["kind"] == "overnight"][:5]},
    }


class DiscoveryChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    event_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    receipt: str = Field(pattern=r"^[0-9a-f]{32}$")
    revision: int = Field(ge=0, lt=2**63 - 1)
    choice: Literal["follow", "wait", "skip", "clear"]
    comment: str = Field(default="", max_length=400)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if self.choice == "follow" and not self.comment:
            raise ValueError("记下这次想核对的判断")
        if self.choice != "follow" and self.comment:
            raise ValueError("请核对操作")
        return self


def decide(db: DuckDBClient, owner: str, action: DiscoveryChoice, *, now: datetime | None = None) -> Row:
    now = now or datetime.now(UTC)
    existing = _latest(db, owner, action.event_id)
    previous = existing[0] if existing else {}
    stale = HTTPException(409, "线索或处理状态已变化，请刷新后核对")
    if previous.get("revision", 0) != action.revision:
        raise stale
    if action.choice == "clear":
        if not previous or previous["choice"] == "clear":
            raise stale
        item = json.loads(previous["snapshot"])
    else:
        if previous.get("choice", "clear") != "clear":
            raise stale
        _, _, candidates = _sources(db, now)
        current = next((r for r in candidates if r["id"] == action.event_id), None)
        if not current or (action.choice == "wait" and current["kind"] != "sector"):
            raise stale
        item = _item(current, focus_symbols(db, owner), action.revision)
    if action.receipt != item["receipt"]:
        raise stale
    saved = db.execute_returning_one(
        """INSERT INTO user_discovery_decisions
           (user_id,market,event_id,revision,choice,comment_text,snapshot,recorded_at)
           VALUES (?,'CN_A',?,?,?,?,?,?)
           ON CONFLICT(user_id,market,event_id,revision) DO NOTHING RETURNING revision""",
        [
            owner,
            action.event_id,
            action.revision + 1,
            action.choice,
            action.comment,
            json.dumps(item, ensure_ascii=False, allow_nan=False),
            now.astimezone(UTC).replace(tzinfo=None),
        ],
    )
    if not saved:
        raise stale
    write_audit_log(
        db,
        category="user_action",
        action="discovery_" + action.choice,
        actor_user_id=owner,
        resource_type="discovery",
        resource_id=action.event_id,
        detail={"revision": saved["revision"]},
    )
    return saved
