"""Per-writer publication deadlines shared by daemon and manual entry points."""

import errno
import logging
import threading
from pathlib import Path
from weakref import WeakKeyDictionary

from app.storage.snapshot_generation import PublicationState
from app.storage.snapshot_publisher import (
    READY,
    Publication,
    publish_duckdb_snapshot,
    publish_snapshot_result,
)

logger = logging.getLogger(__name__)
_schedules = WeakKeyDictionary()
_registry_lock = threading.Lock()


def should_publish_duckdb_snapshot(now_ts, last_pub_ts, worker_settings):
    return now_ts - last_pub_ts >= float(worker_settings.duckdb_publish_interval_seconds)


def _registered(db, path, default=None):
    state = getattr(getattr(db, "olap", db), "_publication", None)
    if not path or not isinstance(state, PublicationState):
        return default, None
    # Keep the last binding by configured name as well. An unresolvable
    # parent must still share the daemon's retry deadline with commands.
    alias = Path(path)
    error = None
    try:
        dst = alias.absolute()
        key = dst.parent.resolve() / dst.name
    except (RuntimeError, OSError, ValueError) as exc:
        key, error = None, exc
    with _registry_lock:
        targets = _schedules.setdefault(state, {})
        prior = targets.get(("path", alias))
        timer = targets.get(key) if key else prior
        if not timer and prior and prior.failed:
            timer = prior
        if not timer and default is not None:
            timer = _Timer(default.settings, default.clock)
        if timer:
            targets["path", alias] = timer
            if key:
                targets[key] = timer
        return timer, error


def _attempt(db, path, publisher, error=None) -> Publication:
    try:
        if error is not None:
            raise error
        if publisher is publish_duckdb_snapshot:
            return publish_snapshot_result(db, path)
        result = publisher(db, path)
        if isinstance(result, str) and result in (*READY, "not_due", "disabled", "failed"):
            return result
        return "copied" if result is True else "failed"
    except Exception as exc:
        code = getattr(exc, "errno", None)
        reason = "durability not confirmed" if code in {errno.ENOTSUP, errno.ENOSYS, errno.EINVAL} else "retry pending"
        logger.warning("DuckDB publish failed (disk/IO error), %s (%s, errno=%s)", reason, type(exc).__name__, code)
        return "failed"


def attempt(db, path, publisher, due=True) -> Publication:
    if not path:
        return "disabled"
    if not due:
        return "not_due"
    # Direct ingestor and wide-backfill commands also use the daemon's deadline.
    if publisher is publish_duckdb_snapshot:
        timer, error = _registered(db, path)
        if timer:
            return timer.publish(db, path, publisher, error)
        return _attempt(db, path, publisher, error)
    return _attempt(db, path, publisher)


def details(status):
    return {"publication": status, "duckdb_ready": status in READY, "duckdb_published": status == "copied"}


class _Timer:
    def __init__(self, settings, clock):
        self.settings = settings
        self.clock = clock
        self.last = float("-inf")
        self.failed = False
        self.lock = threading.Lock()

    def due(self):
        return should_publish_duckdb_snapshot(self.clock(), self.last, self.settings)

    def publish(self, db, path, publisher, error=None):
        with self.lock:
            if self.failed and not self.due():
                return "not_due"
            outcome = _attempt(db, path, publisher, error)
            if outcome in (*READY, "failed"):
                self.last = self.clock()
                self.failed = outcome == "failed"
            return outcome


class Schedule:
    def __init__(self, settings, publisher, clock):
        self.settings = settings
        self.publisher = publisher
        self.clock = clock
        self._timer = _Timer(settings, clock)
        self.status = "disabled"

    def bind(self, db, path):
        self._timer, _ = _registered(db, path, self._timer)
        return self

    @property
    def last(self):
        return self._timer.last

    def due(self):
        return bool(self.settings.duckdb_publish_path.strip()) and self._timer.due()

    def publish(self, db, path):
        if not path:
            return "disabled"
        timer, error = _registered(db, path, self._timer)
        if str(path) == self.settings.duckdb_publish_path.strip():
            self._timer = timer
        self.status = timer.publish(db, path, self.publisher, error)
        return self.status

    def ready(self, db, path):
        return self.publish(db, path) in READY
