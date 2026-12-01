"""Isolate quant-worker tests from host ~/.meoz/config.json for deterministic offline runs."""

from __future__ import annotations

import pytest

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

import app.config as cfg_mod  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_home_meoz_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cfg_mod, "_load_meoz_key_from_home_config", lambda: None)
    monkeypatch.delenv("MEOZ_API_KEY", raising=False)
    cfg_mod.get_settings.cache_clear()
    yield
    cfg_mod.get_settings.cache_clear()
