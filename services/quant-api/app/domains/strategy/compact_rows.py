"""Memory-compact ``__slots__`` mapping rows for high-cardinality market history tables.

Replaces per-row Python ``dict`` hash tables (464 B each for 11..18 keys) with slotted
``MutableMapping`` instances (64..168 B) while preserving full dict read/write/unpacking
semantics, dynamic extra keys via an optional ``_extra`` slot, and seamless interoperability
with plain ``dict`` fixtures.
"""

from __future__ import annotations

import copy
import ctypes
import gc
import sys
from collections.abc import Iterator, MutableMapping
from typing import Any

_MISSING = object()
_RAW_SAME = object()
_RAW_CLOSE_ONLY = object()

_ZERO = 0.0
_ONE = 1.0


def intern_float(val: Any) -> Any:
    """Share singleton 0.0 / 1.0 floats to avoid millions of duplicate 24B PyFloatObjects."""
    if type(val) is float:
        if val == 0.0:
            return _ZERO
        if val == 1.0:
            return _ONE
    return val


def release_os_memory() -> None:
    """Run cyclic GC and best-effort return freed heap arenas to the OS on Linux."""
    gc.collect()
    if sys.platform.startswith("linux"):
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except Exception:
            pass


def iter_olap_tuple_chunks(
    db: Any,
    sql: str,
    params: list[Any],
    *,
    chunk_size: int = 20_000,
) -> Iterator[list[tuple[Any, ...]]]:
    """Stream OLAP rows in bounded chunks to prevent 500+ MiB transient fetchall spikes."""
    olap = getattr(db, "olap", db)
    reader = getattr(olap, "_reader", None)
    if callable(reader):
        with reader() as conn:
            cursor = conn.execute(sql, params)
            while batch := cursor.fetchmany(chunk_size):
                yield batch
        return
    rows = db.fetchall_tuples(sql, params)
    if rows:
        yield rows


class _CompactRow(MutableMapping[str, Any]):
    """Dict-compatible ``__slots__`` mapping with lazy ``_extra`` overflow for ad-hoc keys."""

    __slots__ = ("_extra",)
    _FIELDS: tuple[str, ...] = ()
    _FIELD_SET: frozenset[str] = frozenset()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "_FIELDS" in cls.__dict__:
            cls._FIELD_SET = frozenset(cls._FIELDS)

    def __getitem__(self, key: str) -> Any:
        if key in self._FIELD_SET:
            val = getattr(self, key)
            if val is _MISSING:
                raise KeyError(key)
            return val
        extra = self._extra
        if extra is not None and key in extra:
            return extra[key]
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._FIELD_SET:
            val = getattr(self, key)
            return default if val is _MISSING else val
        extra = self._extra
        return extra.get(key, default) if extra is not None else default

    def __contains__(self, key: object) -> bool:
        if isinstance(key, str) and key in self._FIELD_SET:
            return getattr(self, key) is not _MISSING
        extra = self._extra
        return extra is not None and key in extra

    def __setitem__(self, key: str, value: Any) -> None:
        if key in self._FIELD_SET:
            setattr(self, key, value)
            return
        extra = self._extra
        if extra is None:
            self._extra = {key: value}
        else:
            extra[key] = value

    def __delitem__(self, key: str) -> None:
        if key in self._FIELD_SET:
            if getattr(self, key) is _MISSING:
                raise KeyError(key)
            setattr(self, key, _MISSING)
            return
        extra = self._extra
        if extra is not None and key in extra:
            del extra[key]
            if not extra:
                self._extra = None
            return
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        for field in self._FIELDS:
            if getattr(self, field) is not _MISSING:
                yield field
        extra = self._extra
        if extra is not None:
            yield from extra

    def __bool__(self) -> bool:
        if self._FIELDS and getattr(self, self._FIELDS[0]) is not _MISSING:
            return True
        return len(self) != 0

    def __len__(self) -> int:
        count = sum(1 for field in self._FIELDS if getattr(self, field) is not _MISSING)
        return count + (len(self._extra) if self._extra is not None else 0)

    def to_dict(self) -> dict[str, Any]:
        """Materialize a plain ``dict`` (safe for ``json.dumps`` and external serializers)."""
        out = {field: val for field in self._FIELDS if (val := getattr(self, field)) is not _MISSING}
        if self._extra is not None:
            out.update(self._extra)
        return out

    def copy(self) -> _CompactRow:
        cls = type(self)
        dup = cls.__new__(cls)
        for field in self._FIELDS:
            setattr(dup, field, getattr(self, field))
        dup._extra = self._extra.copy() if self._extra is not None else None
        return dup

    def __copy__(self) -> _CompactRow:
        return self.copy()

    def __deepcopy__(self, memo: dict[int, Any]) -> _CompactRow:
        cls = type(self)
        dup = cls.__new__(cls)
        memo[id(self)] = dup
        for field in self._FIELDS:
            val = getattr(self, field)
            setattr(dup, field, val if val is _MISSING else copy.deepcopy(val, memo))
        dup._extra = copy.deepcopy(self._extra, memo) if self._extra is not None else None
        return dup

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.to_dict()!r})"


