"""Rank eligible records before applying a display or persistence limit."""

from typing import Any

from app.utils.math_safe import safe_float

_GRADE_ORDER = {"S": 0, "A": 1, "B": 2, "AVOID": 3}


def best_picks(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique = {}
    for row in sorted(
        rows,
        key=lambda r: (
            _GRADE_ORDER.get(r.get("grade"), 4),
            -safe_float(r.get("composite_score")),
        ),
    ):
        sym = str(row.get("symbol") or "").strip().upper()
        if sym:
            unique.setdefault((str(row.get("trade_date"))[:10], sym), {**row, "symbol": sym})
    return list(unique.values())
