"""Call-Auction Precision Scheduler (`09:20:05`, `09:25:05`, `15:35`) for `quant-worker`."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.domains.auction import (
    backfill_cold_start_outcomes,
    backfill_theme_auction_daily,
    capture_0920_fd_frame,
    recompute_calibration_bands,
    run_0925_ai_enrichment,
    run_0925_quant_freeze,
    settle_auction_outcomes,
)
from app.domains.auction.lease import AI_SLOT as AI
from app.domains.auction.lease import QUANT_SLOT as QUANT
from app.domains.auction.lease import renew_active, run_leased
from app.domains.auction.stage_runner import expire_pending_auction
from app.domains.auction.time_rules import now_cn as market_clock
from app.domains.auction.time_rules import session_day
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import INTRADAY_EVENTS_CHANNEL
from app.storage.duckdb_client import DuckDBClient
from app.storage.snapshot_publisher import publish_duckdb_snapshot

logger = logging.getLogger("pgc.worker.auction")


def _cst_now() -> datetime:
    return market_clock()


class CallAuctionScheduler:
    """Precision daemon scheduler executing 09:20:05 / 09:25:05 / 15:35 call-auction jobs."""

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
        self._retry_after: dict[str, datetime] = {}
        self._catchup_left: dict[str, int] = {}
        self._pending_publish: dict[tuple[str, str], dict] = {}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="pgc-auction-scheduler", daemon=True)
        self._thread.start()
        logger.info("CallAuctionScheduler started (09:20:05 / 09:25:05 / 15:35 CST).")

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _poll_interval_seconds(self, now_cn: datetime) -> float:
        hhmm = now_cn.hour * 60 + now_cn.minute
        if now_cn.weekday() < 5 and (9 * 60 + 19) <= hhmm <= (9 * 60 + 30):
            return 5.0
        return 30.0

    def _run_with_lock(self, slot_key: str, td_iso: str, fn: Any) -> dict[str, Any]:
        rt = get_redis_runtime(self.settings)
        key = (td_iso, slot_key)

        def run():
            res = self._pending_publish.get(key) or fn()
            if self.publish_path and self._success(slot_key, res):
                renew_active()
                self._pending_publish[key] = res
                if publish_duckdb_snapshot(self.db, self.publish_path) is False:
                    return {"ok": False, "reason": "publish_failed"}
                renew_active()
                rt.publish_event(
                    {"type": "auction_snapshot_ready", "trade_date": td_iso, "slot": slot_key,
                     "ts": _cst_now().isoformat()},
                    channel=INTRADAY_EVENTS_CHANNEL,
                )
                self._pending_publish.pop(key, None)
            return res if isinstance(res, dict) else {"ok": True}

        return run_leased(rt, slot_key, td_iso, run)

    @staticmethod
    def _success(slot, result):
        if not isinstance(result, dict) or result.get("skipped") or result.get("ok") is False:
            return False
        if slot == "FD_0920":
            return (result.get("captured") or 0) > 0
        if slot == QUANT:
            return bool(result.get("unchanged") or result.get("candidate_count") or result.get("theme_count"))
        if slot == AI:
            return result.get("ai_status") in ("ready", "degraded")
        return True

    def _freeze(self, now, actions, *, startup=False, clock=None):
        td = now.date().isoformat()
        done = self._done_by_day.setdefault(td, set())

        def attempt(slot, fn, delay):
            start = clock() if clock else now
            if slot in done or start < self._retry_after.get(slot, start):
                return
            try:
                result = self._run_with_lock(slot, td, fn)
            except Exception as exc:
                logger.warning("Auction %s failed (%s)", slot, type(exc).__name__)
                result = {"ok": False, "reason": "temporary"}
            actions[slot] = result
            if self._success(slot, result):
                done.add(slot)
                self._retry_after.pop(slot, None)
            else:
                self._retry_after[slot] = (clock() if clock else now) + timedelta(seconds=delay)

        stamp = now.strftime("%H:%M:%S")
        if stamp < "09:25:05":
            return
        if startup and stamp >= "09:29:50":
            self._catchup_left[td] = 4
        if stamp <= "09:29:50" or self._catchup_left.get(td, 0):
            attempt(QUANT, lambda: run_0925_quant_freeze(
                self.db, self.settings, trade_date=td, expect_ai=stamp < "09:29:45"
            ), 10)
            if QUANT in actions and td in self._catchup_left:
                self._catchup_left[td] -= 1
        stamp = (clock() if clock else now).strftime("%H:%M:%S")
        if QUANT in done and stamp < "09:29:45":
            attempt(AI, lambda: run_0925_ai_enrichment(self.db, self.settings, trade_date=td, samples=3), 15)
        elif stamp >= "09:29:50" and AI not in done and "AI_EXPIRED" not in done:
            # Close a pending badge after a restart/backoff without scheduling another model request.
            def close_pending():
                return expire_pending_auction(self.settings, td, clock() if clock else now, db=self.db)

            if (td, AI) in self._pending_publish:
                attempt(AI, close_pending, 15)
            else:
                result = self._run_with_lock(AI, td, close_pending)
                if result.get("ok"):
                    done.add("AI_EXPIRED")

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

        fd = "FD_0920"
        if fd not in done and "09:20:05" <= hhmmss <= "09:24:45" and now >= self._retry_after.get(fd, now):
            try:
                actions[fd] = self._run_with_lock(
                    fd, td_iso, lambda: capture_0920_fd_frame(self.db, self.settings, trade_date=td_iso),
                )
            except Exception as exc:
                logger.warning("Auction frame failed (%s)", type(exc).__name__)
                actions[fd] = {"ok": False, "reason": "temporary"}
            if self._success(fd, actions[fd]):
                done.add(fd)
                self._retry_after.pop(fd, None)
            else:
                self._retry_after[fd] = (now if now_cn else _cst_now()) + timedelta(seconds=10)

        self._freeze(now, actions, clock=None if now_cn else _cst_now)

        if "SETTLE_1535" not in done and "15:35:00" <= hhmmss <= "16:45:00":

            def _settle() -> dict[str, Any]:
                s = settle_auction_outcomes(self.db, trade_date=td_iso)
                bands = recompute_calibration_bands(self.db, as_of_date=td_iso)
                return {"settled": s, "bands": len(bands)}

            actions["SETTLE_1535"] = self._run_with_lock("SETTLE_1535", td_iso, _settle)

            if self._success("SETTLE_1535", actions["SETTLE_1535"]):
                done.add("SETTLE_1535")

        return {"trade_date": td_iso, "hhmmss": hhmmss, "actions": actions}

    def _backfill(self) -> None:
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

    def _loop(self) -> None:
        # Never put multi-month backfills ahead of the opening batch.
        try:
            now = _cst_now()
            if session_day(now.date()) and now.strftime("%H:%M:%S") >= "09:25:05":
                td = now.date().isoformat()
                count = self.db.fetch_scalar(
                    "SELECT COUNT(*) FROM auction_candidates_daily WHERE trade_date=? AND is_frozen=TRUE",
                    [td],
                )
                if not count:
                    self._freeze(now, {}, startup=True, clock=_cst_now)
        except Exception as exc:
            logger.warning("Startup auction catch-up skipped (%s)", type(exc).__name__)
        backfilled = False
        while not self._stop.is_set():
            now = _cst_now()
            try:
                self.tick_once()
                if not backfilled and not ("09:19" <= now.strftime("%H:%M") <= "09:30"):
                    self._backfill()
                    backfilled = True
            except Exception as exc:
                logger.warning("CallAuctionScheduler tick failed: %s", type(exc).__name__)
            if self._stop.wait(timeout=self._poll_interval_seconds(now)):
                break
