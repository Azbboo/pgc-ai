"""Process-local bounded read-only admission and raw+factor coalescing for /chan?refresh=true."""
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

_PREFIXED_RE = re.compile(r"^(SH|SZ|BJ)([0-9]{6})$")
_SUFFIXED_RE = re.compile(r"^([0-9]{6})\.(SH|SZ|BJ)$")
_BARE_RE = re.compile(r"^[0-9]{6}$")
_EXCHANGE_PREFIXES: dict[str, tuple[str, ...]] = {
    "SH": ("60", "68", "50", "51", "56", "58", "90"),
    "SZ": ("00", "30", "15", "16", "18", "20"),
    "BJ": ("43", "83", "87", "88", "92"),
}


class ChanRefreshInvalidSymbolError(ValueError):
    """Invalid or mismatched A-share symbol for live forced refresh."""


class ChanRefreshRateLimitError(Exception):
    def __init__(self, retry_after: int, detail: str) -> None:
        self.retry_after, self.detail = max(1, int(retry_after)), detail
        super().__init__(detail)


def canonicalize_refresh_symbol(raw: str) -> str:
    """Validate ASCII format and exchange ranges before admission or budget consumption."""
    if not isinstance(raw, str) or not (s := raw.strip()) or not s.isascii():
        raise ChanRefreshInvalidSymbolError("证券代码格式无效")
    u = s.upper()
    if m_pre := _PREFIXED_RE.fullmatch(u):
        u = f"{m_pre.group(2)}.{m_pre.group(1)}"
    if u in _KNOWN_INDEX_NAMES:
        return u
    if m_suf := _SUFFIXED_RE.fullmatch(u):
        code6, exch = m_suf.group(1), m_suf.group(2)
        exch = "BJ" if (code6.startswith("92") and exch == "SH") else ("SZ" if (code6.startswith("20") and exch == "BJ") else exch)
        if code6 == "000000" or not code6.startswith(_EXCHANGE_PREFIXES[exch]):
            raise ChanRefreshInvalidSymbolError("证券代码格式无效")
        return f"{code6}.{exch}"
    if _BARE_RE.fullmatch(u) and u != "000000":
        for exch, prefixes in _EXCHANGE_PREFIXES.items():
            if u.startswith(prefixes):
                return f"{u}.{exch}"
    raise ChanRefreshInvalidSymbolError("证券代码格式无效")


def is_live_refresh_success(pack: dict[str, Any]) -> bool:
    if not pack.get("raw_bars"):
        return False
    origin, reason = pack.get("data_origin"), pack.get("stale_reason")
    return (origin == "live" and reason is None) or (
        origin == "cached" and reason == "previous_session" and bool(pack.get("fetched_at"))
    )


@dataclass(frozen=True)
class RawChanRefreshSnapshot:
    symbol: str; code: str; name: str; industry: str; period: str; data_origin: str  # noqa: E702
    fetched_at: str | None; is_closed_final: bool; stale_reason: str | None  # noqa: E702
    latest_trade_date: str | None; raw_bars: tuple[dict[str, Any], ...]; refresh_succeeded: bool  # noqa: E702


class ChanRefreshBatch:
    def __init__(self, needs_factors: bool) -> None:
        self.raw_event, self.factor_event = threading.Event(), threading.Event()
        self.needs_factors, self.waiters = needs_factors, 0
        self.snapshot: RawChanRefreshSnapshot | None = None
        self.error: BaseException | None = None
        self.factors: dict[str, float] = {}


def _to_snapshot(pack: dict[str, Any]) -> RawChanRefreshSnapshot:
    return RawChanRefreshSnapshot(
        str(pack["symbol"]), str(pack["code"]), str(pack["name"]), str(pack["industry"]),
        str(pack["period"]), str(pack["data_origin"]), pack.get("fetched_at"),
        bool(pack.get("is_closed_final", False)), pack.get("stale_reason"), pack.get("latest_trade_date"),
        tuple(dict(bar) for bar in (pack.get("raw_bars") or ())), is_live_refresh_success(pack),
    )