_RAW_FIELDS: tuple[str, ...] = ("raw_open", "raw_high", "raw_low", "raw_close", "raw_prev_close")
_RAW_TO_IDX: dict[str, int] = {k: i for i, k in enumerate(_RAW_FIELDS)}
_PRICE_TO_IDX: dict[str, int] = {"open": 0, "high": 1, "low": 2, "close": 3, "prev_close": 4}
_IDX_TO_PRICE: tuple[str, ...] = ("open", "high", "low", "close", "prev_close")


class BarRow(_CompactRow):
    """Compact OHLCV daily bar row with zero-overhead unadjusted QFQ ``raw_*`` aliasing."""

    __slots__ = (
        "trade_date", "symbol", "name", "open", "high", "low", "close", "prev_close",
        "pct_chg", "vol", "amount_yi", "adj_factor", "qfq_ratio", "_raw_ohlcp",
    )
    _FIELDS = (
        "trade_date", "symbol", "name", "open", "high", "low", "close", "prev_close",
        "pct_chg", "vol", "amount_yi", "adj_factor", "qfq_ratio",
    )

    def __init__(
        self, trade_date: str, symbol: str, name: str, open_p: float, high_p: float, low_p: float,
        close_p: float, prev_close: float, pct_chg: float, vol: float, amount_yi: float, adj_factor: float,
    ) -> None:
        self.trade_date, self.symbol, self.name = trade_date, symbol, name
        self.open, self.high, self.low = intern_float(open_p), intern_float(high_p), intern_float(low_p)
        self.close, self.prev_close = intern_float(close_p), intern_float(prev_close)
        self.pct_chg, self.vol = intern_float(pct_chg), intern_float(vol)
        self.amount_yi, self.adj_factor = intern_float(amount_yi), intern_float(adj_factor)
        self.qfq_ratio: Any = _MISSING
        self._raw_ohlcp: Any = _RAW_CLOSE_ONLY
        self._extra: dict[str, Any] | None = None

    @property
    def prices_aliased(self) -> bool:
        return self._raw_ohlcp is _RAW_SAME

    @classmethod
    def from_decision(cls, row: Any) -> BarRow:
        """Compact a through_signal result without rounding or altering sparse keys."""
        if isinstance(row, cls):
            return row
        bar = cls.__new__(cls)
        for key in cls._FIELDS:
            setattr(bar, key, row.get(key, _MISSING))
        bar._extra = None
        if row.get("qfq_ratio") == 1. and all(
            k in row and row[k] == row.get(price) for k, price in zip(_RAW_FIELDS, _IDX_TO_PRICE, strict=True)
        ):
            bar._raw_ohlcp = _RAW_SAME
            bar.mark_unadjusted_qfq()
        else:
            bar._raw_ohlcp = [row.get(k, _MISSING) for k in _RAW_FIELDS]
        for key in row:
            if key not in cls._FIELD_SET and key not in _RAW_TO_IDX:
                if bar._extra is None:
                    bar._extra = {}
                bar._extra[key] = row[key]
        return bar

    def mark_unadjusted_qfq(self) -> None:
        """Fast path for ``apply_dynamic_qfq_to_bars`` when bar starts at QFQ ratio 1.0."""
        if self._raw_ohlcp is _RAW_CLOSE_ONLY or self._raw_ohlcp is _RAW_SAME:
            self._raw_ohlcp = _RAW_SAME
        self.qfq_ratio = _ONE

    def _materialize_raw(self) -> list[Any]:
        raw = self._raw_ohlcp
        if raw is _RAW_SAME:
            mat: list[Any] = [self.open, self.high, self.low, self.close, self.prev_close]
            self._raw_ohlcp = mat
            return mat
        if raw is _RAW_CLOSE_ONLY:
            mat = [_MISSING, _MISSING, _MISSING, self.close, _MISSING]
            self._raw_ohlcp = mat
            return mat
        return raw

    def _get_raw(self, idx: int) -> Any:
        raw = self._raw_ohlcp
        if raw is _RAW_SAME:
            return getattr(self, _IDX_TO_PRICE[idx])
        if raw is _RAW_CLOSE_ONLY:
            return self.close if idx == 3 else _MISSING
        return raw[idx]

    def __getitem__(self, key: str) -> Any:
        idx = _RAW_TO_IDX.get(key)
        if idx is not None:
            val = self._get_raw(idx)
            if val is _MISSING:
                raise KeyError(key)
            return val
        return super().__getitem__(key)

    def get(self, key: str, default: Any = None) -> Any:
        idx = _RAW_TO_IDX.get(key)
        if idx is not None:
            val = self._get_raw(idx)
            return default if val is _MISSING else val
        return super().get(key, default)

    def __contains__(self, key: object) -> bool:
        if isinstance(key, str) and (idx := _RAW_TO_IDX.get(key)) is not None:
            return self._get_raw(idx) is not _MISSING
        return super().__contains__(key)

    def __setitem__(self, key: str, value: Any) -> None:
        idx = _RAW_TO_IDX.get(key)
        if idx is not None:
            self._materialize_raw()[idx] = intern_float(value)
            return
        if key in _PRICE_TO_IDX and (
            self._raw_ohlcp is _RAW_SAME or (self._raw_ohlcp is _RAW_CLOSE_ONLY and key == "close")
        ):
            self._materialize_raw()
        super().__setitem__(key, intern_float(value))

    def __delitem__(self, key: str) -> None:
        idx = _RAW_TO_IDX.get(key)
        if idx is not None:
            if self._get_raw(idx) is _MISSING:
                raise KeyError(key)
            self._materialize_raw()[idx] = _MISSING
            return
        if key in _PRICE_TO_IDX and (
            self._raw_ohlcp is _RAW_SAME or (self._raw_ohlcp is _RAW_CLOSE_ONLY and key == "close")
        ):
            self._materialize_raw()
        super().__delitem__(key)

    def __iter__(self) -> Iterator[str]:
        for field in self._FIELDS:
            if getattr(self, field) is not _MISSING:
                yield field
        raw = self._raw_ohlcp
        if raw is _RAW_SAME:
            yield from _RAW_FIELDS
        elif raw is _RAW_CLOSE_ONLY:
            yield "raw_close"
        else:
            for key, val in zip(_RAW_FIELDS, raw, strict=True):
                if val is not _MISSING:
                    yield key
        if self._extra is not None:
            yield from self._extra

    def __len__(self) -> int:
        count = super().__len__()
        raw = self._raw_ohlcp
        if raw is _RAW_SAME:
            return count + 5
        if raw is _RAW_CLOSE_ONLY:
            return count + 1
        return count + sum(1 for val in raw if val is not _MISSING)

    def to_dict(self) -> dict[str, Any]:
        out = super().to_dict()
        raw = self._raw_ohlcp
        if raw is _RAW_SAME:
            out.update(
                raw_open=self.open, raw_high=self.high, raw_low=self.low,
                raw_close=self.close, raw_prev_close=self.prev_close,
            )
        elif raw is _RAW_CLOSE_ONLY:
            out["raw_close"] = self.close
        else:
            for key, val in zip(_RAW_FIELDS, raw, strict=True):
                if val is not _MISSING:
                    out[key] = val
        return out

    def copy(self) -> BarRow:
        dup = super().copy()
        assert isinstance(dup, BarRow)
        raw = self._raw_ohlcp
        dup._raw_ohlcp = raw.copy() if isinstance(raw, list) else raw
        return dup

    def __deepcopy__(self, memo: dict[int, Any]) -> BarRow:
        dup = super().__deepcopy__(memo)
        assert isinstance(dup, BarRow)
        raw = self._raw_ohlcp
        dup._raw_ohlcp = [v if v is _MISSING else copy.deepcopy(v, memo) for v in raw] if isinstance(raw, list) else raw
        return dup


