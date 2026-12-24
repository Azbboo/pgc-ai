"""Process-local LRU for public market reads. Never cache a member's response here."""

from __future__ import annotations

import gc
import inspect
import logging
import threading
import time
import weakref
from collections import OrderedDict
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from copy import deepcopy
from functools import wraps
from typing import Any, TypeVar

from app.domains.market import sessions

T = TypeVar("T")
Key = tuple[Any, ...]
_lock = threading.Lock()
_cache: OrderedDict[Key, tuple[float, Any]] = OrderedDict()
_flights: dict[Key, Future] = {}
_local = threading.local()
_MAX_ENTRIES = 96
_logger = logging.getLogger(__name__)


def clear_snapshot_caches() -> None:
    """Detach in-flight loads too, so they cannot repopulate a cleared cache."""
    with _lock:
        _cache.clear()
        _flights.clear()


def is_ashare_intraday_session() -> bool:
    from app.domains.strategy.live_intraday_service import is_ashare_intraday_session as live

    return live()


def _scope(db: Any) -> Any:
    # id(self) can be reused between short-lived writable clients.
    try:
        ref = weakref.ref(db)
        hash(ref)
        return ref
    except TypeError:
        return id(db)


@contextmanager
def fresh_reads() -> Iterator[None]:
    """Load nested dependencies synchronously when refreshing or warming a response."""
    previous = getattr(_local, "refreshing", False)
    _local.refreshing = True
    try:
        yield
    finally:
        _local.refreshing = previous


def snapshot_cache(
    db: Any,
    namespace: str,
    key: Key,
    compute: Callable[[], T],
    *,
    trade_date: str | None = None,
    intraday_ttl_s: float = 60.0,
    postmarket_ttl_s: float = 86400.0,
    swr: bool = False,
    force_refresh: bool = False,
    max_entries: int = 16,
    copy_result: Callable[[T], T] = deepcopy,
) -> T:
    """Share a cold load, or refresh a warm intraday snapshot off the request thread."""
    version = getattr(db, "snapshot_version", None)
    if not isinstance(version, str):
        return copy_result(compute())
    today = sessions.now_cn().date().isoformat()
    dated = bool(trade_date and str(trade_date)[:10] < today)
    live = not dated and is_ashare_intraday_session()
    ttl = intraday_ttl_s if live else postmarket_ttl_s
    # Do not carry yesterday's live view into today's session or serve a live
    # overlay as an official close. OLTP writes must never use an old alias.
    scope = (_scope(db), getattr(db, "oltp_write_gen", 0), None if dated else (today, live), key)
    full = namespace, version, scope
    allow_stale = swr and not force_refresh and not getattr(_local, "refreshing", False)
    cross = live and version.startswith("ro:") and getattr(db, "read_only", False)
    with _lock:
        entry = _cache.get(full)
        if entry is not None:
            _cache.move_to_end(full)
        fresh = entry is not None and time.monotonic() - entry[0] < ttl
        if entry is None and allow_stale and cross:
            entry = next(
                (v for (ns, ver, k), v in reversed(_cache.items())
                 if ns == namespace and k == scope and ver.startswith("ro:")),
                None,
            )
        hit = fresh and not force_refresh
        stale = entry is not None and allow_stale
        future = _flights.get(full)
        owner = force_refresh or (not hit and future is None)
        if owner:
            future = _flights[full] = Future()

    if hit:
        return copy_result(entry[1])
    assert future is not None

    def load() -> T:
        try:
            # For single-slot shared input graphs (e.g. 50d sector_inputs), drop the prior
            # snapshot generation BEFORE computing the new one so peak RSS never doubles.
            if not allow_stale and max_entries == 1:
                evicted = False
                with _lock:
                    for old_k in [k for k in _cache if k[0] == namespace and k[1] != version]:
                        del _cache[old_k]
                        evicted = True
                if evicted:
                    gc.collect()
            value = compute()
            current = db.snapshot_version
            with _lock:
                if current == version and _flights.get(full) is future:
                    _cache[full] = time.monotonic(), value
                    _cache.move_to_end(full)
                    keys = [k for k in _cache if k[0] == namespace]
                    for old in keys[:-max(1, max_entries)]:
                        del _cache[old]
                    while len(_cache) > _MAX_ENTRIES:
                        _cache.popitem(last=False)
            future.set_result(value)
            return value
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with _lock:
                if _flights.get(full) is future:
                    del _flights[full]

    def refresh() -> None:
        try:
            with fresh_reads():
                load()
        except Exception:
            _logger.warning("Background refresh failed for %s", namespace)

    if stale:
        if owner:
            try:
                threading.Thread(target=refresh, name=f"refresh-{namespace}", daemon=True).start()
            except RuntimeError as exc:
                future.set_exception(exc)
                with _lock:
                    if _flights.get(full) is future:
                        del _flights[full]
        return copy_result(entry[1])
    return copy_result(load() if owner else future.result())


def cached_read(namespace: str, *, shared_inputs: bool = False) -> Callable:
    """Key public reads by all bound arguments, including defaults and date fences."""
    def decorate(fn: Callable) -> Callable:
        signature = inspect.signature(fn)

        @wraps(fn)
        def wrapper(db: Any, *args: Any, **kwargs: Any) -> Any:
            bound = signature.bind(db, *args, **kwargs)
            bound.apply_defaults()
            params = bound.arguments
            day = params.get("trade_date") or params.get("as_of") or params.get("end_trade_date")
            # The private full-market input graph is read-only to consumers.
            # Retain at most one such graph. All public payloads are copied.
            return snapshot_cache(
                db, namespace, tuple(list(params.values())[1:]), lambda: fn(db, *args, **kwargs),
                trade_date=day, swr=not shared_inputs, max_entries=1 if shared_inputs else 16,
                copy_result=(lambda value: value) if shared_inputs else deepcopy,
            )

        return wrapper
    return decorate
