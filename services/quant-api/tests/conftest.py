"""Isolate pytest from host ~/.meoz/config.json so all unit & contract tests run 100% deterministically offline."""

from __future__ import annotations

import pytest

import app.config as cfg_mod


@pytest.fixture(autouse=True)
def _isolate_home_meoz_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cfg_mod, "_load_meoz_key_from_home_config", lambda: None)
    monkeypatch.delenv("MEOZ_API_KEY", raising=False)
    cfg_mod.get_settings.cache_clear()
    yield
    cfg_mod.get_settings.cache_clear()
