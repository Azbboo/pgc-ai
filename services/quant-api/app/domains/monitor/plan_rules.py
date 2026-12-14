"""Opt-in plan reminders use immutable terms and suspend when a version is superseded."""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
RULE_KIND = {"stop": "STOP_LOSS", "low": "PRICE_BELOW", "high": "PRICE_ABOVE", "target": "PRICE_ABOVE"}


class PlanLink(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    plan_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    plan_version: str = Field(pattern=r"^[a-f0-9]{32}$")
    field: Literal["stop", "low", "high", "target"]
    confirmed: bool


def _versions(db: DuckDBClient, owner: str, ids: list[str]) -> dict[str, Row]:
    if not ids:
        return {}
    params = ",".join("?" for _ in ids)
    rows = db.fetchall_dicts(
        f"""SELECT plan_id,symbol,payload FROM (
              SELECT plan_id,symbol,payload,action,ROW_NUMBER() OVER (PARTITION BY plan_id ORDER BY revision DESC) AS rn
              FROM user_plan_versions WHERE user_id = ? AND plan_id IN ({params})
            ) current_plans WHERE rn=1 AND action <> 'archive'""",
        [owner, *ids],
    )
    return {r["plan_id"]: {"symbol": r["symbol"], **json.loads(r["payload"])} for r in rows}


def bind_plan(
    db: DuckDBClient, owner: str, symbol: str, rule_type: str, threshold: float, link: PlanLink | None
) -> str | None:
    if not link:
        return None
    if not link.confirmed:
        raise HTTPException(400, "请先确认该版计划和提醒条件")
    plan = _versions(db, owner, [link.plan_id]).get(link.plan_id)
    if not plan or plan["symbol"] != symbol or plan.get("version") != link.plan_version:
        raise HTTPException(409, "预案已经变化，请重新核对")
    terms = plan["terms"]
    scenario = terms["scenarios"][terms["primary"]]
    price = scenario.get(link.field)
    if not price or price != threshold or RULE_KIND[link.field] != rule_type or round(price, 2) != price:
        raise HTTPException(400, "请确认跟踪情景及精确到分的原价位")
    return json.dumps(
        {**link.model_dump(exclude={"confirmed"}), "scenario": scenario["label"]}, ensure_ascii=False
    )


def annotate_rules(db: DuckDBClient, owner: str, rows: list[Row]) -> None:
    ids = set()
    for r in rows:
        if not r.get("meta_json"):
            continue
        try:
            link = json.loads(r["meta_json"])
        except (TypeError, ValueError):
            continue
        if isinstance(link, dict) and isinstance(link.get("plan_id"), str):
            ids.add(link["plan_id"])
            r["plan_link"] = link
    plans = _versions(db, owner, sorted(ids))
    for row in rows:
        if link := row.get("plan_link"):
            plan = plans.get(link["plan_id"])
            row["plan_stale"] = (
                not plan or plan["symbol"] != row["symbol"] or plan["version"] != link.get("plan_version")
            )
