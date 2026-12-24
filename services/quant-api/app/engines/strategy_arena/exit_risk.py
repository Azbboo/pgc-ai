"""Risk levels fixed at the signal, before any subsequent execution prices are observed."""

from math import fsum, isclose
from typing import Any

from app.utils.math_safe import safe_float

from .board_scale import daily_scale
from .models import MarketHistoryBundle
from .signal_prices import original, through_signal


def exit_version_tag(
    version_tag: str | None, version_id: str | None = None, params: dict[str, Any] | None = None,
) -> str | None:
    """Only explicitly marked descendants on the v1 line inherit the original exit rules."""
    tag = version_tag or (version_id or "").partition("@")[2] or None
    if (not tag or tag.startswith(("v1.", "shadow-"))) and (params or {}).get("_exit_version_tag") == "v1.0":
        return "v1.0"
    return tag


def price_cmp(value: float, level: float) -> int:
    """A common adjustment factor must not turn equality into a crossing."""
    if isclose(value, level, rel_tol=1e-12):
        return 0
    return -1 if value < level else 1


def trailing_ma(bundle: MarketHistoryBundle, symbol: str, date_idx: int, ma_kind: str, fallback: float) -> float:
    """Use unrounded closes through the decision, with the rolling model's 121-session lookback."""
    history = bundle.bars_by_sym.get(symbol, {})
    period = int(ma_kind.removeprefix("ma"))
    closes = []
    for i in range(date_idx, max(-1, date_idx - 121), -1):
        close = safe_float(history.get(bundle.dates[i], {}).get("close"))
        if close > 0:
            closes.append(close)
            if len(closes) == period:
                break
    return fsum(closes) / len(closes) if closes else fallback


def risk_inputs(factors: dict[str, Any] | None) -> dict[str, Any]:
    """Preserve a frozen null ATR. Only a missing key allows a legacy recalculation."""
    return {k: factors[k] for k in ("struct_low", "atr_14_pct") if factors and k in factors}


def signal_atr_fraction(bundle: MarketHistoryBundle, symbol: str, signal_idx: int) -> float:
    """Mean true range / prior close in fractional units. Require 14 valid observations."""
    history = bundle.bars_by_sym.get(symbol, {})
    count = 0
    total = 0.0
    for i in range(signal_idx, -1, -1):
        bar = history.get(bundle.dates[i])
        if not bar:
            continue
        raw = original(bar)
        high, low, prior = (safe_float(raw.get(k)) for k in ("high", "low", "prev_close"))
        if low <= 0 or high < low or prior <= 0:
            continue
        total += (max(high, prior) - min(low, prior)) / prior
        count += 1
        if count == 14:
            return total / count
    return 0.0


def effective_hard_stop_pct(floor: float, atr_fraction: float | None, symbol: str) -> float:
    return max(floor, min(2.2 * safe_float(atr_fraction), daily_scale(symbol) / 10))


def platform_support(stats: dict[str, Any], *, neckline: bool = False) -> float:
    """The last five pre-breakout bars, expressed in the signal session's price units."""
    bars = through_signal([*stats["prev_bars"][-5:], stats["cur"]])
    if len(bars) < 2:
        return 0.0
    if neckline:
        ceiling = max(safe_float(b.get("high")) for b in bars[:-1])
        if 0 < ceiling < safe_float(bars[-1].get("close")):
            return ceiling
    return min(safe_float(b.get("low")) for b in bars[:-1])


def capped_support(support: Any, entry: float) -> float:
    return max(0.0, min(safe_float(support), entry * 0.985))
