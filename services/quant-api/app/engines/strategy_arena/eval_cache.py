"""Read-only market inputs shared only inside one evolution track."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Mapping
from dataclasses import replace
from struct import Struct
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from app.domains.strategy.compact_rows import BarRow

if TYPE_CHECKING:
    from .models import MarketHistoryBundle


class _PrefixDateMap(Mapping):
    """A suspended session has no entry. The next trade is never visible."""

    __slots__ = ("_data", "_cutoff")

    def __init__(self, data, cutoff):
        self._data = data
        self._cutoff = cutoff

    def __getitem__(self, day):
        if day > self._cutoff:
            raise KeyError(day)
        return MappingProxyType(self._data[day])

    def get(self, day, default=None):
        bar = self._data.get(day) if day <= self._cutoff else None
        return MappingProxyType(bar) if bar is not None else default

    def __contains__(self, day):
        return day <= self._cutoff and day in self._data

    def __iter__(self):
        return (d for d in self._data if d <= self._cutoff)

    def __len__(self):
        return sum(1 for _ in self)

    def __bool__(self):
        return any(d <= self._cutoff for d in self._data)


class DecisionBars(Mapping):
    """Only this projection may share precomputed values with the settlement tape."""

    __slots__ = ("_data", "source", "day", "daily")

    def __init__(self, source, changed, day, daily):
        self.source = source
        self.day = day
        self.daily = daily
        self._data = source | changed

    def __getitem__(self, key):
        return self._data[key]

    def get(self, key, default=None):
        return self._data.get(key, default)

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)


# Keep binary64 values exactly, without retaining 13 Python floats per stock/day.
_SCALARS = ("ma5", "ma10", "ma20", "ma60", "ma120", "avg_vol20", "vol_mult_5d",
            "trend_5d_pct", "ret_20d_pct", "ret_60d_pct", "high_60d", "atr_14_pct", "pre_10d_pct", "bar_depth")
_FIELDS = ("trade_date", "cur", "prev_bar", "prev_bars", "hist", *_SCALARS)
_INDEX = MappingProxyType({name: i for i, name in enumerate(_SCALARS)})
_FORMAT = Struct("=13dB")


class _RollingStatsView(Mapping):
    __slots__ = ("_values", "_dates", "_bars", "_idx", "_scalars")

    def __init__(self, values, dates, bars, idx):
        self._values, self._dates, self._bars, self._idx = values, dates, bars, idx
        self._scalars = _FORMAT.unpack(values[3])

    @staticmethod
    def compact(stats):
        return (stats["trade_date"], stats["cur"], stats["prev_bar"],
                _FORMAT.pack(*(stats[k] for k in _SCALARS)))

    def __getitem__(self, name):
        day, cur, prev, _ = self._values
        if name == "trade_date":
            return day
        if name in ("cur", "prev_bar"):
            row = cur if name == "cur" else prev
            return MappingProxyType(row) if row is not None else None
        if name in ("hist", "prev_bars"):
            dates = self._dates[max(0, self._idx - 120):self._idx + 1]
            hist = [(d, MappingProxyType(b)) for d in dates if (b := self._bars.get(d)) is not None]
            return hist if name == "hist" else [b for _, b in hist[:-1]]
        return self._scalars[_INDEX[name]]

    def __iter__(self):
        return iter(_FIELDS)

    def __len__(self):
        return len(_FIELDS)


class BundleEvalCache:
    """Default bundles are mutable and never cached. Bind only a private read-only batch."""

    def __init__(self, source: MarketHistoryBundle | None = None):
        self.enabled = source is not None
        if source is None:
            return
        # Strong references prevent id reuse. Never keep the bundle itself.
        self.bars = source.bars_by_sym
        self.daily = source.bars_by_date
        self.dates = source.dates
        # Truncating the calendar before creating a batch need not truncate the tape.
        self.latest = self.dates[-1] if self.dates else ""
        for history in self.bars.values():
            last = history.get(self.latest)
            if last is None:
                last = history.get(max((d for d in history if d <= self.latest), default=""))
            if last is not None and last.get("qfq_ratio", 1.) != 1.:
                self.latest = ""
                break
        self.date_to_idx = source.date_to_idx
        self.limits = source.limits_by_date
        self.capital = source.capital_flow_by_date
        self.etfs = source.etf_flow_by_date
        self.industries = source.industry_map
        self.sectors = source.symbol_sectors_by_date
        self.risks = source.fundamental_risk_by_sym
        self.split_symbols = None
        self.qfq_epochs = {}
        self.rolling_stats = {}
        self.board_ranks = {}
        self.etf_ranks_by_day = {}
        self.industries_by_day = {}
        self.fund_risk_by_day = {}
        self.dna_cache: dict[tuple[int, str, str], dict[str, Any]] = {}
        self.chan_signals = {}
        self.breakout_pullback = {}

    def accepts(self, bundle):
        if (not self.enabled or bundle.intraday_day or bundle.intraday_fallbacks
                or bundle.dates is not self.dates or bundle.date_to_idx is not self.date_to_idx):
            return False
        bars = bundle.bars_by_sym
        if bars is self.bars:
            return bundle.bars_by_date is self.daily and bundle.decision_anchor in ("", self.latest)
        return (
            isinstance(bars, DecisionBars) and bars.source is self.bars and bars.day == bundle.decision_anchor
            and bars.daily is bundle.bars_by_date
        )

    def _index_splits(self):
        result = {}
        for sym, history in self.bars.items():
            starts, ends = [], []
            previous = None
            for d in sorted(history):
                ratio = history[d].get("qfq_ratio", 1.)
                if ratio != previous:
                    starts.append(d)
                    ends.append(d)
                    previous = ratio
                else:
                    ends[-1] = d
            if ends and (len(ends) > 1 or previous != 1.):
                result[sym] = starts, ends
        return result

    def prefixes(self, day):
        from .signal_prices import through_signal

        # apply_dynamic_qfq_to_bars anchors every last observed bar at 1.
        if day and day == self.latest:
            return {}
        if self.split_symbols is None:
            self.split_symbols = self._index_splits()
        changed = {}
        for sym, (starts, ends) in self.split_symbols.items():
            i = bisect_left(ends, day)
            if i == len(ends) or day < starts[i]:
                i -= 1  # trading halt, still on the preceding scale
            history = self.bars[sym]
            if i < 0 or history[ends[i]].get("qfq_ratio", 1.) == 1.:
                continue
            key = sym, i
            epoch = self.qfq_epochs.get(key)
            if epoch is None:
                dates = sorted(d for d in history if d <= ends[i])
                # Use the same backward multiplication order, never divide cumulative factors.
                rows = through_signal([history[d] for d in dates])
                epoch = {d: BarRow.from_decision(row) for d, row in zip(dates, rows, strict=True)}
                self.qfq_epochs[key] = epoch
            changed[sym] = _PrefixDateMap(epoch, day)
        return changed


def evolution_batch(bundle: MarketHistoryBundle) -> MarketHistoryBundle:
    """A separate cache per invocation, including concurrent runs on the same source."""
    if (bundle.intraday_day or bundle.intraday_fallbacks or bundle.decision_anchor
            or any(rows and rows[0].get("is_volume_projected") for rows in bundle.bars_by_date.values())):
        return bundle
    return replace(bundle, eval_cache=BundleEvalCache(bundle))
