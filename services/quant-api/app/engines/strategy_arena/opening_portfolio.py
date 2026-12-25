"""Backwards-compatible opening-only interface to the shared cash ledger."""

from typing import Any

from .models import MarketHistoryBundle
from .slot_portfolio import simulate_multiday_slot_portfolio

Row = dict[str, Any]


def simulate_openings(bundle: MarketHistoryBundle, timeline: list[str], groups: dict[str, list[Row]],
                      limit: int, cost_pct: float) -> tuple[float, float, float, float, list[Row]]:
    orders = {day: [dict(p, entry_mode=p.get("entry_mode") or "AUCTION_OPEN") for p in batch]
              for day, batch in groups.items()}
    result = simulate_multiday_slot_portfolio(bundle, timeline, orders, max_slots=limit, cost_pct=cost_pct)
    return (result["eq_disc"], result["max_dd_disc"], result["eq_raw"], result["max_dd_raw"], result["equity_curve"])
