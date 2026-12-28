"""Process-local bounded read-only admission and raw-price coalescing for /chan?refresh=true."""

from __future__ import annotations

import math
import re
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.domains.market.kline_service import _KNOWN_INDEX_NAMES
from app.utils.market_symbols import normalize_symbol

_VALID_STOCK_RE = re.compile(r"^\d{6}\.(SH|SZ|BJ)$")


class ChanRefreshInvalidSymbolError(ValueError):
    """Raised when a live forced refresh receives an invalid or mismatched A-share symbol."""


class ChanRefreshRateLimitError(Exception):
    """Raised when a live forced refresh exceeds concurrency, budget or cooldown."""

    def __init__(self, retry_after: int, detail: str) -> None:
        self.retry_after = max(1, int(retry_after))
        self.detail = detail
        super().__init__(detail)


def canonicalize_refresh_symbol(raw: str) -> str:
    """Validate and canonicalize A-share stock/index aliases to prevent admission key dispersion."""
    sym = normalize_symbol(raw)
    if sym in _KNOWN_INDEX_NAMES:
        return sym
    if _VALID_STOCK_RE.fullmatch(sym) and sym == normalize_symbol(sym[:6]):
        return sym
    raise ChanRefreshInvalidSymbolError("证券代码格式无效")


def is_live_refresh_success(pack: dict[str, Any]) -> bool:
    """Judge true upstream refresh success strictly from origin and degradation reason."""
    if not pack.get("raw_bars"):
        return False
    origin, reason = pack.get("data_origin"), pack.get("stale_reason")
    if origin == "live" and reason is None:
        return True
    return origin == "cached" and reason == "previous_session" and bool(pack.get("fetched_at"))


@dataclass(frozen=True)
class RawChanRefreshSnapshot:
    symbol: str
    code: str
    name: str
    industry: str
    period: str
    data_origin: str
    fetched_at: str | None
    is_closed_final: bool
    stale_reason: str | None
    latest_trade_date: str | None
    raw_bars: tuple[dict[str, Any], ...]
    refresh_succeeded: bool


class ChanRefreshBatch:
    """Shared raw-price fetch and on-demand read-only factor batch for one coalesced refresh."""

    def __init__(self) -> None:
        self.event = threading.Event()
        self.waiters = 0
        self.snapshot: RawChanRefreshSnapshot | None = None
        self.error: BaseException | None = None
        self._factor_lock = threading.Lock()
        self._factor_loaded = False
        self._factors: dict[str, float] = {}

    def get_qfq_factors(self, loader: Callable[[], dict[str, float]]) -> dict[str, float]:
        with self._factor_lock:
            if not self._factor_loaded:
                try:
                    loaded = loader()
                    self._factors = dict(loaded) if isinstance(loaded, dict) else {}
                except Exception:
                    self._factors = {}
                self._factor_loaded = True
            return dict(self._factors)


def _to_snapshot(pack: dict[str, Any]) -> RawChanRefreshSnapshot:
    return RawChanRefreshSnapshot(
        symbol=str(pack["symbol"]), code=str(pack["code"]), name=str(pack["name"]),
        industry=str(pack["industry"]), period=str(pack["period"]), data_origin=str(pack["data_origin"]),
        fetched_at=pack.get("fetched_at"), is_closed_final=bool(pack.get("is_closed_final", False)),
        stale_reason=pack.get("stale_reason"), latest_trade_date=pack.get("latest_trade_date"),
        raw_bars=tuple(dict(bar) for bar in (pack.get("raw_bars") or ())),
        refresh_succeeded=is_live_refresh_success(pack),
    )


