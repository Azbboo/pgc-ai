"""Inputs shared by daily evaluation, the live strip and the recorded decision."""

from __future__ import annotations

from typing import Any

from app.utils.math_safe import safe_float


def market_break_rate(bundle: Any, day: str) -> float | None:
    touched = [
        row for row in bundle.limits_by_date.get(day, {}).values()
        if row.get("limit_type") == "u"
        and "ST" not in str(row.get("name") or "").upper() and "退" not in str(row.get("name") or "")
    ]
    broken = sum(bool(row.get("is_break")) for row in touched)
    if broken:
        return round(100 * broken / len(touched), 1)
    # Some archives retain only sealed stocks. A missing broken pool alone does not prove 0%.
    rate = safe_float(bundle.emotion_by_date.get(day, {}).get("break_rate"), -1.0)
    if 0 <= rate <= 100:
        return round(rate, 1)
    seal = safe_float(bundle.pulse_by_date.get(day, {}).get("seal_rate"), -1.0)
    return round(100 - seal, 1) if 0 <= seal <= 100 else None


def has_main_source(flow: dict[str, Any] | None) -> bool:
    flags = str((flow or {}).get("source_flags") or "").strip().lower()
    return not flags or any(flag.strip() in {"l2", "kp"} for flag in flags.split(","))


def main_flow(flow: dict[str, Any] | None, amount_yi: Any) -> float | None:
    if not has_main_source(flow):
        return None
    amount = safe_float(amount_yi, 0.0)
    net = safe_float((flow or {}).get("main_net_yi"), float("nan"))
    return net if amount > 0 and abs(net) <= amount else None
