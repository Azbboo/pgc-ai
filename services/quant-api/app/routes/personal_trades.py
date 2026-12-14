"""Authenticated personal journal. No guest access or broker operations."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.auth.security import AuthUser, get_current_user
from app.domains.review import (
    auction_plans,
    daily_recap,
    execution_study,
    holding_risks,
    plan_reports,
    plan_versions,
    preparation,
    reconciliation,
    trade_imports,
    trade_plans,
    trade_trail,
)
from app.domains.review import personal_trades as journal
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(tags=["personal-trades"])


def _owner(response: Response, user: AuthUser = Depends(get_current_user)) -> str:
    response.headers["Cache-Control"] = "private, no-store"
    if user.user_id == "user-demo-trader":
        raise HTTPException(403, "请登录个人账户后使用交易记录")
    return user.user_id


@router.get("/user/trades")
def read_journal(
    account: journal.Account,
    book_id: journal.BookId | None = None,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return journal.load_journal(db, owner, account, book_id=book_id)


@router.post("/user/trades")
def update_journal(
    body: journal.ChangeRequest,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return journal.load_journal(db, owner, body.account, body)


@router.post("/user/trades/reconcile")
def reconcile_inventory(
    body: reconciliation.Reconciliation,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return reconciliation.reconcile(db, owner, body)


@router.get("/user/trades/recap")
def read_recap(
    account: journal.Account,
    day: date,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> daily_recap.DailyRecap:
    return daily_recap.recap(db, owner, account, day)


@router.get("/user/trades/overlap")
def holding_overlap(
    account: journal.Account,
    book_id: journal.BookId | None = None,
    revision: int = Query(ge=0, le=2**63 - 1),
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return holding_risks.overlap(db, owner, account, revision, book_id)


@router.get("/user/trades/{seq}/trail")
def read_trade_trail(
    seq: int,
    account: journal.Account,
    book_id: journal.BookId,
    revision: int = Query(ge=0, le=2**63 - 1),
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> trade_trail.TradeTrail:
    return trade_trail.trade_trail(db, owner, account, book_id, revision, seq)


@router.get("/user/trades/{seq}/comparison")
def compare_execution(
    seq: int,
    account: journal.Account,
    revision: int = Query(ge=0, le=2**63 - 1),
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return execution_study.execution_study(db, owner, account, revision, seq)


@router.post("/user/trades/import")
def import_journal(
    body: trade_imports.ImportRequest,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return trade_imports.handle_import(db, owner, body)


@router.get("/user/plans")
def plans(
    archived: bool = False,
    entries: bool = False,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    if entries and not archived:
        return trade_plans.journal_plans(db, owner, include_sources=True)
    return plan_versions.list_versions(db, owner, archived)


@router.post("/user/plans")
def confirm_plan(
    change: plan_versions.ChangePlan,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return plan_versions.commit_plan(db, owner, change)


@router.get("/user/plans/reports")
def research_ideas(
    symbol: plan_versions.Symbol,
    key: str | None = Query(default=None, pattern="^[a-f0-9]{32}$"),
    revision: int | None = Query(default=None, ge=1, le=2147483647),
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> list[plan_reports.PlanReport]:
    if key is None and revision is None:
        return plan_reports.recent(db, owner, symbol)
    if not key or not revision:
        raise HTTPException(422, "请指定报告版本")
    return [plan_reports.extract(db, owner, symbol, plan_reports.PlanReportRef(key=key, revision=revision))]


@router.get("/user/plans/preparation")
def preparation_board(
    owner: str = Depends(_owner), db: DuckDBClient = Depends(get_db)
) -> preparation.Preparation:
    return preparation.prepare(db, owner)


@router.get("/user/plans/auction")
def prior_expectations(
    day: date, owner: str = Depends(_owner), db: DuckDBClient = Depends(get_db)
) -> auction_plans.OpeningBook:
    return auction_plans.opening_book(db, owner, day)


@router.get("/user/plans/{plan_id}/versions")
def version_history(
    plan_id: str,
    before: int | None = Query(default=None, gt=0, le=2**63 - 1),
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return plan_versions.plan_history(db, owner, plan_id, before)
