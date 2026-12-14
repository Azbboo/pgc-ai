"""Explicit, account-scoped workspace snapshots. No identity, chart symbols, orders or form drafts."""

from __future__ import annotations

import json
from typing import Literal, Self

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.audit.logger import write_audit_log
from app.domains.monitor.preferences import Market, Row, stamp, utcnow
from app.storage.duckdb_client import DuckDBClient


class StrictLayout(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class QuoteFields(StrictLayout):
    trends: bool | None = None
    details: bool | None = None
    changeFirst: bool | None = None


Left = Literal["watchlist", "plan", "mainline", "strong", "auction", "hot"]


class Display(StrictLayout):
    density: Literal["standard", "compact", "relaxed"]
    fontLevel: Literal["small", "normal", "large"]
    professional: bool


class DomesticLayout(Display):
    leftPaneCollapsed: bool
    rightPaneCollapsed: bool
    leftPaneWidth: int = Field(ge=220, le=390)
    rightPaneWidth: int = Field(ge=296, le=490)
    leftTab: Left
    rightTab: Literal["copilot", "intel", "radar", "rules"]
    chartLayoutMode: Literal["single", "dual", "quad"]
    klinePeriod: Literal["intraday", "day", "week", "month"]
    subIndicator: Literal["vol", "macd"]
    klineRange: Literal["6m", "1y", "3y", "all"]
    klineAdjustMode: Literal["qfq", "none"]
    showBoll: bool
    showChip: bool
    showKlineMarkers: bool
    showMA: bool
    watchPanel: Literal["chart", "overview"]
    focusMode: bool
    quoteColumns: dict[Left, QuoteFields] = Field(default_factory=dict)
    deskStart: Literal["chart", "overview", "session"]


class OverseasLayout(Display):
    usKlinePeriod: Literal["intraday", "day", "week"]
    usCycleFilter: Literal["ALL", "0DTE", "WEEKLY", "MONTHLY"]
    usRightTab: Literal["copilot", "rules", "flow"]
    usShowGexOverlay: bool
    usChainMetrics: list[
        Literal["Bid", "Ask", "Mid", "Last", "IV", "Delta", "Gamma", "Theta", "Vega", "Vol", "OI", "Spread"]
    ] = Field(default_factory=lambda: ["Bid", "Ask", "IV", "Delta"], min_length=1, max_length=12)
    usChainRange: Literal["all", "5", "10", "20"] = "all"
    usChainView: Literal["chart", "balanced", "chain", "structure"] = "balanced"
    usChainSide: Literal["both", "call", "put"] = "both"

    @model_validator(mode="after")
    def unique_metrics(self) -> Self:
        if len(self.usChainMetrics) != len(set(self.usChainMetrics)):
            raise ValueError("请移除重复的期权链指标")
        return self


class ProfileChange(StrictLayout):
    market: Market
    profile_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    revision: int = Field(ge=0, lt=2**63 - 1)
    label: str = Field(min_length=1, max_length=32, pattern=r"^[^\x00-\x1f]+$")
    device: Literal["desktop", "tablet", "phone"]
    layout: DomesticLayout | OverseasLayout
    action: Literal["save", "archive", "restore"]

    @model_validator(mode="after")
    def matching(self) -> Self:
        if (self.market == "US") != isinstance(self.layout, OverseasLayout):
            raise ValueError("请选择相同市场的布局")
        if self.revision == 0 and self.action != "save":
            raise ValueError("请先保存一份布局")
        return self


def profiles(db: DuckDBClient, owner: str, market: Market, profile_id: str | None = None) -> list[Row]:
    clause = " AND profile_id=?" if profile_id else ""
    rows = db.fetchall_dicts(
        f"""SELECT profile_id,revision,recorded_at,payload FROM (
              SELECT *, row_number() OVER(PARTITION BY profile_id ORDER BY revision DESC) AS rn
              FROM user_workspace_profiles WHERE user_id=? AND market=? {clause}
            ) w WHERE rn<=? ORDER BY recorded_at DESC,revision DESC""",
        [owner, market, profile_id, 40] if profile_id else [owner, market, 1],
    )
    return [
        {
            **json.loads(r["payload"]),
            "profile_id": r["profile_id"],
            "revision": r["revision"],
            "saved": stamp(r["recorded_at"]),
        }
        for r in rows
    ]


def update_profile(db: DuckDBClient, owner: str, action: ProfileChange) -> Row:
    previous = profiles(db, owner, action.market, action.profile_id)
    conflict = HTTPException(409, "其他窗口已更新这份布局，请刷新版本或另存副本")
    if (previous[0]["revision"] if previous else 0) != action.revision:
        raise conflict
    if previous and action.action == "save" and previous[0]["action"] == "archive":
        raise conflict
    new = action.model_dump(exclude={"profile_id", "revision"}, exclude_none=True, exclude_unset=True)
    if action.action == "archive":
        if previous[0]["action"] == "archive":
            raise conflict
        new.update(layout=previous[0]["layout"], label=previous[0]["label"])
    if action.action == "restore" and not any(
        r["layout"] == new["layout"] and r["label"] == new["label"] for r in previous
    ):
        raise conflict
    created = db.execute_returning_one(
        """INSERT INTO user_workspace_profiles(user_id,market,profile_id,revision,payload,recorded_at)
           VALUES (?,?,?,?,?,?) ON CONFLICT(user_id,market,profile_id,revision) DO NOTHING RETURNING revision""",
        [
            owner,
            action.market,
            action.profile_id,
            action.revision + 1,
            json.dumps(new, ensure_ascii=False),
            utcnow(),
        ],
    )
    if not created:
        raise conflict
    write_audit_log(
        db,
        category="user_action",
        action="workspace_" + action.action,
        actor_user_id=owner,
        resource_type="workspace_layout",
        resource_id=action.profile_id,
        detail={"market": action.market, "revision": created["revision"]},
    )
    return created
