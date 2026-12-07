"""Real-Time Stock Monitoring Rules CRUD routes."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, get_optional_user
from app.domains.monitor.service import (
    create_user_monitor_rule,
    delete_user_monitor_rule,
    list_monitor_rules,
    toggle_user_monitor_rule,
)
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/monitor", tags=["monitor"])


class CreateRuleRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    name: str = Field(default="", max_length=32)
    rule_type: Literal["PRICE_BELOW", "PRICE_ABOVE", "STOP_LOSS", "PCT_SURGE", "VOL_SPIKE"]
    threshold: float = Field(..., gt=0)
    note: str = Field(default="", max_length=200)


class ToggleRuleRequest(BaseModel):
    enabled: bool


@router.get("/rules")
def get_rules(
    user: AuthUser | None = Depends(get_optional_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    if user is None:
        return []
    return list_monitor_rules(db, user.user_id)


@router.post("/rules")
def post_rule(
    body: CreateRuleRequest,
    user: AuthUser = Depends(get_current_user),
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
        role=user.role,
    )


@router.patch("/rules/{rule_id}")
def toggle_rule(
    rule_id: str,
    body: ToggleRuleRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return toggle_user_monitor_rule(db, user.user_id, rule_id, body.enabled, role=user.role)


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: str,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    return delete_user_monitor_rule(db, user.user_id, rule_id)
