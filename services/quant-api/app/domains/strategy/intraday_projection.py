"""Project continuous-session volume without changing observed quotes or limit orders."""

from datetime import datetime
from typing import Any

from app.utils.math_safe import safe_div, safe_float

_PACE = (0.12, 0.28, 0.42, 0.52, 0.60, 0.69, 0.78, 0.88, 1.00)
EARLY_PACE_FLOOR = 0.25
EARLY_RAW_AMOUNT_RATIO = 0.15


def ashare_volume_pace_fraction(now_cn: datetime) -> float:
    minute = now_cn.hour * 60 + now_cn.minute
    if minute < 570 or minute >= 900:
        return 1.0
    elapsed = min(120, minute - 570) + max(0, minute - 780)
    step, offset = divmod(elapsed, 30)
    return max(EARLY_PACE_FLOOR, _PACE[step] + (_PACE[step + 1] - _PACE[step]) * offset / 30)


def passes_early_raw_amount_floor(bar: dict[str, Any] | None, min_amount_yi: float) -> bool:
    """Protect early continuous-session scans (09:30-09:44) against tiny raw turnover."""
    if not bar or not bar.get("is_volume_projected") or not bar.get("early_session_guard"):
        return True
    if min_amount_yi <= 0.0:
        return True
    return safe_float(bar.get("raw_amount_yi"), 0.0) >= min_amount_yi * EARLY_RAW_AMOUNT_RATIO


def project_intraday_bars(
    bars_map: dict[str, dict[str, Any]], now_cn: datetime,
) -> tuple[dict[str, dict[str, Any]], float]:
    pace = ashare_volume_pace_fraction(now_cn)
    if pace >= 0.995:
        return bars_map, pace
    minute = now_cn.hour * 60 + now_cn.minute
    early_guard = 570 <= minute < 585
    projected = {}
    for sym, bar in bars_map.items():
        vol = safe_float(bar.get("raw_vol", bar.get("vol")))
        amount = safe_float(bar.get("raw_amount_yi", bar.get("amount_yi")))
        projected[sym] = {
            **bar, "raw_vol": vol, "raw_amount_yi": amount,
            "vol": safe_div(vol, pace), "amount_yi": round(safe_div(amount, pace), 2),
            "is_volume_projected": True, "pace_fraction": round(pace, 3),
            "early_session_guard": early_guard,
        }
    return projected, pace


def with_previous_day(source: dict[str, Any], day: str) -> dict[str, Any]:
    if source.get(day):
        return source
    previous = max((d for d, rows in source.items() if d < day and rows), default=None)
    return {**source, day: source[previous]} if previous else source
