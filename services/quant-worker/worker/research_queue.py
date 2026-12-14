"""Independent research lanes keep interactive checks ahead of low-priority reports."""

import logging
import threading
import time

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.domains.admin.evaluation import runs as evaluations  # noqa: E402
from app.domains.research import queue  # noqa: E402
from app.storage.duckdb_client import DuckDBClient  # noqa: E402

log = logging.getLogger("pgc.worker.research")


def check_once(db: DuckDBClient) -> bool:
    queue.sweep(db)
    return queue.run_once(db) or evaluations.run_once(db)


class ResearchScheduler:
    def __init__(self, db: DuckDBClient):
        self.db = db
        self.stop = threading.Event()
        self.threads = [
            threading.Thread(name="pending-research", target=self._poll, daemon=True, args=(True,)),
            threading.Thread(name="ongoing-research", target=self._poll, daemon=True, args=(False,)),
        ]

    def _poll(self, urgent: bool) -> None:
        maintenance = 0.0
        while not self.stop.is_set():
            try:
                if urgent and time.monotonic() >= maintenance:
                    queue.sweep(self.db)
                    maintenance = time.monotonic() + 15
                if queue.run_once(self.db, urgent=urgent) or (not urgent and evaluations.run_once(self.db)):
                    continue
            except Exception:
                # Never log an exception body or a failed provider request.
                log.warning("Research queue iteration incomplete, retrying after cooldown")
            self.stop.wait(3 if urgent else 5)

    def start(self):
        for thread in self.threads:
            thread.start()

    def close(self):
        self.stop.set()
        for thread in self.threads:
            if thread.ident is not None:
                thread.join(timeout=10.0)
