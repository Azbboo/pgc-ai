"""Self-contained pytest fixtures and host-isolation guards for PGC-AI ADR-003 E2E tests."""

from __future__ import annotations

import importlib.util
import os
import uuid
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import httpx
import pytest
from helpers.server_harness import get_api_url, get_web_url, get_ws_intraday_url


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def _clear_app_caches() -> None:
    """Safely clear app singletons/caches when quant-api modules are loaded."""
    if _module_available("app.config"):
        import app.config as cfg_mod

        cfg_mod.get_settings.cache_clear()
    if _module_available("app.infra.redis_client"):
        from app.infra.redis_client import reset_redis_runtime

        reset_redis_runtime(None)
    if _module_available("app.storage.duckdb_client"):
        from app.storage.duckdb_client import reset_db_singleton

        reset_db_singleton(None)
    if _module_available("app.storage.us_duckdb_client"):
        from app.storage.us_duckdb_client import reset_us_duckdb_singleton

        reset_us_duckdb_singleton(None)
    if _module_available("app.connectors.meoz_adapter"):
        from app.connectors.meoz_adapter import close_shared_meoz_adapter

        close_shared_meoz_adapter()
    if _module_available("app.connectors.us_market.massive_adapter"):
        try:
            from app.connectors.us_market.massive_adapter import (
                close_shared_massive_adapter,
            )

            close_shared_massive_adapter()
        except ImportError:
            pass
    if _module_available("app.services.agent_service"):
        try:
            import app.services.agent_service as agent_svc

            with agent_svc._runtime_llm_lock:
                agent_svc._runtime_llm_cfg.clear()
        except (ImportError, AttributeError):
            pass


@pytest.fixture(autouse=True)
def _isolate_adr003_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Isolate every test from host ~/.meoz/config.json, live secrets, and external PG/Redis."""
    fake_home = tmp_path / "isolated_home"
    fake_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(fake_home))

    for env_key in (
        "MEOZ_API_KEY",
        "MASSIVE_API_KEY",
        "DATABASE_URL",
        "REDIS_URL",
        "LLM_API_KEY",
        "JWT_SECRET_KEY",
    ):
        monkeypatch.delenv(env_key, raising=False)

    if _module_available("app.config"):
        import app.config as cfg_mod

        monkeypatch.setattr(cfg_mod, "_load_meoz_key_from_home_config", lambda: None)

    _clear_app_caches()
    yield
    _clear_app_caches()


@pytest.fixture
def adr003_tmp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Configure isolated DuckDB/Parquet paths and ephemeral admin credentials."""
    duckdb_path = tmp_path / "pgc_ai_adr003_e2e.duckdb"
    us_duckdb_path = tmp_path / "pgc_us_options_adr003_e2e.duckdb"
    us_parquet_dir = tmp_path / "us_parquet"
    us_parquet_dir.mkdir(parents=True, exist_ok=True)

    admin_user = (
        os.environ.get("PGC_E2E_ADMIN_USERNAME", "").strip()
        or f"adr003_admin_{uuid.uuid4().hex[:8]}"
    )
    admin_pass = (
        os.environ.get("PGC_E2E_ADMIN_PASSWORD", "").strip()
        or f"Adm!{uuid.uuid4().hex[:12]}"
    )

    monkeypatch.setenv("DUCKDB_PATH", str(duckdb_path))
    monkeypatch.setenv("US_DUCKDB_PATH", str(us_duckdb_path))
    monkeypatch.setenv("US_PARQUET_DIR", str(us_parquet_dir))
    monkeypatch.setenv("PGC_ENV", "development")
    monkeypatch.setenv("AUTO_SEED_FALLBACK", "true")
    monkeypatch.setenv("ENABLE_EMBEDDED_SCHEDULERS", "false")
    monkeypatch.setenv("ADMIN_BOOTSTRAP_USERNAME", admin_user)
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", admin_pass)

    _clear_app_caches()
    return {
        "tmp_path": tmp_path,
        "duckdb_path": duckdb_path,
        "us_duckdb_path": us_duckdb_path,
        "us_parquet_dir": us_parquet_dir,
        "admin_username": admin_user,
        "admin_password": admin_pass,
    }


@pytest.fixture
def adr003_api_client(adr003_tmp_env: dict[str, Any]) -> Iterator[Any]:
    """Yield live httpx.Client when PGC_E2E_API_URL is set, else in-process TestClient with active lifespan."""
    live_api_url = os.environ.get("PGC_E2E_API_URL", "").strip()
    if live_api_url:
        with httpx.Client(base_url=live_api_url.rstrip("/"), timeout=25.0) as client:
            yield client
        return

    from app.main import create_app
    from fastapi.testclient import TestClient

    _clear_app_caches()
    app = create_app()
    with TestClient(app) as client:
        yield client
    _clear_app_caches()


@pytest.fixture
def make_client(adr003_api_client: Any) -> Iterator[Callable[[], Any]]:
    """Factory creating independent cookie-isolated clients sharing the active app/lifespan."""
    live_api_url = os.environ.get("PGC_E2E_API_URL", "").strip()
    stack = ExitStack()

    def _factory() -> Any:
        if live_api_url:
            client = httpx.Client(base_url=live_api_url.rstrip("/"), timeout=25.0)
            stack.callback(client.close)
            return client

        from fastapi.testclient import TestClient

        app = adr003_api_client.app
        client = TestClient(app)
        stack.callback(lambda c=client: httpx.Client.close(c))
        return client

    try:
        yield _factory
    finally:
        stack.close()


@pytest.fixture
def api_base_url() -> str:
    return get_api_url()


@pytest.fixture
def web_base_url() -> str:
    return get_web_url()


@pytest.fixture
def ws_intraday_url() -> str:
    return get_ws_intraday_url()
