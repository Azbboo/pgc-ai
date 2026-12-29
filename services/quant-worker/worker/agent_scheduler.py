"""Unified Trading & Intelligence Agent Full-Day Scheduler for `quant-worker` (ADR-004 + ADR-005).

Runs in the standalone worker process (never in horizontal API replicas):
- 08:45 CN time: PREMARKET_0845 (overnight overseas/announcements + Atlas mapping + brief)
- 09:26 CN time: AUCTION_0926 (09:25 auction R08 confirm vs >=+6% trap check)
- 09:30-15:00 every N mins (default 20m): INTRADAY_ALERT (materiality-gated zero-LLM on noise)
- 15:25 CN time: POSTMARKET_1525 (zero-LLM T+1/T+3 decision ledger settlement)
- 17:30 CN time: POSTMARKET_1730 (LHB + hybrid funnel + episodic memories + S-grade silent auto-sync)
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.config import Settings  # noqa: E402
from app.domains.market import sessions  # noqa: E402
from app.domains.trading_agent.daily_orchestrator import (  # noqa: E402
    get_agent_policy,
    run_scheduled_slot,
)
from app.storage.duckdb_client import DuckDBClient  # noqa: E402

logger = logging.getLogger("pgc.worker.agent_scheduler")
CN_TZ = ZoneInfo("Asia/Shanghai")


def run_agent_slot_sync(
    db: DuckDBClient,
    settings: Settings,
    *,
    slot_kind: str = "POSTMARKET_1730",
    trade_date: str | None = None,
    offline_only: bool = False,
) -> dict[str, Any]:
    """Synchronously execute one Agent schedule slot (used by `--once` and scheduler ticks)."""
    if slot_kind == "POSTMARKET_1730":
        from worker.focus_ai_runner import once

        return asyncio.run(once(db, settings, trade_date, offline_only))
    return asyncio.run(
        run_scheduled_slot(
            db,
            slot_kind=slot_kind,
            trade_date=trade_date,
            offline_only=offline_only,
            settings=settings,
        )
    )


class UnifiedAgentScheduler:
    """Background full-day timeline daemon inside `quant-worker`."""

    def __init__(self, db: DuckDBClient, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._done_slots_by_day: dict[str, set[str]] = {}
        self._last_intraday_ts: float = 0.0

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="pgc-unified-agent-sched", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)

    def _mark_done(self, day_str: str, slot: str) -> None:
        self._done_slots_by_day.setdefault(day_str, set()).add(slot)
        # Keep map tiny
        if len(self._done_slots_by_day) > 5:
            for old in sorted(self._done_slots_by_day)[:-3]:
                self._done_slots_by_day.pop(old, None)

    def _is_done(self, day_str: str, slot: str) -> bool:
        return slot in self._done_slots_by_day.get(day_str, set())

    def tick_once(self, now_cn: datetime | None = None) -> list[str]:
        """Evaluate current Asia/Shanghai clock and trigger due slots (returns triggered slot names)."""
        now = now_cn or datetime.now(CN_TZ)
        now = now.astimezone(CN_TZ) if now.tzinfo else now.replace(tzinfo=CN_TZ)
        from worker import focus_ai_runner as runner

        fired = False
        try:
            fired = asyncio.run(runner.drain(self.db, self.settings, now))
        except Exception as exc:
            logger.warning("focus queue scan unavailable (%s)", type(exc).__name__)
        if not sessions.session_day(now.date()):
            return []
        day_str = now.strftime("%Y-%m-%d")
        hhmm = now.strftime("%H:%M")
        policy = get_agent_policy(self.db)
        triggered: list[str] = []

        def _fire(slot: str) -> None:
            try:
                res = run_agent_slot_sync(self.db, self.settings, slot_kind=slot, trade_date=day_str)
                logger.info("Agent slot %s finished: %s", slot, {k: v for k, v in res.items() if k != "summary_md"})
                self._mark_done(day_str, slot)
                triggered.append(slot)
            except Exception as exc:
                logger.warning("Agent slot %s failed: %s", slot, exc)

        if policy.get("enable_premarket", True) and "08:30" <= hhmm <= "09:15" and not self._is_done(day_str, "PREMARKET_0845"):
            _fire("PREMARKET_0845")
        if policy.get("enable_auction", True) and "09:26" <= hhmm <= "09:32" and not self._is_done(day_str, "AUCTION_0926"):
            _fire("AUCTION_0926")
        if policy.get("enable_intraday", True) and (("09:35" <= hhmm <= "11:30") or ("13:05" <= hhmm <= "14:55")):
            poll_sec = max(300, int(policy.get("intraday_poll_minutes", 20)) * 60)
            if (time.monotonic() - self._last_intraday_ts) >= poll_sec:
                self._last_intraday_ts = time.monotonic()
                try:
                    run_agent_slot_sync(self.db, self.settings, slot_kind="INTRADAY_ALERT", trade_date=day_str)
                    triggered.append("INTRADAY_ALERT")
                except Exception as exc:
                    logger.warning("Intraday agent check failed: %s", exc)
        if policy.get("enable_postmarket", True) and "15:25" <= hhmm <= "16:30" and not self._is_done(day_str, "POSTMARKET_1525"):
            _fire("POSTMARKET_1525")
        if fired:
            self._mark_done(day_str, runner.SLOT)
            triggered.append(runner.SLOT)
        elif policy.get("enable_postmarket", True) and "17:15" <= hhmm <= "20:00" and not self._is_done(day_str, runner.SLOT):
            try:
                row = asyncio.run(runner.prepare(self.db, self.settings, now))
                if row["status"] in ("COMPLETED", "DEGRADED", "BUDGET_CAPPED"):
                    self._mark_done(day_str, runner.SLOT)
            except Exception as exc:
                logger.warning("focus preparation unavailable (%s)", type(exc).__name__)

        return triggered

    def _loop(self) -> None:
        logger.info("PGC-AI UnifiedAgentScheduler loop started.")
        while not self._stop.wait(timeout=30.0):
            self.tick_once()
        logger.info("PGC-AI UnifiedAgentScheduler loop stopped.")
