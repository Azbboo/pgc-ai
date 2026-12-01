"""Echelon domain service entrypoint (real limit-pool ladder with offline fallback)."""

from __future__ import annotations

from typing import Any

from app.domains.echelon.fallback_ladder import build_fallback_board_ladder
from app.domains.echelon.real_ladder import build_real_board_ladder
from app.storage.duckdb_client import DuckDBClient


def get_board_ladder_payload(db: DuckDBClient, trade_date: str) -> dict[str, Any]:
    has_real_lp = int(db.fetch_scalar("SELECT COUNT(*) FROM limit_pool_history") or 0) > 0
    if has_real_lp:
        return build_real_board_ladder(db, trade_date)
    return build_fallback_board_ladder(db, trade_date)
