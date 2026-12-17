"""Prior-session features shared by the auction matrix and historical evaluations."""

from typing import Any

from app.engines.strategy_arena.models import MarketHistoryBundle
from app.engines.strategy_arena.stock_dna import is_bar_broken_board, is_bar_sealed_limit_up
from app.utils.math_safe import safe_float, safe_mean


def benchmark_regime(bundle: MarketHistoryBundle, idx: int) -> tuple[str, bool]:
    closes = []
    for day in bundle.dates[max(0, idx - 20):idx]:
        close = safe_float(bundle.benchmark_by_date.get(day, {}).get("000300.SH", {}).get("close"))
        if close > 0:
            closes.append(close)
    if len(closes) < 10:
        return "NEUTRAL", False
    ma10 = safe_mean(closes[-10:])
    above = closes[-1] >= ma10
    if len(closes) < 20:
        return "NEUTRAL", above
    ma20 = safe_mean(closes)
    if closes[-1] < min(ma10, ma20):
        return "BEAR", above
    if closes[-1] > max(ma10, ma20):
        return "BULL", above
    return "NEUTRAL", above


def prior_board(bundle: MarketHistoryBundle, sym: str, idx: int) -> dict[str, Any]:
    bars = bundle.bars_by_sym.get(sym, {})

    def state(i: int) -> tuple[bool, bool]:
        if i < 0:
            return False, False
        day = bundle.dates[i]
        bar = bars.get(day, {})
        lp = bundle.limits_by_date.get(day, {}).get(sym)
        return is_bar_sealed_limit_up(sym, bar, lp), is_bar_broken_board(sym, bar, lp)

    sealed, broken = state(idx - 1)
    sealed2, broken2 = state(idx - 2)
    day = bundle.dates[idx - 1]
    lp = bundle.limits_by_date.get(day, {}).get(sym) or {}
    boards = int(safe_float(lp.get("limit_times"))) if sealed else 0
    if sealed and not boards:
        boards = 1
        for i in range(idx - 2, max(-1, idx - 41), -1):
            if not state(i)[0]:
                break
            boards += 1
    return {
        "prev_boards": boards, "prev_is_broken": broken, "prev2_is_broken": broken2,
        "prev_was_duanban": not sealed and (broken or sealed2),
        "prev_pct_chg": bars.get(day, {}).get("pct_chg"),
    }


def is_two_day_zt_reclaim(bundle: MarketHistoryBundle, sym: str, idx: int) -> bool:
    """Last close above its 5-session average after a seal in the last 20 sessions."""
    if idx < 5:
        return False
    history = bundle.bars_by_sym.get(sym, {})
    recent = bundle.dates[idx - 5:idx]
    if safe_float(history.get(recent[-1], {}).get("pct_chg")) <= 1.5:
        return False
    closes = [safe_float(history.get(day, {}).get("close")) for day in recent]
    if min(closes) <= 0 or closes[-1] < safe_mean(closes):
        return False
    return any(
        is_bar_sealed_limit_up(sym, history.get(day, {}), bundle.limits_by_date.get(day, {}).get(sym))
        for day in bundle.dates[max(0, idx - 20):idx]
    )
