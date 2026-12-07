"""Pluggable strategy registry dispatching evaluate_strategy_on_date cleanly."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.engines.strategy_arena.evaluators_breakout import (
    eval_first_board,
    eval_first_board_pullback,
    eval_vol_breakout,
)
from app.engines.strategy_arena.evaluators_momentum import (
    eval_broken_board_rebound,
    eval_hotmoney_resonance,
    eval_mainline_leader_dip,
    eval_weak_to_strong,
)
from app.engines.strategy_arena.models import (
    EvalContext,
    MarketHistoryBundle,
    _industry_zt_counts_on_date,
    derive_emotion_stage_from_pulse,
)

STRATEGY_EVALUATORS: dict[str, Callable[[EvalContext], list[dict[str, Any]]]] = {
    "vol_breakout": eval_vol_breakout,
    "first_board": eval_first_board,
    "first_board_pullback": eval_first_board_pullback,
    "mainline_leader_dip": eval_mainline_leader_dip,
    "weak_to_strong": eval_weak_to_strong,
    "hotmoney_resonance": eval_hotmoney_resonance,
    "broken_board_rebound": eval_broken_board_rebound,
}


def evaluate_strategy_on_date(
    bundle: MarketHistoryBundle,
    strategy_id: str,
    params: dict[str, Any],
    trade_date: str,
    *,
    limit: int = 45,
) -> list[dict[str, Any]]:
    """Run one registered strategy deterministically on `trade_date` using ONLY data `<= trade_date`."""
    date_idx = bundle.date_to_idx.get(trade_date)
    if date_idx is None:
        return []

    day_bars = bundle.bars_by_date.get(trade_date, [])
    if not day_bars:
        return []

    pulse = bundle.pulse_by_date.get(trade_date)
    prev_pulse = bundle.pulse_by_date.get(bundle.dates[date_idx - 1]) if date_idx > 0 else None
    stage_key, temp = derive_emotion_stage_from_pulse(pulse, prev_pulse)

    blocked_stages = set(params.get("blocked_stages") or [])
    if stage_key in blocked_stages:
        return []

    evaluator = STRATEGY_EVALUATORS.get(strategy_id)
    if evaluator is None:
        return []

    ctx = EvalContext(
        bundle=bundle,
        params=params,
        trade_date=trade_date,
        date_idx=date_idx,
        day_bars=day_bars,
        stage_key=stage_key,
        temp=temp,
        lims_today=bundle.limits_by_date.get(trade_date, {}),
        ind_zt_map=_industry_zt_counts_on_date(bundle, trade_date),
        max_meta_pct=int(params.get("max_meta_pct", 70)),
    )
    picks = evaluator(ctx)
    picks.sort(key=lambda x: (-x["score"], -x["amount_yi"]))
    for idx, p in enumerate(picks[:limit], start=1):
        p["rank_idx"] = idx
    return picks[:limit]
