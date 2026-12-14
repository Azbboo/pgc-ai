"""Small versioned excerpts from the member's own completed, single-stock research."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.domains.monitor.preferences import stamp
from app.domains.research import workspace
from app.storage.duckdb_client import DuckDBClient


class PlanReportRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern="^[a-f0-9]{32}$")
    revision: int = Field(strict=True, ge=1, le=2147483647)


class PlanReport(PlanReportRef):
    symbol: str
    kind: Literal["model", "rules"]
    day: date | None
    delivered: datetime
    question: str
    conclusion: str
    caution: str
    gap: str


def _excerpt(value: str, limit: int) -> str:
    text = " ".join(value.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _outline(report: dict[str, Any], symbol: str) -> PlanReport | None:
    scope = report["scope"]
    source = report["evidence"]
    if scope["symbols"] != [symbol] or source["symbols"] != [symbol]:
        return None
    model = report.get("model") or {}
    rules = report["analysis"]
    # The summary has a friendly fallback if no counterevidence was found.
    # Only actual role findings can become a condition in a trading plan.
    risk_checks = next((role["checks"] for role in rules.get("roles", []) if role["role"] == "risk"), [])
    cautions = model.get("counter") or risk_checks
    gaps = model.get("missing") or rules["gaps"]
    return PlanReport(
        key=report["key"],
        revision=report["revision"],
        symbol=symbol,
        kind="model" if model else "rules",
        delivered=report["recorded_at"],
        day=source.get("day"),
        question=_excerpt(scope["question"], 180),
        conclusion=_excerpt(model.get("conclusion") or rules["summary"], 320),
        caution=_excerpt(cautions[0], 180) if cautions else "",
        gap=_excerpt(gaps[0], 160) if gaps else "",
    )


def extract(db: DuckDBClient, owner: str, symbol: str, ref: PlanReportRef) -> PlanReport:
    report = workspace.report(db, owner, ref.key, ref.revision)
    result = _outline(report, symbol)
    if not result:
        raise HTTPException(409, "请选择同一只股票的独立研究报告")
    return result


def recent(db: DuckDBClient, owner: str, symbol: str) -> list[PlanReport]:
    # A bound LIKE is just a prefilter for JSON text on both stores. Validate exact scope below.
    rows = db.fetchall_dicts(
        """SELECT job_id,revision,payload,recorded_at FROM user_research_reports
           WHERE user_id=? AND payload LIKE ?
           ORDER BY recorded_at DESC,job_id,revision DESC LIMIT 32""",
        [owner, '%"' + symbol + '"%'],
    )
    choices = []
    for row in rows:
        report = {
            **json.loads(row["payload"]),
            "key": row["job_id"],
            "revision": row["revision"],
            "recorded_at": stamp(row["recorded_at"]),
        }
        result = _outline(report, symbol)
        if result:
            choices.append(result)
            if len(choices) == 8:
                break
    return choices
