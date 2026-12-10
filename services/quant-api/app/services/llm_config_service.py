"""Persisted & runtime OpenAI-compatible LLM configuration service (zero secret leakage)."""

from __future__ import annotations

import threading
from typing import Any

from app.config import Settings, get_settings
from app.domains.admin.settings_store import KEY_LLM_CONFIG, get_setting, set_setting
from app.infra.secret_crypto import decrypt_secret, encrypt_secret
from app.storage.duckdb_client import DuckDBClient

_runtime_llm_lock = threading.Lock()
_runtime_llm_cfg: dict[str, str] = {}


def _apply_dict_to_runtime(raw: Any, *, settings: Settings | None = None) -> dict[str, str]:
    _runtime_llm_cfg.clear()
    if isinstance(raw, dict):
        base_url = str(raw.get("base_url") or "").strip().rstrip("/")
        model = str(raw.get("model") or "").strip()
        fast_model = str(raw.get("fast_model") or "").strip()
        reasoning_model = str(raw.get("reasoning_model") or "").strip()
        pro_model = str(raw.get("pro_model") or "").strip()
        risk_model = str(raw.get("risk_model") or "").strip()
        api_key = decrypt_secret(raw.get("api_key"), settings=settings)
        if base_url:
            _runtime_llm_cfg["base_url"] = base_url
        if model:
            _runtime_llm_cfg["model"] = model
        if fast_model:
            _runtime_llm_cfg["fast_model"] = fast_model
        if reasoning_model:
            _runtime_llm_cfg["reasoning_model"] = reasoning_model
        if pro_model:
            _runtime_llm_cfg["pro_model"] = pro_model
        if risk_model:
            _runtime_llm_cfg["risk_model"] = risk_model
        if api_key:
            _runtime_llm_cfg["api_key"] = api_key
    return dict(_runtime_llm_cfg)


def load_persisted_llm_config(
    db: DuckDBClient | None,
    *,
    settings: Settings | None = None,
) -> dict[str, str]:
    """Load `llm_config` from `platform_settings` on startup/reset (decrypting any `enc:v1:` secrets)."""
    raw: Any = None
    if db is not None:
        try:
            raw = get_setting(db, KEY_LLM_CONFIG, None)
        except Exception:
            raw = None
    with _runtime_llm_lock:
        return _apply_dict_to_runtime(raw, settings=settings)


def set_runtime_llm_config(
    base_url: str | None,
    model: str | None,
    api_key: str | None,
    *,
    fast_model: str | None = None,
    reasoning_model: str | None = None,
    pro_model: str | None = None,
    risk_model: str | None = None,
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
        for field_name, val in (
            ("model", model),
            ("fast_model", fast_model),
            ("reasoning_model", reasoning_model),
            ("pro_model", pro_model),
            ("risk_model", risk_model),
            ("api_key", api_key),
        ):
            if val is not None:
                clean_val = val.strip()
                if clean_val:
                    _runtime_llm_cfg[field_name] = clean_val
                else:
                    _runtime_llm_cfg.pop(field_name, None)
        snapshot = dict(_runtime_llm_cfg)

    if db is not None:
        persisted = dict(snapshot)
        if persisted.get("api_key"):
            persisted["api_key"] = encrypt_secret(persisted["api_key"], settings=settings)
        set_setting(db, KEY_LLM_CONFIG, persisted, updated_by=updated_by)

    return get_redacted_llm_status(settings=settings, db=db)


def resolve_llm_for_tier(
    tier: str = "default",
    settings: Settings | None = None,
    db: DuckDBClient | None = None,
) -> tuple[str, str, str | None]:
    """Resolve (base_url, model, api_key) for 'fast' | 'reasoning' | 'pro' | 'risk' | 'default' tiers."""
    base_url, default_model, api_key = _resolve_llm_effective(settings=settings, db=db)
    cfg = settings or get_settings()
    clean_tier = (tier or "default").strip().lower()
    with _runtime_llm_lock:
        fast_m = _runtime_llm_cfg.get("fast_model") or cfg.llm_fast_model.strip()
        reason_m = _runtime_llm_cfg.get("reasoning_model") or cfg.llm_reasoning_model.strip()
        pro_m = _runtime_llm_cfg.get("pro_model") or cfg.llm_pro_model.strip()
        risk_m = _runtime_llm_cfg.get("risk_model") or cfg.llm_risk_model.strip()
    if clean_tier == "fast" and fast_m:
        return base_url, fast_m, api_key
    if clean_tier == "reasoning" and reason_m:
        return base_url, reason_m, api_key
    if clean_tier == "pro":
        return base_url, pro_m or fast_m or default_model, api_key
    if clean_tier == "risk":
        return base_url, risk_m or reason_m or default_model, api_key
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
                    _apply_dict_to_runtime(raw, settings=cfg)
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
    _, pro_model, _ = resolve_llm_for_tier("pro", settings=settings, db=db)
    _, risk_model, _ = resolve_llm_for_tier("risk", settings=settings, db=db)
    return {
        "llm_configured": bool(api_key),
        "base_url": base_url,
        "model": model,
        "fast_model": fast_model,
        "reasoning_model": reasoning_model,
        "pro_model": pro_model,
        "risk_model": risk_model,
        "engine_mode": "大模型实时研判" if api_key else "内置量化策略引擎（填密钥可升级大模型）",
    }
