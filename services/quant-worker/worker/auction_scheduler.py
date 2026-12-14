"""Call-Auction Precision Scheduler (`09:20:05`, `09:25:15`, `15:35`) for `quant-worker`."""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Any

from app.config import Settings, get_settings
from app.domains.auction import (
    backfill_cold_start_outcomes,
    backfill_theme_auction_daily,
    capture_0920_fd_frame,
    recompute_calibration_bands,
    run_0925_auction_pipeline,
    settle_auction_outcomes,
)
from app.domains.auction.time_rules import now_cn as market_clock
from app.domains.auction.time_rules import session_day
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.storage.snapshot_publisher import publish_duckdb_snapshot

logger = logging.getLogger("pgc.worker.auction")


def _cst_now() -> datetime:
    return market_clock()


class CallAuctionScheduler:
    """Precision daemon scheduler executing 09:20:05 / 09:25:15 / 15:35 call-auction jobs."""

    def __init__(
        self,
        db: DuckDBClient,
        settings: Settings | None = None,
        *,
        publish_path: str = "",
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.publish_path = publish_path.strip()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._done_by_day: dict[str, set[str]] = {}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="pgc-auction-scheduler", daemon=True)
        self._thread.start()
        logger.info("CallAuctionScheduler started (09:20:05 / 09:25:15 / 15:35 CST).")

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _poll_interval_seconds(self, now_cn: datetime) -> float:
        hhmm = now_cn.hour * 60 + now_cn.minute
        if now_cn.weekday() < 5 and (9 * 60 + 19) <= hhmm <= (9 * 60 + 28):
            return 5.0
        return 30.0

    def _run_with_lock(self, slot_key: str, td_iso: str, fn: Any) -> dict[str, Any]:
        rt = get_redis_runtime(self.settings)
        lock_key = f"pgc:auction:lock:{slot_key}:{td_iso}"
        if not rt.acquire_single_flight(lock_key, ttl_seconds=120.0):
            return {"skipped": "locked", "slot": slot_key}
        try:
            res = fn()
            if self.publish_path:
                publish_duckdb_snapshot(self.db, self.publish_path)
            return res if isinstance(res, dict) else {"ok": True}
        finally:
            rt.release_single_flight(lock_key)

    def tick_once(self, now_cn: datetime | None = None) -> dict[str, Any]:
        now = now_cn or _cst_now()
        if now.weekday() >= 5:
            return {"skipped": "weekend"}
        if not session_day(now.date()):
            return {"skipped": "closed_or_unknown"}
        td_iso = now.date().isoformat()
        hhmmss = now.strftime("%H:%M:%S")
        done = self._done_by_day.setdefault(td_iso, set())
        actions: dict[str, Any] = {}

        if "FD_0920" not in done and "09:20:05" <= hhmmss <= "09:24:45":
            done.add("FD_0920")
            actions["FD_0920"] = self._run_with_lock(
                "FD_0920",
                td_iso,
                lambda: capture_0920_fd_frame(self.db, self.settings, trade_date=td_iso),
            )

        if "FREEZE_0925" not in done and "09:25:15" <= hhmmss <= "09:32:00":
            done.add("FREEZE_0925")
            actions["FREEZE_0925"] = self._run_with_lock(
                "FREEZE_0925",
                td_iso,
                lambda: run_0925_auction_pipeline(
                    self.db,
                    self.settings,
                    trade_date=td_iso,
                    is_frozen=True,
                    run_dual_ai=True,
                    samples=3,
                ),
            )

        if "SETTLE_1535" not in done and "15:35:00" <= hhmmss <= "16:45:00":
            done.add("SETTLE_1535")

            def _settle() -> dict[str, Any]:
                s = settle_auction_outcomes(self.db, trade_date=td_iso)
                bands = recompute_calibration_bands(self.db, as_of_date=td_iso)
                return {"settled": s, "bands": len(bands)}

            actions["SETTLE_1535"] = self._run_with_lock("SETTLE_1535", td_iso, _settle)

        return {"trade_date": td_iso, "hhmmss": hhmmss, "actions": actions}

    def _loop(self) -> None:
        # Cold-start case & 60d historical sector auction strength backfill (safe & idempotent)
        try:
            sec_bf = backfill_theme_auction_daily(self.db, max_days=60)
            if int(sec_bf.get("backfilled_days") or 0) > 0 and self.publish_path:
                publish_duckdb_snapshot(self.db, self.publish_path)
                logger.info("Backfilled historical theme_auction_daily: %s", sec_bf)
        except Exception as exc:
            logger.warning("Historical theme_auction_daily backfill skipped: %s", type(exc).__name__)
        try:
            backfill_cold_start_outcomes(self.db, max_days=120)
        except Exception as exc:
            logger.warning("Cold-start auction outcome backfill skipped: %s", type(exc).__name__)
        # Catch up today's 09:25 freeze if worker restarted after 09:25:15 and today has 0 frozen rows
        try:
            now0 = _cst_now()
            if session_day(now0.date()) and now0.strftime("%H:%M:%S") >= "09:25:15":
                td_iso = now0.date().isoformat()
                cnt = int(
                    self.db.fetch_scalar(
                        "SELECT COUNT(*) FROM auction_candidates_daily WHERE trade_date = ? AND is_frozen = TRUE",
                        [td_iso],
                    )
                    or 0
                )
                if cnt == 0:
                    self._done_by_day.setdefault(td_iso, set()).add("FREEZE_0925")
                    self._run_with_lock(
                        "FREEZE_0925",
                        td_iso,
                        lambda: run_0925_auction_pipeline(
                            self.db,
                            self.settings,
                            trade_date=td_iso,
                            is_frozen=True,
                            run_dual_ai=True,
                            samples=3,
                        ),
                    )
        except Exception as exc:
            logger.warning("Startup 09:25 auction catch-up skipped: %s", type(exc).__name__)
        while not self._stop.is_set():
            now = _cst_now()
            try:
                self.tick_once(now)
            except Exception as exc:
                logger.warning("CallAuctionScheduler tick failed: %s", type(exc).__name__)
            if self._stop.wait(timeout=self._poll_interval_seconds(now)):
                break
