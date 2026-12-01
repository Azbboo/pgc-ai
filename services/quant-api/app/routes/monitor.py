"""Real-Time Stock Monitoring Rules CRUD routes."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth.security import AuthUser, get_current_user, get_optional_user
from app.services.monitor_service import create_monitor_rule, list_monitor_rules
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/monitor", tags=["monitor"])


class CreateRuleRequest(BaseModel):
    symbol: str = Field(..., min_length=4, max_length=16)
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
    uid = user.user_id if user else "user-demo-trader"
    return list_monitor_rules(db, uid)


@router.post("/rules")
def post_rule(
    body: CreateRuleRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> dict[str, Any]:
    return create_monitor_rule(
        db=db,
        user_id=user.user_id,
        symbol=body.symbol,
        name=body.name or body.symbol,
        rule_type=body.rule_type,
        threshold=body.threshold,
        note=body.note,
    )


@router.patch("/rules/{rule_id}")
def toggle_rule(
    rule_id: str,
    body: ToggleRuleRequest,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    row = db.fetchone_dict(
        "SELECT rule_id FROM monitor_rules WHERE rule_id = ? AND user_id = ?",
        [rule_id, user.user_id],
    )
    if not row:
        raise HTTPException(status_code=404, detail="未找到该监控规则")
    db.execute(
        "UPDATE monitor_rules SET enabled = ? WHERE rule_id = ? AND user_id = ?",
        [body.enabled, rule_id, user.user_id],
    )
    return list_monitor_rules(db, user.user_id)


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: str,
    user: AuthUser = Depends(get_current_user),
    db: DuckDBClient = Depends(get_db),
) -> list[dict[str, Any]]:
    db.execute(
        "DELETE FROM monitor_rules WHERE rule_id = ? AND user_id = ?",
        [rule_id, user.user_id],
    )
    return list_monitor_rules(db, user.user_id)