class ChanRefreshGuard:
    """Thread-safe, lock-free-IO process admission controller covering both raw and factor I/O."""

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

    def _prune_and_evict_locked(self, now: float, reserve: int = 0) -> None:
        cutoff = now - self._window_seconds
        while self._budget_hits and self._budget_hits[0] <= cutoff:
            self._budget_hits.popleft()
        for k in [k for k, exp in self._cooldowns.items() if exp <= now]:
            del self._cooldowns[k]
        limit = max(0, self._max_tracked_keys - len(self._inflight) - reserve)
        while len(self._cooldowns) > limit:
            self._cooldowns.popitem(last=False)

    def _release_leader_locked(self, key: tuple[str, str], batch: ChanRefreshBatch) -> None:
        if self._inflight.get(key) is batch:
            del self._inflight[key]
        if batch.snapshot is not None and batch.snapshot.refresh_succeeded:
            done_now = self._clock()
            self._cooldowns.pop(key, None)
            self._cooldowns[key] = done_now + self._cooldown_seconds
            self._prune_and_evict_locked(done_now)

    def _admit_locked(self, key: tuple[str, str], needs_factors: bool) -> tuple[ChanRefreshBatch, bool]:
        now = self._clock()
        self._prune_and_evict_locked(now)
        if (batch := self._inflight.get(key)) is not None:
            if batch.waiters >= self._max_waiters_per_key:
                raise ChanRefreshRateLimitError(1, "当前标的刷新排队较多，请在 1 秒后重试")
            batch.waiters += 1
            batch.needs_factors = batch.needs_factors or needs_factors
            return batch, False
        if (cd := self._cooldowns.get(key)) is not None and cd > now:
            sec = max(1, math.ceil(cd - now))
            raise ChanRefreshRateLimitError(sec, f"刷新过于频繁，请在 {sec} 秒后重试")
        if len(self._inflight) >= self._max_inflight:
            raise ChanRefreshRateLimitError(1, "当前刷新请求较多，请在 1 秒后重试")
        if len(self._budget_hits) >= self._max_per_window:
            sec = max(1, math.ceil((self._budget_hits[0] + self._window_seconds) - now))
            raise ChanRefreshRateLimitError(sec, f"刷新频率已达上限，请在 {sec} 秒后重试")
        self._prune_and_evict_locked(now, reserve=1)
        self._budget_hits.append(now)
        batch = ChanRefreshBatch(needs_factors=needs_factors)
        self._inflight[key] = batch
        return batch, True

    def execute(
        self, symbol: str, period: str, fetch_raw: Callable[[], dict[str, Any]], *,
        needs_factors: bool = False,
        fetch_factors: Callable[[RawChanRefreshSnapshot], dict[str, float]] | None = None,
    ) -> tuple[RawChanRefreshSnapshot, dict[str, float]]:
        key = (symbol, period)
        with self._lock:
            batch, is_leader = self._admit_locked(key, needs_factors)
        if not is_leader:
            deadline = time.monotonic() + self._wait_timeout_seconds
            finished = batch.raw_event.wait(self._wait_timeout_seconds)
            if finished and needs_factors and batch.error is None:
                finished = batch.factor_event.wait(max(0.0, deadline - time.monotonic()))
            with self._lock:
                batch.waiters = max(0, batch.waiters - 1)
            if not finished:
                raise ChanRefreshRateLimitError(2, "刷新等待超时，请在 2 秒后重试")
            if batch.error is not None:
                raise batch.error
            assert batch.snapshot is not None
            return batch.snapshot, dict(batch.factors)
        try:
            batch.snapshot = _to_snapshot(fetch_raw())
            batch.raw_event.set()
            factors_loaded = False
            while True:
                with self._lock:
                    if factors_loaded or not (batch.needs_factors and fetch_factors and batch.snapshot.raw_bars):
                        self._release_leader_locked(key, batch)
                        break
                try:
                    loaded = fetch_factors(batch.snapshot)  # type: ignore[misc]
                    batch.factors = dict(loaded) if isinstance(loaded, dict) else {}
                except Exception:
                    batch.factors = {}
                factors_loaded = True
                batch.factor_event.set()
        except BaseException as exc:
            batch.error = exc
            with self._lock:
                self._release_leader_locked(key, batch)
            raise
        finally:
            batch.raw_event.set(); batch.factor_event.set()  # noqa: E702
        return batch.snapshot, dict(batch.factors)


_DEFAULT_GUARD = ChanRefreshGuard()
def get_chan_refresh_guard() -> ChanRefreshGuard: return _DEFAULT_GUARD  # noqa: E302, E704
