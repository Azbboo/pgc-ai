"""Best-effort sequential warmup for the read-only API replica."""

from __future__ import annotations

import logging
import threading
from typing import Any

from app.config import Settings
from app.domains.strategy.compact_rows import release_os_memory
from app.domains.strategy.repository import clear_bundle_cache
from app.infra.snapshot_cache import fresh_reads

_lock = threading.Lock()
_pending: dict[int, tuple[Any, threading.Event]] = {}
_logger = logging.getLogger(__name__)


def _warm(db: Any, settings: Settings, stop: threading.Event) -> None:
    clear_bundle_cache()
    release_os_memory()
    from app.domains.overview.service import get_rolling_market_pulse
    from app.domains.sector.history_service import get_mainlines_compare_payload
    from app.domains.sector.radar_service import get_dual_engine_sector_board
    from app.domains.strategy.performance import get_strategy_performance_payload
    from app.domains.strategy.query_service import get_strategy_arena_payload
    from app.services.hotmoney_review_service import get_hotmoney_panoramic_review

    for read, kwargs in (
        (get_rolling_market_pulse, {"settings": settings, "days": 120}),
        (get_dual_engine_sector_board, {"level": "CONCEPT"}),
        (get_mainlines_compare_payload, {}),
        (get_hotmoney_panoramic_review, {"settings": settings}),
        (get_strategy_performance_payload, {"window_days": 45}),
        (get_strategy_arena_payload, {"strategy_id": "opportunities", "settings": settings}),
    ):
        if stop.is_set():
            return
        try:
            read(db, **kwargs)
        except Exception:
            _logger.warning("Skipping cache warmup for %s", read.__name__)


def schedule_read_cache_warmup(db: Any, settings: Settings) -> None:
    olap = getattr(db, "olap", db)
    if not db.read_only or getattr(olap, "_is_memory", False) or getattr(olap, "_is_memory_placeholder", False):
        return
    key = id(db)
    generation = getattr(olap, "_snapshot_sig", None)
    with _lock:
        if key in _pending:
            _pending[key] = generation, _pending[key][1]
            return
        stop = threading.Event()
        _pending[key] = generation, stop

    def run() -> None:
        while True:
            with _lock:
                if stop.is_set():
                    return
                version = _pending[key][0]
            try:
                clear_bundle_cache()
                release_os_memory()
                with fresh_reads():
                    _warm(db, settings, stop)
            except Exception:
                _logger.warning("Read cache warmup unavailable")
            with _lock:
                if stop.is_set():
                    return
                if _pending[key][0] == version:
                    del _pending[key]
                    return
                # A publication during a slow scan needs another pass on the latest version.

    thread = threading.Timer(0.25, run)
    thread.name = "read-cache-warmup"
    thread.daemon = True
    try:
        thread.start()
    except RuntimeError:
        cancel_read_cache_warmup(db)
        _logger.warning("Could not schedule read cache warmup")


def cancel_read_cache_warmup(db: Any) -> None:
    with _lock:
        scheduled = _pending.pop(id(db), None)
        if scheduled:
            scheduled[1].set()
