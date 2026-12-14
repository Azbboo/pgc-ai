"""Separate breadth, medium-term trend, turnover mix and observed net flows."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Literal

from pydantic import BaseModel, FiniteFloat


class StyleGroup(BaseModel):
    side: Literal["high", "middle", "low"]
    size: int
    advancing: int
    tested: int
    above: int
    share: FiniteFloat
    prior_share: FiniteFloat
    flow_count: int
    flow: FiniteFloat | None
    flow_pct: FiniteFloat | None


class StyleSplit(BaseModel):
    eligible: int
    groups: list[StyleGroup]


class MarketStylePoint(BaseModel):
    day: str
    archived: bool
    published_at: str | None
    size: int
    advancing: int
    declining: int
    tested: int
    above: int
    limit_up: int | None
    limit_down: int | None
    boards: int | None
    turnover: StyleSplit
    capitalization: StyleSplit


class MarketStyle(BaseModel):
    day: str
    state: Literal["ready", "missing", "pending", "closed", "unknown"]
    points: list[MarketStylePoint | None]
    days: list[str]


@dataclass(slots=True)
class Observation:
    change: float
    amount: float | None
    prior: float | None
    trend: bool | None
    turnover: float | None
    capitalization: float | None
    net: float | None


def _group(side: Literal["high", "middle", "low"], names: list[Observation],
           total: float, prior: float) -> StyleGroup:
    today = sum(x.amount or 0 for x in names)
    flows = [x.net for x in names if x.net is not None]
    net = sum(flows)
    complete = bool(names) and len(names) == len(flows)
    return StyleGroup(
        side=side, size=len(names),
        advancing=sum(x.change > 0 for x in names),
        tested=sum(x.trend is not None for x in names),
        above=sum(x.trend is True for x in names),
        share=round(today / total * 100, 3), prior_share=round(sum(x.prior or 0 for x in names) / prior * 100, 3),
        flow_count=len(flows), flow=round(net, 3) if flows and isfinite(net) else None,
        flow_pct=round(net / today * 100, 3) if complete and today > 0 and isfinite(net) else None,
    )


def split(rows: list[Observation], field: Literal["turnover", "capitalization"]) -> StyleSplit:
    # Freeze groups before the selected session, and compare the same symbols
    # on both dates. Ties at a boundary stay together, never split by ticker.
    pool = [r for r in rows if r.amount and r.prior and getattr(r, field)]
    values = sorted(getattr(r, field) for r in pool)
    result = StyleSplit(eligible=len(pool), groups=[])
    cut = len(pool) // 3
    if not cut:
        return result
    low, high = values[cut-1], values[-cut]
    if low >= high:
        return result
    total = sum(r.amount or 0 for r in pool)
    prior = sum(r.prior or 0 for r in pool)
    if not all(isfinite(x) and x > 0 for x in (total, prior)):
        return result
    largest, center, smallest = [], [], []
    for row in pool:
        value = getattr(row, field)
        (largest if value >= high else smallest if value <= low else center).append(row)
    result.groups = [_group("high", largest, total, prior), _group("middle", center, total, prior),
                     _group("low", smallest, total, prior)]
    return result


def above_average(factors: list[float | None]) -> bool | None:
    """Compare the close to 20 normalised closes using 19 consecutive close/prev_close ratios."""
    if len(factors) != 19:
        return None
    cumulative = total = 1.0
    for factor in reversed(factors):
        if not factor or factor <= 0 or not isfinite(factor):
            return None
        cumulative /= factor
        total += cumulative
        if not isfinite(total) or not cumulative:
            return None
    return total < 20
