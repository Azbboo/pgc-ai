"""Real-Time Stock Monitoring Rules CRUD routes."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import BaseModel, Field

from app.auth.owner import Owner
from app.auth.security import AuthUser, get_current_user, get_optional_user
from app.domains.monitor import absences, discipline, discovery_feed, history, preferences, retention
from app.domains.monitor import response_schemas as responses
from app.domains.monitor.plan_rules import PlanLink
from app.domains.monitor.price_pair import PricePair, save_price_pair
from app.domains.monitor.service import (
    create_user_monitor_rule,
    delete_user_monitor_rule,
    list_monitor_rules,
    reprice_user_monitor_rule,
    toggle_user_monitor_rule,
)
from app.domains.us_options.night import night
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/monitor", tags=["monitor"])


@router.get("/retention")
def read_rule_retention(
    owner: Owner, market: preferences.Market = "CN_A", db: DuckDBClient = Depends(get_db)
) -> retention.RuleRetention:
    return retention.summary(db, owner, market)


@router.put("/retention")
def prioritize_rules(
    body: retention.RuleOrder, owner: Owner, db: DuckDBClient = Depends(get_db)
) -> retention.RuleRetention:
    return retention.change(db, owner, body)


class CreateRuleRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    name: str = Field(default="", max_length=32)
    rule_type: Literal["PRICE_BELOW", "PRICE_ABOVE", "STOP_LOSS", "PCT_SURGE", "VOL_SPIKE"]
    threshold: float = Field(..., ge=0.01, le=999999, allow_inf_nan=False, multiple_of=0.01)
    note: str = Field(default="", max_length=200)
    plan_link: PlanLink | None = None


class ToggleRuleRequest(BaseModel):
    enabled: bool


class MoveRuleRequest(BaseModel):
    previous: float = Field(strict=True, ge=0.01, le=999999, allow_inf_nan=False, multiple_of=0.01)
    threshold: float = Field(strict=True, ge=0.01, le=999999, allow_inf_nan=False, multiple_of=0.01)
    confirmed: bool = Field(strict=True)


def _writer(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    if user.user_id == "user-demo-trader":
        raise HTTPException(403, "请使用个人账号管理盯盘提醒")
    return user


@router.get("/rules")
def get_rules(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    if user is None:
        return []
    return list_monitor_rules(db, user.user_id)


@router.post("/price-pair", response_model=responses.PricePairResult, response_model_exclude_unset=True)
def add_price_pair(
    body: PricePair, response: Response, user: AuthUser = Depends(_writer), db: DuckDBClient = Depends(get_db)
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"
    return save_price_pair(db, user.user_id, body, role=user.role)


@router.post("/rules")
def post_rule(
    body: CreateRuleRequest,
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return create_user_monitor_rule(
        db=db,
        user_id=user.user_id,
        symbol=body.symbol,
        name=body.name or body.symbol,
        rule_type=body.rule_type,
        threshold=body.threshold,
        note=body.note,
        plan_link=body.plan_link,
        role=user.role,
    )


@router.patch("/rules/{rule_id}")
def toggle_rule(
    rule_id: str,
    body: ToggleRuleRequest,
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return toggle_user_monitor_rule(db, user.user_id, rule_id, body.enabled, role=user.role)


@router.put("/rules/{rule_id}/price", response_model=list[responses.PriceRule], response_model_exclude_unset=True)
def move_rule(
    rule_id: str,
    body: MoveRuleRequest,
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    if not body.confirmed:
        raise HTTPException(400, "请先确认新的提醒价格")
    return reprice_user_monitor_rule(db, user.user_id, rule_id, body.previous, body.threshold)


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: str,
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return delete_user_monitor_rule(db, user.user_id, rule_id)


@router.get("/inbox", response_model=responses.AlertInbox, response_model_exclude_unset=True)
def personal_alerts(
    response: Response,
    market: preferences.Market = "CN_A",
    view: Literal["all", "unread", "later", "away", "priority"] = "all",
    cursor: str | None = Query(default=None, pattern=r"^[0-9a-f]{32}$"),
    count_only: bool = False,
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"
    return history.inbox(db, user.user_id, market, view, cursor, count_only=count_only)


@router.get("/absences", response_model=responses.AbsencePage, response_model_exclude_unset=True)
def recent_absences(
    response: Response,
    market: preferences.Market = "CN_A",
    before: int | None = Query(default=None, ge=1, le=2**63 - 1),
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"
    return absences.recent(db, user.user_id, market, before)


@router.get("/absences/{revision}", response_model=responses.AbsenceDetail, response_model_exclude_unset=True)
def previous_absence(
    response: Response,
    revision: int = Path(ge=1, le=2**63 - 2),
    market: preferences.Market = "CN_A",
    cursor: str | None = Query(default=None, pattern=r"^[0-9a-f]{32}$"),
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"
    return absences.detail(db, user.user_id, market, revision, cursor)


@router.post("/inbox/actions", response_model=responses.AlertReceipt, response_model_exclude_unset=True)
def handle_alerts(
    action: history.AlertAction,
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return history.handle_alerts(db, user.user_id, action)


@router.get("/us-night", response_model=responses.NightWatch, response_model_exclude_unset=True)
def night_watch(
    response: Response, user: AuthUser = Depends(_writer), db: DuckDBClient = Depends(get_db)
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"
    return night(db, user.user_id)


@router.post("/preferences", response_model=responses.AlertPolicy, response_model_exclude_unset=True)
def update_alert_settings(
    body: preferences.PreferenceChange,
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return preferences.change_preferences(db, user.user_id, body)


@router.get("/discipline")
def preview_limits(
    response: Response,
    revision: int = Query(ge=0, le=2**63 - 1),
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> discipline.DisciplinePreview:
    response.headers["Cache-Control"] = "private, no-store"
    return discipline.preview(db, user.user_id, revision)


@router.post("/discipline", response_model=responses.DisciplineCheck, response_model_exclude_unset=True)
def check_personal_limits(
    body: discipline.CheckDiscipline,
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return discipline.confirm_check(db, user.user_id, body)


@router.get("/discoveries", response_model=responses.DiscoveryFeed, response_model_exclude_unset=True)
def personal_discoveries(
    response: Response,
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"
    return discovery_feed.read_feed(db, user.user_id)


@router.post("/discoveries", response_model=responses.DiscoveryReceipt, response_model_exclude_unset=True)
def handle_discovery(
    body: discovery_feed.DiscoveryChoice,
    user: AuthUser = Depends(_writer),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return discovery_feed.decide(db, user.user_id, body)
