"""Publication outcomes and a timer advanced only by a real periodic attempt."""

import logging

from app.storage.snapshot_publisher import (
    READY,
    Publication,
    publish_duckdb_snapshot,
    publish_snapshot_result,
)

logger = logging.getLogger(__name__)


def should_publish_duckdb_snapshot(now_ts, last_pub_ts, worker_settings):
    return now_ts - last_pub_ts >= float(worker_settings.duckdb_publish_interval_seconds)


def attempt(db, path, publisher, due=True) -> Publication:
    if not path:
        return "disabled"
    if not due:
        return "not_due"
    try:
        if publisher is publish_duckdb_snapshot:
            return publish_snapshot_result(db, path)
        result = publisher(db, path)
        if isinstance(result, str) and result in (*READY, "not_due", "disabled", "failed"):
            return result
        return "copied" if result is True else "failed"
    except Exception as exc:
        logger.warning("DuckDB publish failed (disk/IO error), deferring retry (%s)", type(exc).__name__)
        return "failed"


def details(status):
    return {"publication": status, "duckdb_ready": status in READY, "duckdb_published": status == "copied"}


class Schedule:
    def __init__(self, settings, publisher, clock):
        self.settings = settings
        self.publisher = publisher
        self.clock = clock
        self.last = float("-inf")
        self.status = "disabled"

    def due(self):
        return bool(self.settings.duckdb_publish_path.strip()) and should_publish_duckdb_snapshot(
            self.clock(), self.last, self.settings
        )

    def publish(self, db, path):
        self.status = attempt(db, path, self.publisher)
        if self.status in (*READY, "failed"):
            self.last = self.clock()
        return self.status

    def ready(self, db, path):
        return self.publish(db, path) in READY
