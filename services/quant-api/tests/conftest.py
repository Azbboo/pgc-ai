"""Isolate pytest from host ~/.meoz/config.json & external Redis/PG so unit tests run deterministically."""

from __future__ import annotations

from pathlib import Path

import pytest

import app.config as cfg_mod
from app.connectors.us_market.massive_adapter import close_shared_massive_adapter
from app.infra.redis_client import reset_redis_runtime
from app.storage.us_duckdb_client import reset_us_duckdb_singleton


@pytest.fixture(autouse=True)
def _isolate_home_meoz_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Local deployment settings must never affect test data or workspace access.
    monkeypatch.setitem(cfg_mod.Settings.model_config, "env_file", None)
    monkeypatch.delenv("AUTO_SEED_FALLBACK", raising=False)
    monkeypatch.delenv("PGC_ENV", raising=False)
    monkeypatch.delenv("PGC_DEFAULT_REGISTRATION_MODE", raising=False)
    monkeypatch.delenv("PGC_ALLOW_GUEST_WORKSPACE", raising=False)
    monkeypatch.delenv("PGC_DEFAULT_US_MARKET_ENABLED", raising=False)
    monkeypatch.setattr(cfg_mod, "_load_meoz_key_from_home_config", lambda: None)
    monkeypatch.delenv("MEOZ_API_KEY", raising=False)
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setenv("DUCKDB_PATH", str(tmp_path / "isolated-cn.duckdb"))
    monkeypatch.setenv("US_DUCKDB_PATH", str(tmp_path / "isolated-us.duckdb"))
    monkeypatch.setenv("US_PARQUET_DIR", str(tmp_path / "isolated-us"))
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    cfg_mod.get_settings.cache_clear()
    reset_redis_runtime(None)
    close_shared_massive_adapter()
    reset_us_duckdb_singleton(None)
    yield
    close_shared_massive_adapter()
    reset_us_duckdb_singleton(None)
    reset_redis_runtime(None)
    cfg_mod.get_settings.cache_clear()


@pytest.fixture()
def public_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    """Explicitly exercise the supported open-registration / guest-reading deployment."""
    monkeypatch.setenv("PGC_DEFAULT_REGISTRATION_MODE", "open")
    monkeypatch.setenv("PGC_ALLOW_GUEST_WORKSPACE", "true")
    cfg_mod.get_settings.cache_clear()


@pytest.fixture()
def demo_market_data(monkeypatch: pytest.MonkeyPatch) -> None:
    """Explicit opt-in only for tests exercising offline sample data or reseed."""
    monkeypatch.setenv("PGC_ENV", "development")
    monkeypatch.setenv("AUTO_SEED_FALLBACK", "true")
    cfg_mod.get_settings.cache_clear()


@pytest.fixture
def legacy_auction(monkeypatch):
    """Replay only explicit V5 calls, including scorer_version imports bound before this fixture."""
    from app.domains.auction import scorer_version as version

    resolve = version._resolve
    monkeypatch.setattr(version, "_resolve", lambda raw: "v5" if raw == "v5" else resolve(raw))


@pytest.fixture(autouse=True)
def _legacy_daily_replay(request, monkeypatch):
    """The pre-V6 daily replay seeds its own V5 rows without the shared auction desk."""
    if request.node.path.name != "test_daily_briefs_v2.py" or request.node.originalname != (
        "test_auction_replay_rejects_late_freeze_and_uses_previous_close"
    ):
        return
    from app.domains.trading_agent import opening

    request.getfixturevalue("legacy_auction")
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v5")
    assert opening.scorer_version() == "v5"
