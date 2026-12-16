"""Atomic DuckDB snapshot publisher for single-writer Worker -> read-only API distribution."""

from __future__ import annotations

import logging
import os
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger("pgc_ai.snapshot_publisher")


def _fsync_file(path: Path) -> None:
    with path.open("rb") as fh:
        os.fsync(fh.fileno())


def _fsync_dir(directory: Path) -> None:
    try:
        fd = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def publish_duckdb_file(
    *,
    conn: Any,
    lock: threading.RLock,
    source_path: Path,
    target_path: str | Path,
) -> bool:
    """Checkpoint WAL on writer `conn` and atomically publish `source_path` to `target_path`."""
    dst = Path(target_path)
    if str(source_path) == ":memory:" or not str(target_path).strip():
        return False
    try:
        if source_path.resolve() == dst.resolve():
            return False
    except OSError:
        if str(source_path) == str(dst):
            return False

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.parent / f".{dst.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}"
    dst_wal = Path(f"{dst}.wal")

    try:
        with lock:
            try:
                conn.execute("CHECKPOINT")
            except Exception as exc:
                logger.warning("DuckDB CHECKPOINT before snapshot publish failed (%s): %s", source_path, exc)
            if not source_path.is_file() or source_path.stat().st_size <= 0:
                return False
            shutil.copy2(source_path, tmp)
            _fsync_file(tmp)

        # Remove any stale WAL adjacent to the read-only snapshot before readers reopen it.
        dst_wal.unlink(missing_ok=True)
        os.replace(tmp, dst)
        dst_wal.unlink(missing_ok=True)
        _fsync_dir(dst.parent)
        return True
    finally:
        tmp.unlink(missing_ok=True)


def publish_duckdb_snapshot(db: Any, target_path: str | Path) -> bool:
    """Publish A-share DuckDBClient (or DualLayerStorageClient.olap) atomically to `target_path`."""
    olap = getattr(db, "olap", db)
    if getattr(olap, "read_only", False):
        return False
    src = getattr(olap, "db_path", None)
    conn = getattr(olap, "_conn", None)
    lock = getattr(olap, "_lock", None)
    if src is None or conn is None or lock is None:
        return False
    return publish_duckdb_file(
        conn=conn,
        lock=lock,
        source_path=Path(src),
        target_path=target_path,
    )