class ValuationRow(_CompactRow):
    """Compact ``daily_valuation`` row."""

    __slots__ = (
        "td", "symbol", "circ_mv_yi", "free_mv_yi", "total_mv_yi", "turnover_rate",
        "turnover_rate_f", "volume_ratio", "pe_ttm", "pb", "ps_ttm", "dv_ratio",
    )
    _FIELDS = __slots__

    def __init__(
        self, td: str, symbol: str, circ_mv_yi: Any, free_mv_yi: Any, total_mv_yi: Any,
        turnover_rate: Any, turnover_rate_f: Any, volume_ratio: Any,
        pe_ttm: Any, pb: Any, ps_ttm: Any, dv_ratio: Any,
    ) -> None:
        self.td, self.symbol = td, symbol
        self.circ_mv_yi, self.free_mv_yi, self.total_mv_yi = (
            intern_float(circ_mv_yi), intern_float(free_mv_yi), intern_float(total_mv_yi),
        )
        self.turnover_rate, self.turnover_rate_f, self.volume_ratio = (
            intern_float(turnover_rate), intern_float(turnover_rate_f), intern_float(volume_ratio),
        )
        self.pe_ttm, self.pb, self.ps_ttm, self.dv_ratio = (
            intern_float(pe_ttm), intern_float(pb), intern_float(ps_ttm), intern_float(dv_ratio),
        )
        self._extra: dict[str, Any] | None = None


