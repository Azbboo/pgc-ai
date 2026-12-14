"""Apply quota, scope confirmation and rule edits under the same owner lock."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext

from fastapi import HTTPException

from app.domains.membership.activation import lock_owner
from app.domains.membership.entitlement import get_user_quota_lock
from app.storage.duckdb_client import DuckDBClient


@contextmanager
def editing_rules(db: DuckDBClient, owner: str, *, nested: bool = False) -> Iterator[DuckDBClient]:
    """Serialize the owner quota and the write, also across PostgreSQL replicas."""
    if not owner or owner == "user-demo-trader":
        raise HTTPException(403, "请先登录个人账户")
    with get_user_quota_lock(owner), nullcontext(db) if nested else db.oltp_transaction() as tx:
        if not nested and hasattr(tx, "oltp"):
            lock_owner(tx, owner)
        yield tx
