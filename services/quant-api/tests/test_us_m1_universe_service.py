"""M1 Tests: US Elite Options Universe Seed & Domain CRUD Service."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.us_options import (
    DEFAULT_US_ELITE_POOL,
    delete_us_universe_symbol,
    ensure_us_universe_seeded,
    list_us_universe,
    normalize_us_symbol,
    update_us_universe_symbol,
    upsert_us_universe_symbol,
)
from app.storage.duckdb_client import DuckDBClient


def test_normalize_us_symbol_preserves_us_and_occ_casing() -> None:
    assert normalize_us_symbol(" spy ") == "SPY"
    assert normalize_us_symbol("brk.b") == "BRK.B"
    assert normalize_us_symbol("o:nvda261218c00150000") == "O:NVDA261218C00150000"

    with pytest.raises(ValueError):
        normalize_us_symbol("")
    with pytest.raises(ValueError):
        normalize_us_symbol("SPY QQQ")


def test_us_universe_seed_idempotency_and_crud(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "universe.duckdb", DEFAULT_SCHEMA_PATH)

    inserted = ensure_us_universe_seeded(db)
    assert inserted == 25
    assert len(DEFAULT_US_ELITE_POOL) == 25
    # Idempotent second call
    assert ensure_us_universe_seeded(db) == 0

    rows = list_us_universe(db, enabled_only=True)
    assert len(rows) == 25
    symbols = {r["symbol"] for r in rows}
    for expected in ("SPY", "QQQ", "IWM", "TLT", "GLD", "NVDA", "TSLA", "COIN", "MSTR", "BABA"):
        assert expected in symbols

    # Upsert new symbol
    created = upsert_us_universe_symbol(
        db,
        symbol="soxl",
        name_cn="三倍做多半导体ETF",
        sector="杠杆ETF",
        asset_class="ETF",
        enabled=True,
        sort_order=99,
    )
    assert created["symbol"] == "SOXL"
    assert created["asset_class"] == "ETF"

    # Reject OCC symbol or invalid asset_class in pool
    with pytest.raises(HTTPException) as exc_occ:
        upsert_us_universe_symbol(db, symbol="O:NVDA261218C00150000", name_cn="非法期权")
    assert exc_occ.value.status_code == 400

    with pytest.raises(HTTPException) as exc_ac:
        upsert_us_universe_symbol(db, symbol="SNOW", name_cn="Snowflake", asset_class="CRYPTO")
    assert exc_ac.value.status_code == 400

    # Update & filter enabled_only
    updated = update_us_universe_symbol(db, "SOXL", enabled=False, sector="半导体杠杆")
    assert updated["enabled"] is False
    assert updated["sector"] == "半导体杠杆"
    assert all(r["symbol"] != "SOXL" for r in list_us_universe(db, enabled_only=True))
    assert any(r["symbol"] == "SOXL" for r in list_us_universe(db, enabled_only=False))

    # Delete + 404 checks
    deleted = delete_us_universe_symbol(db, "SOXL")
    assert deleted == {"deleted": True, "symbol": "SOXL"}

    with pytest.raises(HTTPException) as exc_404:
        update_us_universe_symbol(db, "UNKNOWN", name_cn="不存在")
    assert exc_404.value.status_code == 404

    with pytest.raises(HTTPException) as exc_del_404:
        delete_us_universe_symbol(db, "UNKNOWN")
    assert exc_del_404.value.status_code == 404

    db.close()


def test_us_universe_missing_underscore_symbol_returns_404_while_post_strict(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "universe_underscore.duckdb", DEFAULT_SCHEMA_PATH)
    ensure_us_universe_seeded(db)

    with pytest.raises(HTTPException) as exc_patch:
        update_us_universe_symbol(db, "NO_SUCH_SYM", enabled=False)
    assert exc_patch.value.status_code == 404

    with pytest.raises(HTTPException) as exc_delete:
        delete_us_universe_symbol(db, "NO_SUCH_SYM")
    assert exc_delete.value.status_code == 404

    with pytest.raises(HTTPException) as exc_empty:
        update_us_universe_symbol(db, "   ", enabled=False)
    assert exc_empty.value.status_code == 400

    with pytest.raises(HTTPException) as exc_long:
        delete_us_universe_symbol(db, "X" * 33)
    assert exc_long.value.status_code == 400

    with pytest.raises(HTTPException) as exc_post:
        upsert_us_universe_symbol(db, symbol="NO_SUCH_SYM", name_cn="非法下划线")
    assert exc_post.value.status_code == 400

    db.close()
