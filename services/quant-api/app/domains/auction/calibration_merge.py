"""Keep reliable observations when a later market snapshot is sparse."""

import json
from typing import Any, NamedTuple

from app.utils.auction_observations import value_of
from app.utils.math_safe import safe_pct_change

_FIELDS = ("open", "high", "close")


class NextBar(NamedTuple):
    returns: tuple
    observations: dict
    preserve: bool = False


def _positive(value):
    price = value_of(value)
    return price if price and price > 0 else None


def _valid_range(prices):
    opening, high, close = prices
    return high is None or all(x is None or high >= x - 1e-6 for x in (opening, close))


def _observations(existing, due):
    raw = existing.get("feature_vector_json")
    try:
        features = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    saved = features.get("t1_bar") if isinstance(features, dict) else None
    if not isinstance(saved, dict) or saved.get("trade_date") != due:
        return {}
    base = _positive(saved.get("prev_close"))
    if not base:
        return {}
    for field in _FIELDS:
        raw_price = _positive(saved.get(field))
        pct = safe_pct_change(raw_price, base) if raw_price else None
        if pct != value_of(existing.get(f"t1_{field}_pct")):
            return {}
    return saved


def merge_next_bar(existing: dict | None, bar: dict | None, due: str | None) -> NextBar:
    """Only complement raw observations from the same session and price basis."""
    existing, bar = existing or {}, bar or {}
    prior = tuple(value_of(existing.get(f"t1_{k}_pct")) for k in _FIELDS)
    saved = _observations(existing, due)
    if not _valid_range(prior):
        prior, saved = (None, None, None), {}
    complete = None not in prior
    previous = NextBar(prior, saved, complete)
    base = _positive(bar.get("prev_close"))
    if not base or not due:
        return previous

    current = {k: _positive(bar.get(k)) for k in _FIELDS}
    if None in current.values():
        if _positive(saved.get("prev_close")) == base:
            current = {k: value or _positive(saved.get(k)) for k, value in current.items()}
        elif complete:
            # No proof that a partial correction (including a legacy row) is comparable.
            return previous
        if complete and None in current.values():
            return previous
    if not _valid_range(current.values()):
        return previous
    returns = tuple(round(safe_pct_change(price, base), 2) if price else None for price in current.values())
    if not _valid_range(returns):
        return previous
    return NextBar(returns, dict(trade_date=due, prev_close=base, **current))


def settle_summary(
    *,
    settled: int,
    unchanged: int,
    pending: int,
    cal_needed: bool,
    has_settleable: bool,
    t0_day: str,
    t1_due_day: str | None,
    eligible: dict[str, int],
    excluded: dict[str, int],
    t0_s: int = 0,
    t0_m: int = 0,
    t1_s: int = 0,
    t1_m: int = 0,
) -> dict[str, Any]:
    state = (
        "pending_bars"
        if pending
        else "settled"
        if settled
        else "already_settled"
        if unchanged
        else "no_settleable_targets"
    )
    return {
        "settled": settled,
        "unchanged": unchanged,
        "pending_missing_bars": pending,
        "older_missing_bars": pending - t0_m - t1_m,
        "complete": pending == 0,
        "has_settleable": has_settleable,
        "calibration_needed": cal_needed,
        "outcome_state": state,
        "t0_day": t0_day,
        "t1_due_day": t1_due_day,
        "t0_eligible": eligible.get(t0_day, 0) + excluded.get(t0_day, 0),
        "t0_settled": t0_s,
        "t0_missing_bars": t0_m,
        "t0_missing_archive": int(eligible.get(t0_day, 0) == 0),
        "t0_excluded": excluded.get(t0_day, 0),
        "t1_eligible": eligible.get(t1_due_day or "", 0) + excluded.get(t1_due_day or "", 0),
        "t1_settled": t1_s,
        "t1_missing_bars": t1_m,
        "t1_missing_archive": int(bool(t1_due_day) and eligible.get(t1_due_day or "", 0) == 0),
        "t1_excluded": excluded.get(t1_due_day or "", 0),
    }
