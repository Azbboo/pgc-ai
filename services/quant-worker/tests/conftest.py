"""Isolate quant-worker tests from host ~/.meoz/config.json for deterministic offline runs."""

from __future__ import annotations

import pytest

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

import app.config as cfg_mod  # noqa: E402
from app.connectors.us_market.massive_adapter import close_shared_massive_adapter  # noqa: E402
from app.infra.redis_client import reset_redis_runtime  # noqa: E402
from app.storage.us_duckdb_client import reset_us_duckdb_singleton  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_home_meoz_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cfg_mod, "_load_meoz_key_from_home_config", lambda: None)
    monkeypatch.setattr("worker.cross_market_sync.sync_sector_history", lambda *a, **kw: 0)
    monkeypatch.delenv("MEOZ_API_KEY", raising=False)
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("US_DUCKDB_PATH", raising=False)
    monkeypatch.delenv("US_PARQUET_DIR", raising=False)
    cfg_mod.get_settings.cache_clear()
    reset_redis_runtime(None)
    close_shared_massive_adapter()
    reset_us_duckdb_singleton(None)
    yield
    close_shared_massive_adapter()
    reset_us_duckdb_singleton(None)
    reset_redis_runtime(None)
    cfg_mod.get_settings.cache_clear()
