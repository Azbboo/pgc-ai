"""Persisted & runtime OpenAI-compatible LLM configuration service (zero secret leakage)."""

from __future__ import annotations

import threading
from typing import Any

from app.config import Settings, get_settings
from app.domains.admin.settings_store import KEY_LLM_CONFIG, get_setting, set_setting
from app.storage.duckdb_client import DuckDBClient

_runtime_llm_lock = threading.Lock()
_runtime_llm_cfg: dict[str, str] = {}


def _apply_dict_to_runtime(raw: Any) -> dict[str, str]:
    _runtime_llm_cfg.clear()
    if isinstance(raw, dict):
        base_url = str(raw.get("base_url") or "").strip().rstrip("/")
        model = str(raw.get("model") or "").strip()
        fast_model = str(raw.get("fast_model") or "").strip()
        reasoning_model = str(raw.get("reasoning_model") or "").strip()
        api_key = str(raw.get("api_key") or "").strip()
        if base_url:
            _runtime_llm_cfg["base_url"] = base_url
        if model:
            _runtime_llm_cfg["model"] = model
        if fast_model:
            _runtime_llm_cfg["fast_model"] = fast_model
        if reasoning_model:
            _runtime_llm_cfg["reasoning_model"] = reasoning_model
        if api_key:
            _runtime_llm_cfg["api_key"] = api_key
    return dict(_runtime_llm_cfg)


def load_persisted_llm_config(db: DuckDBClient | None) -> dict[str, str]:
    """Load `llm_config` from `platform_settings` on startup/reset (safe when key missing)."""
    raw: Any = None
    if db is not None:
        try:
            raw = get_setting(db, KEY_LLM_CONFIG, None)
        except Exception:
            raw = None
    with _runtime_llm_lock:
        return _apply_dict_to_runtime(raw)


def set_runtime_llm_config(
    base_url: str | None,
    model: str | None,
    api_key: str | None,
    *,
    fast_model: str | None = None,
    reasoning_model: str | None = None,
    db: DuckDBClient | None = None,
    updated_by: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Update runtime LLM config and persist into `platform_settings` when `db` is provided."""
    with _runtime_llm_lock:
        if base_url is not None:
            clean_url = base_url.strip().rstrip("/")
            if clean_url:
                _runtime_llm_cfg["base_url"] = clean_url
            else:
                _runtime_llm_cfg.pop("base_url", None)
        if model is not None:
            clean_model = model.strip()
            if clean_model:
                _runtime_llm_cfg["model"] = clean_model
            else:
                _runtime_llm_cfg.pop("model", None)
        if fast_model is not None:
            clean_fast = fast_model.strip()
            if clean_fast:
                _runtime_llm_cfg["fast_model"] = clean_fast
            else:
                _runtime_llm_cfg.pop("fast_model", None)
        if reasoning_model is not None:
            clean_reason = reasoning_model.strip()
            if clean_reason:
                _runtime_llm_cfg["reasoning_model"] = clean_reason
            else:
                _runtime_llm_cfg.pop("reasoning_model", None)
        if api_key is not None:
            clean_key = api_key.strip()
            if clean_key:
                _runtime_llm_cfg["api_key"] = clean_key
            else:
                _runtime_llm_cfg.pop("api_key", None)
        snapshot = dict(_runtime_llm_cfg)

    if db is not None:
        set_setting(db, KEY_LLM_CONFIG, snapshot, updated_by=updated_by)

    return get_redacted_llm_status(settings=settings, db=db)


def resolve_llm_for_tier(
    tier: str = "default",
    settings: Settings | None = None,
    db: DuckDBClient | None = None,
) -> tuple[str, str, str | None]:
    """Resolve (base_url, model, api_key) for 'fast' | 'reasoning' | 'default' tiers."""
    base_url, default_model, api_key = _resolve_llm_effective(settings=settings, db=db)
    cfg = settings or get_settings()
    clean_tier = (tier or "default").strip().lower()
    with _runtime_llm_lock:
        fast_m = _runtime_llm_cfg.get("fast_model") or cfg.llm_fast_model.strip()
        reason_m = _runtime_llm_cfg.get("reasoning_model") or cfg.llm_reasoning_model.strip()
    if clean_tier == "fast" and fast_m:
        return base_url, fast_m, api_key
    if clean_tier == "reasoning" and reason_m:
        return base_url, reason_m, api_key
    return base_url, default_model, api_key


def _resolve_llm_effective(
    settings: Settings | None = None,
    db: DuckDBClient | None = None,
) -> tuple[str, str, str | None]:
    cfg = settings or get_settings()
    with _runtime_llm_lock:
        if db is not None and not _runtime_llm_cfg:
            try:
                raw = get_setting(db, KEY_LLM_CONFIG, None)
                if isinstance(raw, dict):
                    _apply_dict_to_runtime(raw)
            except Exception:
                pass
        base_url = _runtime_llm_cfg.get("base_url") or cfg.llm_base_url.rstrip("/")
        model = _runtime_llm_cfg.get("model") or cfg.llm_model
        api_key = _runtime_llm_cfg.get("api_key") or cfg.resolve_llm_api_key()
    return base_url, model, api_key


def get_redacted_llm_status(
    settings: Settings | None = None,
    *,
    db: DuckDBClient | None = None,
) -> dict[str, Any]:
    base_url, model, api_key = _resolve_llm_effective(settings, db=db)
    _, fast_model, _ = resolve_llm_for_tier("fast", settings=settings, db=db)
    _, reasoning_model, _ = resolve_llm_for_tier("reasoning", settings=settings, db=db)
    return {
        "llm_configured": bool(api_key),
        "base_url": base_url,
        "model": model,
        "fast_model": fast_model,
        "reasoning_model": reasoning_model,
        "engine_mode": "大模型实时研判" if api_key else "内置量化策略引擎（填密钥可升级大模型）",
    }
