"""Evaluate explicitly selected personal limits against the confirmed A-share journal."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from math import isfinite
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.domains.monitor.history import record_alert
from app.domains.monitor.preferences import preferences
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]


class CheckDiscipline(BaseModel):
    revision: int = Field(ge=0, strict=True)


def findings(journal: Row, settings: Row, touched: int | None = None, day: str | None = None) -> list[Row]:
    if journal["account"] != "actual":
        return []
    alerts = []
    total = journal["cost"]
    positions = journal["positions"]
    industries: dict[str, float] = defaultdict(float)

    def check_share(kind: str, name: str, symbol: str, value: float, limit: int | None) -> None:
        if not limit or total <= 0 or not isfinite(total) or not isfinite(value):
            return
        pct = 100 * value / total
        if pct > limit:
            alerts.append(
                {
                    "rule_type": kind,
                    "symbol": symbol,
                    "name": name,
                    "subject": name,
                    "threshold": limit,
                    "message": f"{name}占持仓成本 {pct:.1f}%，超过你设定的 {limit}% 上限。",
                    "priority": 1,
                }
            )

    for item in positions:
        check_share("single_limit", item["name"], item["symbol"], item["cost"], settings.get("single_limit"))
        industry = item.get("industry")
        if industry and industry not in ("未分类", "其他", "未知", "—", "-"):
            industries[industry] += item["cost"]
    for industry, cost in industries.items():
        check_share("industry_limit", industry, "", cost, settings.get("industry_limit"))

    balance: dict[tuple[str, str], int] = defaultdict(int)
    assessed: dict[tuple[str, str], Row] = {}
    for fill in journal["fills"]:
        sym = fill["symbol"]
        key = (sym, fill.get("book_id", "main"))
        # Effective inventory includes opening balances and splits. Raw signed fills alone
        # cannot identify a closing sale or a subsequent re-entry in these books.
        if fill.get("position_after") is not None:
            balance[key] = fill["position_after"]
        else:
            balance[key] += fill["quantity"] if fill["side"] == "buy" else -fill["quantity"]
        if fill.get("thesis") and fill.get("review_seq", 0) >= assessed.get(key, {}).get("review_seq", 0):
            assessed[key] = fill
        if not balance[key]:
            assessed.pop(key, None)
        if (
            settings.get("check_unplanned")
            and fill["seq"] == touched
            and fill.get("discipline") == "unplanned"
        ):
            alerts.append(
                {
                    "rule_type": "unplanned",
                    "symbol": sym,
                    "name": fill["name"],
                    "priority": 1,
                    "message": fill["name"] + " 这笔成交已标为计划外，建议回看当时依据。",
                    "subject": str(touched),
                }
            )
    if settings.get("check_thesis"):
        for (sym, book), f in assessed.items():
            if f["thesis"] != "invalid":
                continue
            alerts.append(
                {
                    "rule_type": "invalid_thesis",
                    "book_id": book,
                    "symbol": sym,
                    "name": f["name"],
                    "priority": 1,
                    "message": f["name"] + " 本轮最近一次自评为原判断失效，请重新核对持仓依据。",
                    "subject": str(f["seq"]),
                }
            )
    if day and settings.get("check_unplanned") and journal["daily"].get(day, {}).get("unplanned"):
        alerts.append(
            {
                "rule_type": "unplanned",
                "symbol": "",
                "name": "当日复盘",
                "priority": 1,
                "message": day + " 有计划外决定，请复核调整理由。",
                "subject": day,
            }
        )
    return alerts


def check_journal(
    db: DuckDBClient, owner: str, journal: Row, *, touched: int | None = None, day: str | None = None
) -> Row:
    if journal["account"] != "actual":
        return {"findings": [], "new": []}
    policy = preferences(db, owner)
    rows = findings(journal, policy["settings"], touched, day)
    new = []
    at = datetime.now(UTC)
    for row in rows:
        event = record_alert(db, owner, "CN_A", {**row, "source": "discipline"}, at=at, policy=policy)
        if event:
            new.append(event)
    return {"findings": rows, "new": new}


def after_confirmation(db: DuckDBClient, owner: str, journal: Row, **params: Any) -> None:
    if journal["account"] != "actual":
        return
    try:
        assessment = journal
        if journal.get("book_id") is not None:
            from app.domains.review.personal_trades import load_journal

            assessment = {**load_journal(db, owner, "actual"), "daily": journal["daily"]}
        check = check_journal(db, owner, assessment, **params)
        if check["new"]:
            journal["discipline_check"] = check
    except Exception:
        # An optional reminder failure must never cause a retry of a successful financial write.
        journal["discipline_check"] = {"unavailable": True}


class DisciplineNotice(BaseModel):
    rule_type: Literal["single_limit", "industry_limit", "invalid_thesis"]
    name: str
    message: str
    symbol: str
    book_id: str


class DisciplinePreview(BaseModel):
    revision: int
    settings_revision: int
    notices: list[DisciplineNotice]


def _confirmed(db: DuckDBClient, owner: str, revision: int) -> Row:
    from app.domains.review.personal_trades import load_journal

    journal = load_journal(db, owner, "actual")
    if revision != journal["revision"]:
        raise HTTPException(409, "账本已变化，请刷新后检查")
    return journal


def preview(db: DuckDBClient, owner: str, revision: int) -> DisciplinePreview:
    """Read current limits for the overview. Opening a page cannot generate an inbox entry."""
    journal = _confirmed(db, owner, revision)
    policy = preferences(db, owner)
    positions = sorted(journal["positions"], key=lambda p: -p["cost"])
    notices = []
    for note in findings(journal, policy["settings"]):
        # An industry can span multiple books. Land on one affected holding, keeping
        # the aggregate denominator explicit and consistent in the overview and risk pane.
        first = next(
            (
                p
                for p in positions
                if (p["symbol"] == note["symbol"] if note["symbol"] else p["industry"] == note["name"])
            ),
            None,
        )
        if not first:
            continue
        notices.append(
            DisciplineNotice(
                rule_type=note["rule_type"],
                name=note["name"],
                message=note["message"],
                symbol=first["symbol"],
                book_id=note.get("book_id") or first["book_ids"][0],
            )
        )
    return DisciplinePreview(revision=revision, settings_revision=policy["revision"], notices=notices)


def confirm_check(db: DuckDBClient, owner: str, body: CheckDiscipline) -> Row:
    return check_journal(db, owner, _confirmed(db, owner, body.revision))
