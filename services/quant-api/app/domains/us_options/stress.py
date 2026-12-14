"""Pure replayable option stress comparisons. No reads from market state or user ledgers."""

from __future__ import annotations

from datetime import date
from typing import Literal, Self

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.us_options.lab_inputs import resolve_leg
from app.domains.us_options.schemas import UsLabLegInput
from app.engines.us_options.pricing_bsm import simulate_strategy_payoff


class FrozenInputs(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True, str_strip_whitespace=True)


class StressLeg(FrozenInputs):
    occ_symbol: str = Field(min_length=15, max_length=32)
    side: Literal["BUY", "SELL"]
    contracts: int = Field(ge=1, le=10000)
    entry_price: float = Field(gt=0, le=100000)
    iv: float = Field(ge=0.01, le=5)
    basis: Literal["chain", "assumed"]


class StressCandidate(FrozenInputs):
    name: str = Field(min_length=1, max_length=80)
    legs: list[StressLeg] = Field(min_length=1, max_length=32)


class StressCase(FrozenInputs):
    name: str = Field(min_length=1, max_length=32)
    move_pct: float = Field(ge=-95, le=300)
    iv_points: float = Field(ge=-200, le=200)
    days: int = Field(ge=0, le=3650)


class StressRequest(FrozenInputs):
    version: Literal["v1"]
    underlying: str = Field(pattern=r"^[A-Z.]{1,6}$")
    valuation_date: date
    spot: float = Field(gt=0, le=1_000_000)
    snapshot_id: str = Field(default="", max_length=40)
    source_label: str = Field(min_length=1, max_length=100)
    fee_per_contract: float = Field(ge=0, le=500)
    slippage_per_share: float = Field(ge=0, le=100)
    rate_pct: float = Field(ge=-10, le=50)
    candidates: list[StressCandidate] = Field(min_length=1, max_length=4)
    shocks: list[StressCase] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        for group in (self.candidates, self.shocks):
            if len({item.name for item in group}) != len(group):
                raise ValueError("方案及情景需分别命名")
        quote_values = {}
        for item in self.candidates:
            for leg in item.legs:
                if leg.basis != "chain":
                    continue
                if not self.snapshot_id:
                    raise ValueError("报价缺少快照，请改为假设")
                known = quote_values.setdefault(leg.occ_symbol, (leg.entry_price, leg.iv))
                if known != (leg.entry_price, leg.iv):
                    raise ValueError("同一快照内合约报价不一致")
        return self


class StressPoint(BaseModel):
    shock: str
    spot: float
    pnl: float | None
    delta: float | None
    vega: float | None
    reason: str | None = None


class StressResult(BaseModel):
    name: str
    premium: float
    roundtrip_cost: float
    days_to_first: int
    mixed_expiry: bool
    max_loss: float | None
    max_profit: float | None
    base_pnl: float
    points: list[StressPoint]


class StressResponse(BaseModel):
    inputs: StressRequest
    results: list[StressResult]


def compare(req: StressRequest) -> StressResponse:
    results = []
    rate = req.rate_pct / 100
    for candidate in req.candidates:
        legs = [
            resolve_leg(
                UsLabLegInput.model_validate(leg.model_dump(exclude={"basis"})),
                req.underlying,
                req.spot,
                rate,
                req.valuation_date,
            )
            for leg in candidate.legs
        ]
        days = min(leg.dte for leg in legs)
        mixed = len({leg.dte for leg in legs}) > 1
        cost = round(
            2 * sum(leg.contracts for leg in legs) * (req.fee_per_contract + 100 * req.slippage_per_share), 4
        )
        base = simulate_strategy_payoff(legs, [req.spot], r=rate, spot_current=req.spot)
        points = []
        for shock in req.shocks:
            price = round(req.spot * (1 + shock.move_pct / 100), 6)
            if price <= 0:
                raise HTTPException(422, "情景中的正股价过低，无法估值")
            unavailable = None
            if shock.days > days:
                unavailable = "超过首个到期日，缺少结算路径"
            elif any(leg.dte > shock.days and leg.iv + shock.iv_points / 100 <= 0 for leg in legs):
                unavailable = "调整后隐含波动率需大于零"
            if unavailable:
                points.append(
                    StressPoint(
                        shock=shock.name, spot=price, pnl=None, delta=None, vega=None, reason=unavailable
                    )
                )
                continue
            sim = simulate_strategy_payoff(
                legs,
                [price],
                iv_shift=shock.iv_points / 100,
                dte_offset=shock.days,
                r=rate,
                spot_current=price,
            )
            points.append(
                StressPoint(
                    shock=shock.name,
                    spot=price,
                    pnl=round(sim.tn_pnl[0] - cost, 2),
                    delta=round(sim.net_greeks.net_delta, 4),
                    vega=round(sim.net_greeks.net_vega, 4),
                )
            )
        results.append(
            StressResult(
                name=candidate.name,
                premium=round(base.net_entry_cost, 2),
                roundtrip_cost=round(cost, 2),
                days_to_first=int(days),
                mixed_expiry=mixed,
                max_loss=None if mixed or base.max_loss is None else round(max(0, cost - base.max_loss), 2),
                max_profit=None if mixed or base.max_profit is None else round(base.max_profit - cost, 2),
                base_pnl=round(base.tn_pnl[0] - cost, 2),
                points=points,
            )
        )
    return StressResponse(inputs=req, results=results)