class AuctionRow(_CompactRow):
    """Compact ``daily_auction`` row."""

    __slots__ = (
        "td", "symbol", "name", "m_price", "auc_pct_chg", "auc_amt", "auc_vol", "auc_vol_ratio",
        "auc_to_pre_vol_pct", "auc_to_pre_auc_vol_ratio", "auc_net", "auc_buy", "auc_sell",
        "kp_nuke_flag", "open_bid_pct", "auc_turnover_rate",
    )
    _FIELDS = __slots__

    def __init__(
        self, td: str, symbol: str, name: str, m_price: Any, auc_pct_chg: Any, auc_amt: Any,
        auc_vol: Any, auc_vol_ratio: Any, auc_to_pre_vol_pct: Any, auc_to_pre_auc_vol_ratio: Any,
        auc_net: Any, auc_buy: Any, auc_sell: Any, kp_nuke_flag: Any, open_bid_pct: float,
        auc_turnover_rate: float,
    ) -> None:
        self.td, self.symbol, self.name = td, symbol, name
        self.m_price, self.auc_pct_chg = intern_float(m_price), intern_float(auc_pct_chg)
        self.auc_amt, self.auc_vol = intern_float(auc_amt), intern_float(auc_vol)
        self.auc_vol_ratio = intern_float(auc_vol_ratio)
        self.auc_to_pre_vol_pct = intern_float(auc_to_pre_vol_pct)
        self.auc_to_pre_auc_vol_ratio = intern_float(auc_to_pre_auc_vol_ratio)
        self.auc_net, self.auc_buy, self.auc_sell = (
            intern_float(auc_net), intern_float(auc_buy), intern_float(auc_sell),
        )
        self.kp_nuke_flag = kp_nuke_flag
        self.open_bid_pct = intern_float(open_bid_pct)
        self.auc_turnover_rate = intern_float(auc_turnover_rate)
        self._extra: dict[str, Any] | None = None


