"""Project continuous-session volume without changing observed quotes or limit orders."""

from datetime import datetime
from typing import Any

from app.utils.math_safe import safe_div, safe_float

_PACE = (0.12, 0.28, 0.42, 0.52, 0.60, 0.69, 0.78, 0.88, 1.00)


def ashare_volume_pace_fraction(now_cn: datetime) -> float:
    minute = now_cn.hour * 60 + now_cn.minute
    if minute < 570 or minute >= 900:
        return 1.0
    elapsed = min(120, minute - 570) + max(0, minute - 780)
    step, offset = divmod(elapsed, 30)
    return _PACE[step] + (_PACE[step + 1] - _PACE[step]) * offset / 30


def project_intraday_bars(
    bars_map: dict[str, dict[str, Any]], now_cn: datetime,
) -> tuple[dict[str, dict[str, Any]], float]:
    pace = ashare_volume_pace_fraction(now_cn)
    if pace >= 0.995:
        return bars_map, pace
    projected = {}
    for sym, bar in bars_map.items():
        vol = safe_float(bar.get("raw_vol", bar.get("vol")))
        amount = safe_float(bar.get("raw_amount_yi", bar.get("amount_yi")))
        projected[sym] = {
            **bar, "raw_vol": vol, "raw_amount_yi": amount,
            "vol": safe_div(vol, pace), "amount_yi": round(safe_div(amount, pace), 2),
            "is_volume_projected": True, "pace_fraction": round(pace, 3),
        }
    return projected, pace


def with_previous_day(source: dict[str, Any], day: str) -> dict[str, Any]:
    if source.get(day):
        return source
    previous = max((d for d, rows in source.items() if d < day and rows), default=None)
    return {**source, day: source[previous]} if previous else source
