"""Standalone worker scheduler for KOL public commentary sync & T+1/T+3 scorecard backfill."""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.config import Settings  # noqa: E402
from app.domains.kol.collector_service import sync_kol_public_reviews  # noqa: E402
from app.domains.kol.scorecard_service import backfill_kol_outcomes_and_scorecards  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402

logger = logging.getLogger("pgc.worker.kol_scheduler")
CN_TZ = ZoneInfo("Asia/Shanghai")


def run_kol_sync_once(
    db: DuckDBClient,
    settings: Settings,
    *,
    max_symbols: int = 25,
) -> dict[str, Any]:
    return sync_kol_public_reviews(db, max_symbols=max_symbols, settings=settings)


def run_kol_backfill_once(
    db: DuckDBClient,
    *,
    window_days: int = 30,
    recompute_all: bool = False,
) -> dict[str, Any]:
    return backfill_kol_outcomes_and_scorecards(
        db, window_days=window_days, recompute_all=recompute_all
    )


class KolReviewScheduler:
    """Weekday Asia/Shanghai scheduler for 4 KOL crawl windows + 15:35 T+1/T+3 backfill."""

    def __init__(self, db: DuckDBClient, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._done_slots_by_day: dict[str, set[str]] = {}

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="pgc-kol-review-sched", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)

    def _is_done(self, day_str: str, slot: str) -> bool:
        return slot in self._done_slots_by_day.get(day_str, set())

    def _mark_done(self, day_str: str, slot: str) -> None:
        self._done_slots_by_day.setdefault(day_str, set()).add(slot)
        if len(self._done_slots_by_day) > 5:
            for old in sorted(self._done_slots_by_day)[:-3]:
                self._done_slots_by_day.pop(old, None)

    def tick_once(self, now_cn: datetime | None = None) -> list[str]:
        """Evaluate current Asia/Shanghai clock and run due KOL sync/backfill windows."""
        now = now_cn or datetime.now(CN_TZ)
        if now.weekday() >= 5:
            return []

        day_str = now.strftime("%Y-%m-%d")
        hhmm = now.strftime("%H:%M")
        triggered: list[str] = []

        sync_windows = (
            ("KOL_0845", "08:40", "09:05"),
            ("KOL_1200", "11:55", "12:25"),
            ("KOL_1600", "15:55", "16:30"),
            ("KOL_2030", "20:20", "21:00"),
        )
        for slot_name, start_hm, end_hm in sync_windows:
            if start_hm <= hhmm <= end_hm and not self._is_done(day_str, slot_name):
                try:
                    res = run_kol_sync_once(self.db, self.settings)
                    logger.info("KOL sync window %s completed: %s", slot_name, res)
                    self._mark_done(day_str, slot_name)
                    triggered.append(slot_name)
                except Exception as exc:
                    logger.warning("KOL sync window %s failed: %s", slot_name, exc)

        if "15:30" <= hhmm <= "16:15" and not self._is_done(day_str, "KOL_BACKFILL_1535"):
            try:
                res = run_kol_backfill_once(self.db)
                logger.info("KOL postmarket backfill completed: %s", res)
                self._mark_done(day_str, "KOL_BACKFILL_1535")
                triggered.append("KOL_BACKFILL_1535")
            except Exception as exc:
                logger.warning("KOL postmarket backfill failed: %s", exc)

        return triggered

    def _bootstrap_if_empty(self) -> None:
        try:
            cnt = int(
                self.db.fetch_scalar(
                    "SELECT COUNT(*) FROM stock_kol_reviews WHERE is_ai_simulated = FALSE"
                )
                or 0
            )
            if cnt == 0:
                sync_res = run_kol_sync_once(self.db, self.settings, max_symbols=20)
                bf_res = run_kol_backfill_once(self.db)
                logger.info("KOL startup bootstrap finished: sync=%s backfill=%s", sync_res, bf_res)
        except Exception as exc:
            logger.warning("KOL startup bootstrap failed safely: %s", exc)

    def _loop(self) -> None:
        logger.info("PGC-AI KolReviewScheduler loop started.")
        self._bootstrap_if_empty()
        while not self._stop.wait(timeout=30.0):
            self.tick_once()
        logger.info("PGC-AI KolReviewScheduler loop stopped.")