class CapitalFlowRow(_CompactRow):
    """Compact ``stock_capital_flow_daily`` row."""

    __slots__ = (
        "td", "symbol", "main_net_yi", "super_large_net_yi", "large_net_yi", "main_net_pct",
        "northbound_hold_yi", "northbound_net_yi", "margin_balance_yi", "margin_net_buy_yi",
        "source_flags",
    )
    _FIELDS = __slots__

    def __init__(
        self, td: str, symbol: str, main_net_yi: Any, super_large_net_yi: Any, large_net_yi: Any,
        main_net_pct: Any, northbound_hold_yi: Any, northbound_net_yi: Any,
        margin_balance_yi: Any, margin_net_buy_yi: Any, source_flags: str | None,
    ) -> None:
        self.td, self.symbol = td, symbol
        self.main_net_yi = intern_float(main_net_yi)
        self.super_large_net_yi = intern_float(super_large_net_yi)
        self.large_net_yi = intern_float(large_net_yi)
        self.main_net_pct = intern_float(main_net_pct)
        self.northbound_hold_yi = intern_float(northbound_hold_yi)
        self.northbound_net_yi = intern_float(northbound_net_yi)
        self.margin_balance_yi = intern_float(margin_balance_yi)
        self.margin_net_buy_yi = intern_float(margin_net_buy_yi)
        self.source_flags = source_flags
        self._extra: dict[str, Any] | None = None


class SectorMemberRow(_CompactRow):
    """Compact ``sector_member_map`` row."""

    __slots__ = ("td", "level", "sector_code", "sector_name", "parent_sector_id", "symbol", "source")
    _FIELDS = __slots__

    def __init__(
        self, td: str, level: str, sector_code: str, sector_name: str,
        parent_sector_id: str | None, symbol: str, source: str | None,
    ) -> None:
        self.td, self.level, self.sector_code = td, level, sector_code
        self.sector_name, self.parent_sector_id = sector_name, parent_sector_id
        self.symbol, self.source = symbol, source
        self._extra: dict[str, Any] | None = None


class SectorBarRow(_CompactRow):
    """Compact daily bar row for ``domains/sector/inputs.py``."""

    __slots__ = ("td", "symbol", "name", "close", "pct_chg", "amount_yi")
    _FIELDS = __slots__

    def __init__(self, td: str, symbol: str, name: str, close_p: Any, pct_chg: Any, amount_yi: Any) -> None:
        self.td, self.symbol, self.name = td, symbol, name
        self.close, self.pct_chg, self.amount_yi = (
            intern_float(close_p), intern_float(pct_chg), intern_float(amount_yi),
        )
        self._extra: dict[str, Any] | None = None


class SectorFlowRow(_CompactRow):
    """Compact capital-flow row for ``domains/sector/inputs.py``."""

    __slots__ = ("td", "symbol", "main_net_yi")
    _FIELDS = __slots__

    def __init__(self, td: str, symbol: str, main_net_yi: Any) -> None:
        self.td, self.symbol, self.main_net_yi = td, symbol, intern_float(main_net_yi)
        self._extra: dict[str, Any] | None = None
