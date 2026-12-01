"""Safe financial math utilities protecting against zero-division, NaN, and Infinity."""

from __future__ import annotations

import math
from collections.abc import Iterable


def safe_float(val: object, default: float = 0.0) -> float:
    """Convert any value to a finite float, defaulting on None/NaN/Inf."""
    if val is None:
        return default
    try:
        f = float(val)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if math.isnan(f) or math.isinf(f):
        return default
    return f


def safe_div(numerator: float, denominator: float, default: float = 0.0) -> float:
    """Division guaranteed to never raise ZeroDivisionError or produce NaN/Inf."""
    num = safe_float(numerator, 0.0)
    den = safe_float(denominator, 0.0)
    if abs(den) < 1e-12:
        return default
    res = num / den
    if math.isnan(res) or math.isinf(res):
        return default
    return res


def safe_pct_change(current: float, previous: float, default: float = 0.0) -> float:
    """Return percentage change ((current - previous) / previous) * 100 safely."""
    cur = safe_float(current, 0.0)
    prev = safe_float(previous, 0.0)
    if abs(prev) < 1e-12:
        return default
    return round(((cur - prev) / prev) * 100.0, 2)


def safe_mean(values: Iterable[float], default: float = 0.0) -> float:
    """Compute arithmetic mean safely on possibly empty or dirty iterables."""
    clean = [safe_float(v) for v in values if v is not None]
    if not clean:
        return default
    return safe_div(sum(clean), float(len(clean)), default)


def clamp(value: float, low: float, high: float) -> float:
    """Clamp value into [low, high] safely."""
    v = safe_float(value, low)
    return max(low, min(high, v))
