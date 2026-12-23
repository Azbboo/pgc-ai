"""Bound in-flight full-market payloads while keeping all writes on the caller thread."""

import gc
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

T = TypeVar("T")
BATCH_DAYS = 15


def fetch_days(fetch: Callable[[str], T], dates: list[str]) -> Iterator[T]:
    """Consume one slice before submitting the next. Executor.map eagerly submits its input."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        for start in range(0, len(dates), BATCH_DAYS):
            yield from pool.map(fetch, dates[start : start + BATCH_DAYS])
            if len(dates) >= BATCH_DAYS:
                gc.collect()
