"""Immutable, minimal observations for weekly plan review. All times are server UTC."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.domains.market.sessions import closed_through, domestic_day
from app.domains.membership.entitlement import get_user_entitlement
from app.domains.monitor.quota_order import rules, selected
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


class AlertAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    rule_id: str = Field(min_length=1, max_length=36)
    field: Literal["low", "high", "stop", "target"]
    outcome: Literal["hit", "false", "miss", "quiet", "unknown"]


def _first_interest(tx: DuckDBClient, owner: str, symbol: str, data: Row, until: datetime) -> datetime | None:
    # Never infer discovery from another member's activity, group membership or an automatic shortlist.
    origin = (data.get("origin") or {}).get("id") or ""
    pool_id = origin[5:] if origin.startswith("pool:") else ""
    note_id = data["terms"].get("note_id")
    return tx.fetch_scalar(
        """SELECT MIN(moment) FROM (
            SELECT created_at AS moment FROM user_research_notes
              WHERE user_id=? AND symbol=? AND note_id=?
            UNION ALL SELECT created_at FROM audit_logs
              WHERE actor_user_id=? AND resource_id=? AND resource_type='watchlist'
                AND action='watchlist_add' AND category='user_action' AND outcome='SUCCESS'
            UNION ALL SELECT added_at FROM user_research_pool
              WHERE user_id=? AND symbol=? AND pool_id=?
        ) interest WHERE moment < ?""",
        [owner, symbol, note_id, owner, symbol, owner, symbol, pool_id, until],
    )


def _tracking(
    tx: DuckDBClient,
    owner: str,
    plan_id: str,
    data: Row,
    start: datetime,
    end: datetime,
    assessment: AlertAssessment | None,
) -> tuple[datetime | None, str | None]:
    symbol, version = data["terms"]["symbol"], data["version"]

    def matches(link: Row) -> bool:
        return (
            isinstance(link, dict) and link.get("plan_id") == plan_id and link.get("plan_version") == version
        )

    instants = []
    field = None
    current = rules(tx, owner, "CN_A", enabled_only=True)
    if current:
        for r in selected(tx, owner, "CN_A", current, get_user_entitlement(tx, owner)):
            link = r.get("plan_link")
            if r["symbol"] == symbol and matches(link) and r["created_at"] and start < r["created_at"] < end:
                instants.append(r["created_at"])
                if assessment and r["rule_id"] == assessment.rule_id:
                    field = link.get("field")
    if assessment and (field != assessment.field or data["checked_scenario"] != data["terms"]["primary"]):
        raise HTTPException(409, "这条提醒未启用或与核验版本不符，请刷新确认")
    # A delivered reminder remains evidence even when the rule has since been deleted.
    for r in tx.fetchall_dicts(
        """SELECT first_at,payload FROM user_alert_history WHERE user_id=? AND symbol=? AND market='CN_A'
            AND first_at>? AND first_at<? AND payload LIKE ?""",
        [owner, symbol, start, end, "%" + version + "%"],
    ):
        if matches(json.loads(r["payload"])):
            instants.append(r["first_at"])
    if note_id := data["terms"].get("note_id"):
        note = tx.fetchone_dict(
            """SELECT checked_at,tracking_since FROM user_research_notes
               WHERE user_id=? AND symbol=? AND note_id=?""",
            [owner, symbol, note_id],
        )
        instants.extend(at for at in (note or {}).values() if at and start < at < end)
    return min(instants, default=None), field


def quote_state(quote: Row | None, now: datetime) -> str:
    if not quote or not quote.get("day"):
        return "missing"
    limit = closed_through(now.replace(tzinfo=UTC))
    day = date.fromisoformat(quote["day"])
    for n in range(15):
        candidate = limit - timedelta(days=n)
        if domestic_day(candidate - timedelta(days=1)) == candidate:
            if day > candidate:
                return "unknown"
            return "stale" if day < candidate else "current"
    return "unknown"


def measure(
    tx: DuckDBClient,
    owner: str,
    plan_id: str,
    revision: int,
    data: Row,
    action: str,
    now: datetime,
    assessment: AlertAssessment | None = None,
) -> None:
    """Project at commit time so later edits/archives cannot reattribute a previous check."""
    if action not in ("save", "restore", "check"):
        return
    generation = data["generation"]
    symbol = data["terms"]["symbol"]
    tracked = known = freshness = field = outcome = index = None
    if action == "check":
        source = tx.fetchone_dict(
            """SELECT p.recorded_at,m.discovered_at,m.revision AS measured FROM user_plan_versions p
               LEFT JOIN user_plan_measures m ON p.user_id=m.user_id AND p.plan_id=m.plan_id AND p.revision=m.revision
               WHERE p.user_id=? AND p.plan_id=? AND p.revision=? AND p.symbol=? AND p.action IN ('save','restore')""",
            [owner, plan_id, generation, symbol],
        )
        if not source:
            raise HTTPException(409, "未能确认对应的计划版本")
        confirmed = source["recorded_at"]
        discovered = (
            source["discovered_at"]
            if source["measured"]
            else _first_interest(tx, owner, symbol, data, confirmed)
        )
        index = data["checked_scenario"]
        check = data["checks"][str(index)]
        results = check["results"]
        known = "no" in results or all(r == "yes" for r in results)
        freshness = quote_state(check.get("quote"), now)
        tracked, field = _tracking(tx, owner, plan_id, data, confirmed, now, assessment)
        if assessment:
            outcome = assessment.outcome

    else:
        confirmed = now
        discovered = _first_interest(tx, owner, symbol, data, confirmed)
    tx.execute(
        """INSERT INTO user_plan_measures(user_id,plan_id,revision,generation,scenario,discovered_at,
              confirmed_at,tracked_at,recorded_at,conclusive,observed,alert_field,alert_result)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [
            owner,
            plan_id,
            revision,
            generation,
            index,
            discovered,
            confirmed,
            tracked,
            now,
            known,
            freshness,
            field,
            outcome,
        ],
    )
