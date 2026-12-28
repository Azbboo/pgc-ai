"""Coalesce market refreshes off the ingest loop. The normal publisher checkpoints both tables."""

from __future__ import annotations

import logging
import threading
from datetime import timedelta

from worker.config import ensure_quant_api_importable
from worker.ignition_monitor import scan_ignition, scan_slot

ensure_quant_api_importable()

from app.connectors.meoz_adapter import MeoZAdapter  # noqa: E402
from app.connectors.us_market.sector_etf_fetcher import securities, sync_sector_history  # noqa: E402
from app.domains.cross_market.kpl_sync import sync_subtheme_kpl_members  # noqa: E402
from app.domains.cross_market.store import ensure_tables  # noqa: E402
from app.domains.cross_market.subtheme_pulse import refresh_pulses  # noqa: E402
from app.domains.cross_market.us_trends import last_us_day  # noqa: E402
from app.domains.market import sessions  # noqa: E402
from app.infra.redis_client import get_redis_runtime  # noqa: E402

from worker.latent_pool_store import cache_pool, commit_pulses, inputs_at  # noqa: E402

logger = logging.getLogger(__name__)


def _expected_day(at):
    expected = last_us_day(at.date(), at)
    while expected.weekday() >= 5:
        expected -= timedelta(days=1)
    return expected


def _present(db, expected):
    return {
        r[0]
        for r in db.fetchall_tuples(
            "SELECT symbol FROM us_sector_etf_daily WHERE trade_date=? AND close>0 AND isfinite(close)",
            [expected],
        )
    }


def sync_missing(db, settings, at, stop):
    ensure_tables(db)
    missing = securities().keys() - _present(db, _expected_day(at))
    if missing and not stop.is_set():
        return sync_sector_history(db, settings, cn_date=at.date(), symbols=missing, stop=stop)
    return 0


class CrossMarketSync:
    def __init__(self, db, settings):
        self.db, self.settings = db, settings
        self.stop = threading.Event()
        self.pending = threading.Event()
        self.thread = threading.Thread(target=self._run, name="cross-market", daemon=True)
        self.network = threading.Thread(target=self._download, name="us-sector-history", daemon=True)
        self.last_scan = None
        self.library_day = None
        self.download_day = None
        self.retry_after = None

    def start(self):
        self.pending.set()
        self.thread.start()
        self.network.start()

    def close(self):
        self.stop.set()
        self.pending.set()
        for thread in (self.thread, self.network):
            if thread.is_alive():
                thread.join(timeout=6)

    def _refresh(self, at):
        ensure_tables(self.db)
        days = self.db.fetchall_tuples(
            """WITH latest AS (
                SELECT DISTINCT trade_date FROM screener_daily_snapshot WHERE trade_date<=?
                ORDER BY trade_date DESC LIMIT 4)
            SELECT d.trade_date,count(p.subtheme_code) FROM latest d LEFT JOIN subtheme_daily_pulse p
            USING(trade_date) GROUP BY d.trade_date ORDER BY d.trade_date""",
            [at.date()],
        )
        for day, count in days:
            if self.stop.is_set():
                break
            if day == days[-1][0] or not count:
                closed = day == at.date() and at.hour >= 15 and sessions.session_day(day)
                if closed and self.library_day != day:
                    try:
                        adapter = MeoZAdapter(self.settings)
                        try:
                            if sync_subtheme_kpl_members(self.db, adapter, day, stop=self.stop):
                                self.library_day = day
                        finally:
                            adapter.close()
                    except Exception:
                        logger.warning("Curated membership unavailable, using dated fallback")
                if not closed:
                    refresh_pulses(self.db, day, cutoff_cn=at)
                    continue
                version = inputs_at(self.db, day, at)
                selected = []
                data = refresh_pulses(
                    self.db, day, cutoff_cn=at, latent_out=selected, commit=False, stories=version.stories,
                )
                pool = commit_pulses(self.db, day, at, version, data, selected)
                if pool is not None:
                    cache_pool(get_redis_runtime(self.settings), day, pool)

    def refresh_once(self):
        try:
            self._refresh(sessions.now_cn())
        except Exception:
            logger.warning("Subtheme refresh skipped")

    def _download_once(self, at):
        expected = _expected_day(at)
        morning = "07:45" <= at.strftime("%H:%M") <= "08:35"
        if self.retry_after and (not morning or (expected == self.download_day and at < self.retry_after)):
            return
        self.download_day = expected
        self.retry_after = at + timedelta(minutes=10)
        ensure_tables(self.db)
        before = _present(self.db, expected)
        db = getattr(self.db, "olap", self.db)
        key = "us_sector_etf_daily:insert"
        prior = db.publish_changes[key]
        sync_missing(self.db, self.settings, at, self.stop)
        written = db.publish_changes[key] - prior
        if self.stop.is_set():
            return
        if written:
            self.pending.set()
        # A holiday response can still rewrite many historical bars without adding the expected close.
        if not written or not (_present(self.db, expected) - before):
            self.retry_after = at + timedelta(hours=1)

    def _download(self):
        # Provider timeouts must never delay the five-minute scan or quote ingestion.
        while not self.stop.is_set():
            try:
                self._download_once(sessions.now_cn())
            except Exception:
                logger.warning("Sector history unavailable, retaining previous observations")
            self.stop.wait(30)

    def _run(self):
        runtime = get_redis_runtime(self.settings)
        while not self.stop.is_set():
            requested = self.pending.wait(timeout=15)
            if self.stop.is_set():
                break
            self.pending.clear()
            if requested:
                self.refresh_once()
            at = sessions.now_cn()
            slot = scan_slot(at)
            if slot != self.last_scan:
                self.last_scan = slot
                try:
                    scan_ignition(self.db, runtime, at)
                except Exception:
                    logger.warning("Intraday ignition scan skipped")
