"""Atomically publish one stable checkpoint per committed generation and target."""

from __future__ import annotations

import errno
import os
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any, Literal

from app.storage.snapshot_generation import PublicationState

Publication = Literal["copied", "up_to_date", "not_due", "failed", "disabled"]
READY = ("copied", "up_to_date")


def _fsync_file(path: Path) -> None:
    with path.open("rb") as fh:
        os.fsync(fh.fileno())


def _fsync_dir(directory: Path) -> None:
    try:
        fd = os.open(str(directory), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.ENOTSUP, errno.ENOSYS):
            raise


def _signature(path):
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return (st.st_ino, st.st_size, st.st_mtime_ns) if st.st_size else None


def _publish(conn, lock, source_path, target_path, state=None) -> Publication:
    if str(source_path) == ":memory:" or not str(target_path).strip():
        return "disabled"
    with lock:
        src = source_path.resolve()
        dst = Path(target_path).absolute()
        dst = dst.parent.resolve() / dst.name
        wal = Path(f"{dst}.wal")
        tracked = isinstance(state, PublicationState)
        previous = state.targets.pop(dst, None) if tracked else None
        protected = (src, Path(f"{src}.wal"))
        if dst.is_symlink() or wal.is_symlink() or dst in protected or wal in protected:
            return "failed"
        if any(path.exists() and original.exists() and original.samefile(path)
               for path in (dst, wal) for original in protected):
            return "failed"
        if tracked:
            if state.pending is not None:
                return "failed"
            generation = state.generation
            signature = _signature(dst)
            if signature and previous == (generation, signature) and not _signature(wal):
                state.targets[dst] = previous
                return "up_to_date"

        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.parent / f".{dst.name}.tmp.{os.getpid()}.{uuid.uuid4().hex}"
        try:
            conn.execute("CHECKPOINT")
            if not _signature(src):
                return "failed"
            shutil.copy2(src, tmp)
            _fsync_file(tmp)
            expected = _signature(tmp)
            if not expected or expected[1] != src.stat().st_size:
                return "failed"
            # Only the publisher-owned, read-only destination can have a stale WAL.
            wal.unlink(missing_ok=True)
            os.replace(tmp, dst)
            _fsync_dir(dst.parent)
            if _signature(dst) != expected or _signature(wal):
                return "failed"
            if tracked:
                state.targets[dst] = (generation, expected)
            return "copied"
        finally:
            tmp.unlink(missing_ok=True)


def publish_duckdb_file(
    *, conn: Any, lock: threading.RLock, source_path: Path, target_path: str | Path,
) -> bool:
    return _publish(conn, lock, source_path, target_path) == "copied"


def publish_snapshot_result(db: Any, target_path: str | Path) -> Publication:
    olap = getattr(db, "olap", db)
    if getattr(olap, "read_only", False):
        return "disabled"
    src = getattr(olap, "db_path", None)
    conn = getattr(olap, "_conn", None)
    lock = getattr(olap, "_lock", None)
    if src is None or conn is None or lock is None:
        return "failed"
    return _publish(conn, lock, Path(src), target_path, getattr(olap, "_publication", None))


def publish_duckdb_snapshot(db: Any, target_path: str | Path) -> bool:
    """Compatibility for auction and manual callers which require a ready file."""
    return publish_snapshot_result(db, target_path) in READY
