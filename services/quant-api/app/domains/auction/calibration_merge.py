"""Keep reliable observations when a later market snapshot is sparse."""

from typing import Any

from app.utils.auction_observations import value_of
from app.utils.math_safe import safe_pct_change


def merge_next_bar(existing: dict | None, bar: dict | None) -> tuple:
    bar = bar or {}
    existing = existing or {}
    base = value_of(bar.get("prev_close")) or 0
    # An ex-rights reference can differ from the previous session close.
    # Without it no incoming numerator can establish a new return.
    merged = []
    for field in ("open", "high", "close"):
        current = value_of(bar.get(field))
        prior = value_of(existing.get(f"t1_{field}_pct"))
        merged.append(
            round(safe_pct_change(current, base), 2) if current and current > 0 and base > 0 else prior
        )
    return tuple(merged)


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
