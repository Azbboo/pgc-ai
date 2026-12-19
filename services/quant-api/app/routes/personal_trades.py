"""Authenticated personal journal. No guest access or broker operations."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from app.auth.security import AuthUser, get_current_user
from app.domains.review import (
    auction_plans,
    daily_recap,
    execution_study,
    holding_risks,
    plan_facade,
    plan_reports,
    plan_versions,
    preparation,
    reconciliation,
    trade_imports,
    trade_trail,
)
from app.domains.review import personal_trades as journal
from app.domains.review import response_schemas as responses
from app.domains.review import today_desk_schemas as desk
from app.domains.review import today_desk_service as today
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(tags=["personal-trades"])


def _owner(response: Response, user: AuthUser = Depends(get_current_user)) -> str:
    response.headers["Cache-Control"] = "private, no-store"
    if user.user_id == "user-demo-trader":
        raise HTTPException(403, "请登录个人账户后使用交易记录")
    return user.user_id


@router.get("/user/trades", response_model=responses.TradeJournal, response_model_exclude_unset=True)
def read_journal(
    account: journal.Account,
    book_id: journal.BookId | None = None,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return journal.load_journal(db, owner, account, book_id=book_id)


@router.post("/user/trades", response_model=responses.TradeJournal, response_model_exclude_unset=True)
def update_journal(
    body: journal.ChangeRequest,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return journal.load_journal(db, owner, body.account, body)


@router.post("/user/trades/reconcile", response_model=responses.InventoryReconciliation, response_model_exclude_unset=True)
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


@router.get("/user/trades/overlap", response_model=responses.HoldingOverlap, response_model_exclude_unset=True)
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


@router.get("/user/trades/{seq}/comparison", response_model=responses.ExecutionComparison, response_model_exclude_unset=True)
def compare_execution(
    seq: int,
    account: journal.Account,
    revision: int = Query(ge=0, le=2**63 - 1),
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return execution_study.execution_study(db, owner, account, revision, seq)


@router.post("/user/trades/import", response_model=responses.JournalImport, response_model_exclude_unset=True)
def import_journal(
    body: trade_imports.ImportRequest,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return trade_imports.handle_import(db, owner, body)


@router.get("/user/plans", response_model=list[responses.JournalPlan], response_model_exclude_unset=True)
def plans(
    archived: bool = False,
    entries: bool = False,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return plan_facade.plans(db, owner, archived=archived, entries=entries)


@router.post("/user/plans", response_model=responses.PlanReceipt, response_model_exclude_unset=True)
def confirm_plan(
    change: plan_versions.ChangePlan,
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return plan_facade.commit_plan(db, owner, change)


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


@router.get("/user/plans/{plan_id}/versions", response_model=list[responses.PlanVersion], response_model_exclude_unset=True)
def version_history(
    plan_id: str,
    before: int | None = Query(default=None, gt=0, le=2**63 - 1),
    owner: str = Depends(_owner),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return plan_facade.plan_history(db, owner, plan_id, before)


class _PrivateDeskRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def private(request):
            headers = {"Cache-Control": "private, no-store"}
            try:
                return await handle(request)
            except HTTPException as exc:
                exc.headers = {**(exc.headers or {}), **headers}
                raise
            except RequestValidationError as exc:
                # Do not echo the submitted private note or a non-finite input.
                reason = exc.errors()[0]["msg"].removeprefix("Value error, ")
                detail = reason if any("\u4e00" <= c <= "\u9fff" for c in reason) else (
                    "请核对输入，单次限 1 至 20 只，价位须为正数，仓位须为 0 至 100 的整数"
                )
                raise HTTPException(422, detail, headers=headers) from None

        return private


_desk = APIRouter(prefix="/plans/today-desk", route_class=_PrivateDeskRoute)


@_desk.get("")
def today_desk(
    day: date | None = None, owner: str = Depends(_owner), db: DuckDBClient = Depends(get_db)
) -> desk.TodayPlanDeskPayload:
    return today.load_today_plan_desk(db, owner, day)


@_desk.post("/quick-add")
def quick_add(
    body: desk.TodayPlanQuickAdd, owner: str = Depends(_owner), db: DuckDBClient = Depends(get_db)
) -> desk.TodayPlanMutationReceipt:
    return today.quick_add_today_plan(db, owner, body)


@_desk.patch("/{symbol}/levels")
def update_levels(
    symbol: str, body: desk.TodayPlanEdit, owner: str = Depends(_owner), db: DuckDBClient = Depends(get_db)
) -> desk.TodayPlanMutationReceipt:
    return today.update_today_plan_levels(db, owner, symbol, body)


@_desk.delete("/{symbol}")
def remove_today(
    symbol: str, archive_formal: bool = False,
    formal_revisions: str | None = Query(
        None, pattern=r"^[0-9a-f]{32}:[1-9][0-9]{0,18}(,[0-9a-f]{32}:[1-9][0-9]{0,18})*$",
        description="确认归档的正式预案，按 计划编号:修订号 用逗号分隔",
    ),
    owner: str = Depends(_owner), db: DuckDBClient = Depends(get_db),
) -> desk.TodayPlanMutationReceipt:
    return today.remove_today_plan(db, owner, symbol, archive_formal, formal_revisions)


@_desk.post("/{symbol}/ai-decision")
def ai_decision(
    symbol: str, body: desk.TodayPlanDecision, owner: str = Depends(_owner), db: DuckDBClient = Depends(get_db)
) -> desk.TodayPlanMutationReceipt:
    return today.resolve_ai_pending_today_plan(db, owner, symbol, body.decision, body.pick_id)


router.include_router(_desk)
