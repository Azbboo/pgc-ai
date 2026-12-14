"""Aligned sector observations. Missing sessions break a cumulative return series."""
from __future__ import annotations

from typing import Any

Row = dict[str, Any]


def trailing_returns(daily: dict[str, float], days: list[str]) -> list[float]:
    """Adjacent archived indices can have different base dates. Chain their daily returns."""
    start = len(days)
    while start and days[start - 1] in daily:
        start -= 1
    running = 1.0
    points = []
    for i, day in enumerate(days[start:]):
        if i:
            running *= 1 + daily[day] / 100
        points.append(round((running - 1) * 100, 2))
    return points


def comparison(day_map: dict[str, Row], dates: list[str]) -> Row:
    running: float | None = 1.0
    returns: list[float | None] = []
    flows, rows = [], []
    for i, day in enumerate(dates):
        row = day_map.get(day)
        if not row:
            running = None
            returns.append(None)
            flows.append(None)
            rows.append(None)
            continue
        if i and running is not None:
            running *= 1 + row["avg_pct"] / 100
        returns.append(round((running - 1) * 100, 2) if running is not None else None)
        flows.append(round(row["mf_net_yi"], 2) if row["has_mf"] else None)
        rows.append({
            "day": day, "change": row["avg_pct"], "share": row["mkt_amt_share_pct"],
            "rank": row["rank_today"], "breadth": row["red_ratio_pct"],
            "phase": row["phase"], "archived": row.get("archived", False),
        })
    return {
        "cum_series": returns, "mf_series": flows, "observations": rows,
        "cum_window_pct": returns[-1] if returns and len(returns) > 1 else None,
    }
