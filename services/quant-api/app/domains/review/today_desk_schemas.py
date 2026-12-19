"""Owner-scoped morning desk contracts."""

from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Field, model_validator

from .plan_versions import Id, PlanInput, Price
from .response_schemas import PlanVersion


class TodayPlanLevels(PlanInput):
    low: Price | None = None
    high: Price | None = None
    stop: Price | None = None
    target: Price | None = None
    planned_pct: Annotated[int, Field(strict=True, ge=0, le=100)] | None = None
    note: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.low and self.high and self.low > self.high:
            raise ValueError("观察下沿不能高于上沿")
        if self.stop and any(self.stop >= v for v in (self.low, self.high, self.target) if v):
            raise ValueError("防守价必须低于观察区间和目标价")
        if self.target and any(self.target <= v for v in (self.low, self.high) if v):
            raise ValueError("目标价必须高于观察区间")
        return self


class TodayPlanEdit(TodayPlanLevels):
    expected_version: str = Field(min_length=1, max_length=128)


class FormalPlanRef(PlanInput):
    plan_id: Id
    revision: int = Field(gt=0, le=2**63 - 1)


class TodayPlanQuickAdd(TodayPlanLevels):
    symbols: list[Annotated[str, Field(max_length=16)]] = Field(min_length=1, max_length=20)
    origin_tag: str = Field(default="手动秒加", max_length=32)


Decision = Literal["confirm", "dismiss"]


class TodayPlanDecision(PlanInput):
    decision: Decision
    pick_id: str = Field(min_length=1, max_length=256)


class TodayPlanMutationReceipt(BaseModel):
    symbols: list[str]
    message: str
    has_formal_plan: bool = False
    formal_plan_id: str | None = None
    plan_status: str | None = None


class TodayPlanItem(BaseModel, allow_inf_nan=False):
    symbol: str
    name: str
    tier: Literal["formal", "ai_pending", "watch"]
    origin_label: str
    sources: list[str]
    added_at: str | None
    industry: str = ""
    in_sop_picks: bool = False
    alerts_mounted: bool = False
    formal_plan_id: str | None = None
    formal_revisions: list[FormalPlanRef] = Field(default_factory=list)
    watch_version: str | None = None
    needs_rejoin: bool = Field(
        default=False, description="原观察已结案或已忽略，需先显式重新加入今日观察后方可编辑价位"
    )
    ai_pick_id: str | None = None
    book: PlanVersion | None = None
    selection: dict[str, Any] | None = None
    note: str = ""
    low: float | None = None
    high: float | None = None
    stop: float | None = None
    target: float | None = None
    planned_pct: float | None = None
    auc_pct_chg: float | None = None
    m_price: float | None = None
    auc_amt_yi: float | None = None
    auc_vol_ratio: float | None = None
    seal_state: str | None = None
    tail_pattern: str | None = None
    tail_label: str | None = None
    tail_hard_block: bool = False
    tail_summary: str | None = None
    auction_warning: bool = False
    cur_price: float | None = None
    cur_pct_chg: float | None = None
    after_auc_pct: float | None = None
    quote_status: str = "PRE_OPEN"
    trigger_position: Literal["defense", "target", "inside", "above", "below", "unpriced", "waiting"]
    trigger_label: str
    dist_to_trigger_pct: float | None


class TodayPlanSummary(BaseModel):
    total: int
    formal_count: int
    watch_count: int
    ai_pending_count: int
    auction_ready_count: int
    alert_count: int


class TodayPlanDeskPayload(BaseModel):
    trade_date: str
    auction_phase: str
    auction_phase_label: str
    summary: TodayPlanSummary
    items: list[TodayPlanItem]