class ChanRefreshGuard:
    """Thread-safe, lock-free-IO process admission controller with LRU tracking and coalescing."""

    def __init__(
        self, *, max_inflight: int = 4, max_per_window: int = 20, window_seconds: float = 60.0,
        cooldown_seconds: float = 5.0, max_tracked_keys: int = 256, max_waiters_per_key: int = 7,
        wait_timeout_seconds: float = 15.0, clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_inflight, self._max_per_window = max_inflight, max_per_window
        self._window_seconds, self._cooldown_seconds = window_seconds, cooldown_seconds
        self._max_tracked_keys, self._max_waiters_per_key = max_tracked_keys, max_waiters_per_key
        self._wait_timeout_seconds, self._clock = wait_timeout_seconds, clock
        self._lock = threading.Lock()
        self._inflight: dict[tuple[str, str], ChanRefreshBatch] = {}
        self._cooldowns: OrderedDict[tuple[str, str], float] = OrderedDict()
        self._budget_hits: deque[float] = deque()

    def _prune_locked(self, now: float) -> None:
        cutoff = now - self._window_seconds
        while self._budget_hits and self._budget_hits[0] <= cutoff:
            self._budget_hits.popleft()
        for k in [k for k, exp in self._cooldowns.items() if exp <= now]:
            del self._cooldowns[k]

    def _evict_cooldowns_locked(self, reserve: int = 0) -> None:
        limit = max(0, self._max_tracked_keys - len(self._inflight) - reserve)
        while len(self._cooldowns) > limit:
            self._cooldowns.popitem(last=False)

    def execute(
        self, symbol: str, period: str, fetch_raw: Callable[[], dict[str, Any]],
    ) -> tuple[RawChanRefreshSnapshot, ChanRefreshBatch]:
        key = (symbol, period)
        with self._lock:
            now = self._clock()
            self._prune_locked(now)
            batch = self._inflight.get(key)
            if batch is not None:
                if batch.waiters >= self._max_waiters_per_key:
                    raise ChanRefreshRateLimitError(1, "当前标的刷新排队较多，请在 1 秒后重试")
                batch.waiters += 1
                is_leader = False
            else:
                cooldown_until = self._cooldowns.get(key)
                if cooldown_until is not None and cooldown_until > now:
                    sec = max(1, math.ceil(cooldown_until - now))
                    raise ChanRefreshRateLimitError(sec, f"刷新过于频繁，请在 {sec} 秒后重试")
                if len(self._inflight) >= self._max_inflight:
                    raise ChanRefreshRateLimitError(1, "当前刷新请求较多，请在 1 秒后重试")
                if len(self._budget_hits) >= self._max_per_window:
                    sec = max(1, math.ceil((self._budget_hits[0] + self._window_seconds) - now))
                    raise ChanRefreshRateLimitError(sec, f"刷新频率已达上限，请在 {sec} 秒后重试")
                self._evict_cooldowns_locked(reserve=1)
                self._budget_hits.append(now)
                batch = ChanRefreshBatch()
                self._inflight[key] = batch
                is_leader = True

        if not is_leader:
            finished = batch.event.wait(self._wait_timeout_seconds)
            with self._lock:
                batch.waiters = max(0, batch.waiters - 1)
            if not finished:
                raise ChanRefreshRateLimitError(2, "刷新等待超时，请在 2 秒后重试")
            if batch.error is not None:
                raise batch.error
            assert batch.snapshot is not None
            return batch.snapshot, batch

        try:
            batch.snapshot = _to_snapshot(fetch_raw())
        except BaseException as exc:
            batch.error = exc
            raise
        finally:
            with self._lock:
                if self._inflight.get(key) is batch:
                    del self._inflight[key]
                if batch.snapshot is not None and batch.snapshot.refresh_succeeded:
                    done_now = self._clock()
                    self._prune_locked(done_now)
                    self._cooldowns.pop(key, None)
                    self._cooldowns[key] = done_now + self._cooldown_seconds
                    self._evict_cooldowns_locked()
            batch.event.set()
        return batch.snapshot, batch


_DEFAULT_GUARD = ChanRefreshGuard()


def get_chan_refresh_guard() -> ChanRefreshGuard:
    return _DEFAULT_GUARD
