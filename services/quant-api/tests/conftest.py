"""Isolate pytest from host ~/.meoz/config.json & external Redis/PG so unit tests run deterministically."""

from __future__ import annotations

import pytest

import app.config as cfg_mod
from app.infra.redis_client import reset_redis_runtime


@pytest.fixture(autouse=True)
def _isolate_home_meoz_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cfg_mod, "_load_meoz_key_from_home_config", lambda: None)
    monkeypatch.delenv("MEOZ_API_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    cfg_mod.get_settings.cache_clear()
    reset_redis_runtime(None)
    yield
    reset_redis_runtime(None)
    cfg_mod.get_settings.cache_clear()
