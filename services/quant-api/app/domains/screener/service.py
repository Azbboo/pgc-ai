"""Screener & research-pool domain helpers."""

from __future__ import annotations

from typing import Any

from app.services.research_pool_service import list_research_pool
from app.storage.duckdb_client import DuckDBClient


def remove_research_pool_entry(db: DuckDBClient, user_id: str, pool_id: str) -> list[dict[str, Any]]:
    db.execute(
        "DELETE FROM user_research_pool WHERE pool_id = ? AND user_id = ?",
        [pool_id, user_id],
    )
    return list_research_pool(db, user_id)
