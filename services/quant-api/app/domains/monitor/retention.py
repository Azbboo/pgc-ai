"""Preview and confirm running rules under current and upcoming account limits."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.domains.membership.entitlement import get_user_entitlement
from app.domains.membership.plans_service import get_plan_or_default
from app.domains.membership.schedule import parse_datetime
from app.domains.monitor import preferences
from app.domains.monitor.preferences import Market, Row
from app.domains.monitor.quota_order import inactive, limit, ordered, rules
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


class RunningRule(BaseModel):
    rule_id: str
    symbol: str
    name: str
    kind: str
    threshold: float
    inactive: str | None
    expires: str | None


class RuleAllowance(BaseModel):
    at: str | None
    plan: str
    cap: int | None


class RuleRetention(BaseModel):
    market: Market
    rules: list[RunningRule]
    timeline: list[RuleAllowance]
    version: str


class RuleOrder(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    market: Market
    version: str = Field(pattern="^[a-f0-9]{64}$")
    order: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(max_length=10000)


def timeline(db: DuckDBClient, ent: Row) -> list[RuleAllowance]:
    """Interpret the dated terms and personal overrides including their own expiration."""
    current = limit(ent)
    result = [RuleAllowance(at=None, plan=ent["plan_name"], cap=current)]
    if current is None:
        return result
    plans = [dict(plan_code=ent["plan_code"], expires_at=ent.get("expires_at")), *ent["scheduled_plans"]]
    overrides = [
        x for x in ent["overrides"] if x["quota_key"] == "max_monitor_rules" and type(x["value"]) is int
    ]
    ends = {stamp for item in [*plans, *overrides] if (stamp := parse_datetime(item.get("expires_at")))}
    for at in sorted(ends):
        code = next(
            (
                p["plan_code"]
                for p in plans
                if (start := parse_datetime(p.get("starts_at"))) is None or start <= at
                if (end := parse_datetime(p.get("expires_at"))) is None or end > at
            ),
            "free",
        )
        plan = get_plan_or_default(db, code)
        cap = max(0, int(plan["quotas"]["max_monitor_rules"]))
        for item in overrides:
            expiry = parse_datetime(item.get("expires_at"))
            if not expiry or expiry > at:
                cap = max(0, item["value"])
        if plan["name"] != result[-1].plan or cap != result[-1].cap:
            result.append(RuleAllowance(at=preferences.stamp(at), plan=plan["name"], cap=cap))
    return result


def _end(market: Market, symbol: str) -> str | None:
    if market != "US":
        return None
    from app.engines.us_options.flow_detector import parse_occ_symbol

    occ = parse_occ_symbol(symbol)
    if not occ:
        return None
    return preferences.stamp(
        datetime.combine(
            datetime.fromisoformat(occ[1]).date() + timedelta(days=1),
            time.min,
            tzinfo=ZoneInfo("America/New_York"),
        )
    )


def summary(db: DuckDBClient, owner: str, market: Market, *, policy: Row | None = None) -> RuleRetention:
    policy = policy or preferences.preferences(db, owner, market)
    ent = get_user_entitlement(db, owner)
    periods = timeline(db, ent)
    items = ordered(rules(db, owner, market), policy)
    view = [
        RunningRule(
            rule_id=item["rule_id"],
            symbol=item["symbol"],
            name=item.get("name") or item["symbol"],
            kind=item["rule_type"],
            threshold=safe_float(item["threshold"], 0.0),
            inactive=inactive(item, market),
            expires=_end(market, item["symbol"]),
        )
        for item in items
    ]
    snapshot = [
        owner,
        market,
        policy["revision"],
        [r.model_dump() for r in view],
        [t.model_dump() for t in periods],
    ]
    version = hashlib.sha256(json.dumps(snapshot, ensure_ascii=False).encode()).hexdigest()
    return RuleRetention(market=market, rules=view, timeline=periods, version=version)


def change(db: DuckDBClient, owner: str, request: RuleOrder) -> RuleRetention:
    with db.oltp_transaction() as tx:
        current = preferences.preferences(tx, owner, request.market)
        before = summary(tx, owner, request.market, policy=current)
        ids = [r.rule_id for r in before.rules if not r.inactive]
        if request.version != before.version:
            raise HTTPException(409, "规则、权益或提醒设置已变化，请刷新后核对")
        if sorted(request.order) != sorted(ids):
            raise HTTPException(422, "只可调整本人在当前市场启用的规则，不可重复或遗漏")
        current["rule_order"] = request.order + [r.rule_id for r in before.rules if r.inactive]
        preferences.save(tx, owner, current, "rule_order")
    return summary(db, owner, request.market)
