"""Select the last observable revision without changing a shared multi-day bundle."""

from bisect import bisect_right
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import replace
from types import MappingProxyType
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


class _RiskRow(Mapping):
    """Copy nested disclosure tags only if a caller actually requests them."""

    __slots__ = ("_data",)

    def __init__(self, data):
        self._data = data

    def __len__(self):
        return len(self._data)

    def __iter__(self):
        return iter(self._data)

    def __getitem__(self, key):
        value = self._data[key]
        return deepcopy(value) if isinstance(value, (dict, list)) else value

    def get(self, key, default=None):
        return self[key] if key in self._data else default


def industries_on(bundle: MarketHistoryBundle, day: str) -> Mapping[str, str]:
    industries = bundle.industry_map
    cache = bundle.eval_cache
    active = (cache.accepts(bundle) and industries is cache.industries
              and bundle.symbol_sectors_by_date is cache.sectors)
    if active and day in cache.industries_by_day:
        return cache.industries_by_day[day]
    current = industries.at(day) if isinstance(industries, Revisions) else dict(industries)
    for symbol, sectors in bundle.symbol_sectors_by_date.get(day, {}).items():
        labels = {
            s["sector_code"]: s["sector_name"]
            for s in sectors
            if s.get("level") == "INDUSTRY" and s.get("sector_name")
        }
        if len(labels) == 1:
            current[symbol] = next(iter(labels.values()))
    if active:
        last = next(reversed(cache.industries_by_day.values()), None)
        cache.industries_by_day[day] = last if last == current else MappingProxyType(current)
        return cache.industries_by_day[day]
    return current


def on_date(bundle: MarketHistoryBundle, day: str) -> MarketHistoryBundle:
    risks = bundle.fundamental_risk_by_sym
    industries = bundle.industry_map
    if not isinstance(risks, Revisions) and not isinstance(industries, Revisions):
        return bundle
    cache = bundle.eval_cache
    if isinstance(risks, Revisions):
        if cache.accepts(bundle) and risks is cache.risks:
            if day not in cache.fund_risk_by_day:
                cache.fund_risk_by_day[day] = MappingProxyType(
                    {sym: _RiskRow(row) for sym, row in risks.at(day).items()}
                )
            risks = cache.fund_risk_by_day[day]
        else:
            risks = risks.at(day)
    return replace(
        bundle,
        industry_map=industries_on(bundle, day),
        fundamental_risk_by_sym=risks,
    )
