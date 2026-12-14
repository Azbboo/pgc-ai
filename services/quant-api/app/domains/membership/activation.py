"""One deterministic timeline drives both member preview and code settlement."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel

from app.domains.membership.plans_service import get_plan, get_plan_or_default
from app.domains.membership.schedule import (
    get_membership,
    parse_datetime,
    schedule_after_change,
    scheduled_terms,
)
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
Mode = Literal["REDEEM", "EXTEND", "UPGRADE", "QUEUE"]


class ActivationTerm(BaseModel):
    plan_code: str
    plan_name: str
    starts_at: datetime
    expires_at: datetime | None
    added: bool


class CodePreview(BaseModel):
    action: Mode
    plan_code: str
    plan_name: str
    days: int
    as_of: datetime
    terms: list[ActivationTerm]
    receipt: str


@dataclass
class Activation:
    preview: CodePreview
    row: Row
    prior: str
    expiration: datetime


def lock_owner(db: DuckDBClient, owner: str) -> None:
    if not owner or owner == "user-demo-trader":
        raise HTTPException(403, "请登录本人账号后再操作")
    # The local store's transaction serializes its connection. PostgreSQL also needs a cross-replica lock.
    lock = " FOR UPDATE" if hasattr(db, "oltp") else ""
    if not db.fetch_scalar("SELECT user_id FROM users WHERE user_id=?" + lock, [owner]):
        raise HTTPException(404, "未找到该成员")


def proposed(db: DuckDBClient, owner: str, code: Row, now: datetime) -> Activation:
    days = int(code.get("duration_days") or 0)
    target = str(code.get("plan_code") or "").strip().lower()
    plan = get_plan(db, target)
    if not plan or not plan["enabled"] or target == "free" or not 1 <= days <= 36500:
        raise HTTPException(409, "对应权益未启用或有效时长有误")
    raw = get_membership(db, owner, now)
    expiry = parse_datetime(raw.get("expires_at")) if raw else None
    active = bool(raw and raw["status"] == "ACTIVE" and (expiry is None or expiry > now))
    prior = str(raw["plan_code"]) if active and raw else "free"
    current = get_plan_or_default(db, prior)
    mode: Mode = "REDEEM"
    end = now + timedelta(days=days)
    start = now
    source = "CODE_REDEEM"
    next_code = target
    if prior != "free":
        if prior == target:
            mode = "EXTEND"
        elif plan["tier_rank"] > current["tier_rank"]:
            mode = "UPGRADE"
        else:
            mode = "QUEUE"
        if not expiry and mode != "UPGRADE":
            raise HTTPException(409, "当前为长期有效权益，未核销同档或低档兑换码")
    resume = schedule_after_change(raw, now, upgrade=mode == "UPGRADE", extend=mode == "EXTEND")
    if mode == "EXTEND" and expiry and raw:
        start = parse_datetime(raw.get("starts_at")) or now
        end = expiry + timedelta(days=days)
    if mode == "QUEUE" and raw and expiry:
        # Append strictly behind all preserved terms, without displacing anyone's remaining time.
        backlog = json.loads(raw.get("resume_json") or "[]")
        if any(r["remaining_us"] is None for r in backlog):
            raise HTTPException(409, "接续队列已有长期有效权益，此码无法顺延，未核销")
        backlog.append({"plan_code": target, "remaining_us": days * 86400 * 1_000_000})
        resume = json.dumps(backlog)
        start = parse_datetime(raw.get("starts_at")) or now
        end = expiry
        source = raw.get("source") or "CODE_REDEEM"
        next_code = prior
    row = dict(
        plan_code=next_code,
        status="ACTIVE",
        starts_at=start,
        expires_at=end,
        source=source,
        resume_json=resume,
    )
    schedule = [row, *scheduled_terms(row)]
    terms = []
    relevant = {}
    for i, term in enumerate(schedule):
        item_code = term["plan_code"]
        if item_code not in relevant:
            relevant[item_code] = get_plan_or_default(db, item_code)
        item = relevant[item_code]
        terms.append(
            ActivationTerm(
                plan_code=item_code,
                plan_name=item["name"] if item["enabled"] else "已停用权益",
                starts_at=term["starts_at"],
                expires_at=term["expires_at"],
                added=i == (len(schedule) - 1 if mode == "QUEUE" else 0),
            )
        )
    snapshot = [owner, code["code_id"], days, mode, raw, plan, current, relevant]
    digest = hashlib.sha256(
        json.dumps(snapshot, ensure_ascii=False, default=str, sort_keys=True).encode()
    ).hexdigest()
    return Activation(
        CodePreview(
            action=mode,
            plan_code=target,
            plan_name=plan["name"],
            days=days,
            as_of=now,
            terms=terms,
            receipt=digest,
        ),
        row,
        prior,
        terms[-1].expires_at if mode == "QUEUE" else end,
    )
