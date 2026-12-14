"""Next-session ordinary trigger and priority across both anomaly thresholds."""

from __future__ import annotations

from decimal import ROUND_CEILING, Decimal
from typing import TYPE_CHECKING, Any, Literal

from app.utils.math_safe import safe_float, safe_pct_change

if TYPE_CHECKING:
    from app.engines.anomaly_space_engine import BoardSpec, SafetyMode

Urgency = Literal["CRITICAL_SEVERE", "IMMINENT_3D", "WATCH_CONTROL", "SAFE"]


def _ordinary_window(
    bars: list[dict[str, Any]],
    threshold: float,
    mode: SafetyMode,
    assumed_index_pct: float,
) -> tuple[float, float]:
    """Compare tomorrow against each of the last three closes, including today's close."""
    if not bars:
        return 0.0, 0.0

    def multiplier(pct: float) -> Decimal:
        return Decimal(1) if mode == "SIMPLE" else 1 + Decimal(str(safe_float(pct))) / 100

    # Compound only the applicable daily changes. Dividing long floating-point
    # index paths can turn an exact cent into a spurious extra cent on ceiling.
    future = multiplier(assumed_index_pct)
    index = Decimal(1)
    ratio = Decimal(str(threshold)) / 100
    last = Decimal(str(bars[-1]["close"]))
    candidates, deviations = [], []
    for offset, bar in enumerate(reversed(bars[-3:])):
        base = Decimal(str(bar["close"]))
        if base > 0:
            candidates.append(base * (ratio + index * future))
            if offset:
                deviations.append((last / base - index) * 100)
        index *= multiplier(bar["bench_pct"])

    trigger = min(candidates, default=Decimal(0))
    cents = (trigger * 100).to_integral_value(rounding=ROUND_CEILING)
    return safe_float(max(deviations, default=0)), max(0.0, safe_float(cents / 100))


def anomaly_urgency(
    spec: BoardSpec,
    bars: list[dict[str, Any]],
    mode: SafetyMode,
    assumed_index_pct: float,
    *,
    t1: dict[str, Any] | None = None,
    room_pct: float = 100.0,
    ord_risk: str = "SAFE",
) -> dict[str, Any]:
    dev, price = _ordinary_window(bars, spec.ord_3d_pct, mode, assumed_index_pct)
    pct = safe_pct_change(price, bars[-1]["close"]) if price and bars else 0.0
    tomorrow = t1 or {}
    ordinary = 0 < price <= tomorrow.get("limit_up_price", 0)
    severe = tomorrow.get("status") in ("PARTIAL", "NO_ROOM", "TRIGGERED")
    effective = min((p for p in (pct, tomorrow.get("trigger_pct", 0.0)) if p > 0), default=0.0)
    level: Urgency = "SAFE"
    reason = "两道异动红线余量充足" if t1 else "历史行情不足，暂无法判断异动风险"
    if severe or room_pct <= 12 or ord_risk == "DANGER":
        level = "CRITICAL_SEVERE"
        if severe:
            reason = (
                f"明日涨停即触严重异动，压线上限 {tomorrow['max_safe_pct']:+.2f}%"
                f"（{tomorrow['safe_cap_price']:.2f}元）"
            )
        elif ord_risk == "DANGER":
            reason = "近10日常规异动次数已接近严重异动红线"
        else:
            reason = f"距严重异动红线仅余 {room_pct:.1f} 个百分点"
    elif ordinary:
        level = "IMMINENT_3D"
        reason = f"明日收盘达 {price:.2f} 元（{pct:+.2f}%）触发3日常规异动"
    elif room_pct <= 28 or 0 < pct <= spec.limit_ratio * 100 + 5 or ord_risk == "WATCH":
        level = "WATCH_CONTROL"
        if room_pct <= 28:
            reason = f"距严重异动红线余 {room_pct:.1f} 个百分点，留意控异动"
        elif ord_risk == "WATCH":
            reason = "近10日常规异动频繁，留意控异动"
        else:
            reason = f"近两日最大偏离 {dev:+.2f}%，临近3日常规异动红线"

    return {
        "ord_3d_threshold_pct": spec.ord_3d_pct,
        "dev_2d_pct": round(dev, 2),
        "ord_t1_trigger_price": price,
        "ord_t1_trigger_pct": pct,
        "ord_triggers_on_limit_up": ordinary,
        "severe_triggers_on_limit_up": severe,
        "urgency_level": level,
        "urgency_reason": reason,
        "effective_trigger_pct": effective,
    }
