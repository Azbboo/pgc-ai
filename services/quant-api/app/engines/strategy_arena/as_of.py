"""Select the last observable revision without changing a shared multi-day bundle."""

from bisect import bisect_right
from dataclasses import replace
from typing import TypeVar

from app.engines.strategy_arena.models import MarketHistoryBundle

T = TypeVar("T")


class Revisions(dict[str, T]):
    """Dictionary-compatible last values plus sparse chronological changes per symbol."""

    def __init__(self):
        super().__init__()
        self.history: dict[str, list[tuple[str, T]]] = {}

    def record(self, symbol: str, day: str, item: T) -> None:
        self.history.setdefault(symbol, []).append((day, item))
        self[symbol] = item

    def at(self, day: str) -> dict[str, T]:
        result = {}
        for symbol, changes in self.history.items():
            i = bisect_right(changes, day, key=lambda pair: pair[0])
            if i:
                result[symbol] = changes[i - 1][1]
        return result


def industries_on(bundle: MarketHistoryBundle, day: str) -> dict[str, str]:
    industries = bundle.industry_map
    current = industries.at(day) if isinstance(industries, Revisions) else dict(industries)
    for symbol, sectors in bundle.symbol_sectors_by_date.get(day, {}).items():
        labels = {
            s["sector_code"]: s["sector_name"]
            for s in sectors
            if s.get("level") == "INDUSTRY" and s.get("sector_name")
        }
        if len(labels) == 1:
            current[symbol] = next(iter(labels.values()))
    return current


def on_date(bundle: MarketHistoryBundle, day: str) -> MarketHistoryBundle:
    risks = bundle.fundamental_risk_by_sym
    industries = bundle.industry_map
    if not isinstance(risks, Revisions) and not isinstance(industries, Revisions):
        return bundle
    return replace(
        bundle,
        industry_map=industries_on(bundle, day),
        fundamental_risk_by_sym=risks.at(day) if isinstance(risks, Revisions) else risks,
    )
