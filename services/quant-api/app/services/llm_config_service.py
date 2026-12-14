"""Persisted & runtime OpenAI-compatible multi-provider LLM configuration service (zero secret leakage)."""

from __future__ import annotations

import threading
import time
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.domains.admin.settings_store import KEY_LLM_CONFIG, get_setting, set_setting
from app.domains.audit.redaction import REDACTED_VALUE
from app.infra.secret_crypto import decrypt_secret, encrypt_secret
from app.storage.duckdb_client import DuckDBClient

VALID_TIER_ROUTE_KEYS = ("fast", "reasoning", "pro", "risk", "fallback")
_RUNTIME_REFRESH_INTERVAL = 30.0

_runtime_llm_lock = threading.Lock()
_runtime_llm_cfg: dict[str, Any] = {}
_runtime_llm_loaded_at: float = 0.0


def _validated_url(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    try:
        url = urlsplit(value)
        if (url.scheme in {"http", "https"} and url.hostname and url.username is None
                and url.port != 0 and not url.query and not url.fragment
                and not any(c.isspace() or ord(c) < 32 or c == chr(92) for c in value)):
            return value.rstrip("/")
    except ValueError:
        pass
    raise HTTPException(422, "请填写有效的服务地址，地址中不可包含账号、密码或查询参数")


def _sanitize_tier_routes_in(
    raw_routes: Any,
    *,
    existing: dict[str, dict[str, Any]] | None = None,
    decrypt_keys: bool = False,
    settings: Settings | None = None,
) -> dict[str, dict[str, Any]]:
    """Normalize and merge optional per-tier provider overrides (`base_url`, `model`, `api_key`, `enabled`)."""
    out: dict[str, dict[str, Any]] = {
        k: dict(v) for k, v in (existing or {}).items() if k in VALID_TIER_ROUTE_KEYS and isinstance(v, dict)
    }
    if not isinstance(raw_routes, dict):
        return out
    for tier_name, spec in raw_routes.items():
        clean_tier = str(tier_name or "").strip().lower()
        if clean_tier not in VALID_TIER_ROUTE_KEYS:
            continue
        if spec is None:
            out.pop(clean_tier, None)
            continue
        if not isinstance(spec, dict):
            continue
        cur = dict(out.get(clean_tier) or {})
        if "base_url" in spec and spec["base_url"] is not None:
            bu = _validated_url(str(spec["base_url"]))
            if bu:
                cur["base_url"] = bu
            else:
                cur.pop("base_url", None)
        if "model" in spec and spec["model"] is not None:
            m = str(spec["model"]).strip()
            if m:
                cur["model"] = m
            else:
                cur.pop("model", None)
        if "enabled" in spec and spec["enabled"] is not None:
            cur["enabled"] = bool(spec["enabled"])
        elif "enabled" not in cur:
            cur["enabled"] = True
        if "api_key" in spec and spec["api_key"] is not None:
            raw_k = str(spec["api_key"]).strip()
            if raw_k == REDACTED_VALUE:
                pass  # preserve existing key
            elif raw_k == "":
                cur.pop("api_key", None)
            else:
                resolved_k = decrypt_secret(raw_k, settings=settings) if decrypt_keys else raw_k
                if resolved_k:
                    cur["api_key"] = resolved_k
                else:
                    cur.pop("api_key", None)
        if any(cur.get(f) for f in ("base_url", "model", "api_key")) or cur.get("enabled") is False:
            out[clean_tier] = cur
        else:
            out.pop(clean_tier, None)
    return out


def _apply_dict_to_runtime(raw: Any, *, settings: Settings | None = None) -> dict[str, Any]:
    global _runtime_llm_loaded_at
    _runtime_llm_cfg.clear()
    if isinstance(raw, dict):
        base_url = _validated_url(str(raw.get("base_url") or ""))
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
        tier_routes = _sanitize_tier_routes_in(
            raw.get("tier_routes"),
            existing=None,
            decrypt_keys=True,
            settings=settings,
        )
        if tier_routes:
            _runtime_llm_cfg["tier_routes"] = tier_routes
    _runtime_llm_loaded_at = time.monotonic()
    return dict(_runtime_llm_cfg)


def load_persisted_llm_config(
    db: DuckDBClient | None,
    *,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Load `llm_config` from `platform_settings` on startup/reset (decrypting any `enc:v1:` secrets)."""
    raw: Any = None
    if db is not None:
        try:
            raw = get_setting(db, KEY_LLM_CONFIG, None)
        except Exception:
            raw = None
    with _runtime_llm_lock:
        try:
            return _apply_dict_to_runtime(raw, settings=settings)
        except HTTPException:
            # Discard the entire invalid route set, including the associated provider credentials.
            return _apply_dict_to_runtime(None, settings=settings)


def set_runtime_llm_config(
    base_url: str | None,
    model: str | None,
    api_key: str | None,
    *,
    fast_model: str | None = None,
    reasoning_model: str | None = None,
    pro_model: str | None = None,
    risk_model: str | None = None,
    tier_routes: dict[str, dict[str, Any]] | None = None,
    db: DuckDBClient | None = None,
    updated_by: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Update runtime LLM config (including optional per-tier multi-provider routes) & persist encrypted."""
    global _runtime_llm_loaded_at
    with _runtime_llm_lock:
        if tier_routes is not None:
            merged_routes = _sanitize_tier_routes_in(
                tier_routes,
                existing=_runtime_llm_cfg.get("tier_routes") if isinstance(_runtime_llm_cfg.get("tier_routes"), dict) else None,
                decrypt_keys=False,
                settings=settings,
            )
        if base_url is not None:
            clean_url = _validated_url(base_url)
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
        if tier_routes is not None:
            if merged_routes:
                _runtime_llm_cfg["tier_routes"] = merged_routes
            else:
                _runtime_llm_cfg.pop("tier_routes", None)
        _runtime_llm_loaded_at = time.monotonic()
        snapshot: dict[str, Any] = {
            k: ({tk: dict(tv) for tk, tv in v.items()} if k == "tier_routes" and isinstance(v, dict) else v)
            for k, v in _runtime_llm_cfg.items()
        }

    if db is not None:
        persisted = dict(snapshot)
        if persisted.get("api_key"):
            persisted["api_key"] = encrypt_secret(str(persisted["api_key"]), settings=settings)
        if isinstance(persisted.get("tier_routes"), dict):
            enc_routes: dict[str, dict[str, Any]] = {}
            for tk, tv in persisted["tier_routes"].items():
                row = dict(tv)
                if row.get("api_key"):
                    row["api_key"] = encrypt_secret(str(row["api_key"]), settings=settings)
                enc_routes[tk] = row
            persisted["tier_routes"] = enc_routes
        set_setting(db, KEY_LLM_CONFIG, persisted, updated_by=updated_by)

    return get_redacted_llm_status(settings=settings, db=db)


def _ensure_runtime_fresh(db: DuckDBClient | None, cfg: Settings) -> None:
    """Reload runtime LLM config from DB if empty or past 30s multi-replica refresh interval."""
    if db is None:
        return
    now = time.monotonic()
    if not _runtime_llm_cfg or (now - _runtime_llm_loaded_at) >= _RUNTIME_REFRESH_INTERVAL:
        try:
            raw = get_setting(db, KEY_LLM_CONFIG, None)
            if isinstance(raw, dict):
                _apply_dict_to_runtime(raw, settings=cfg)
        except HTTPException:
            _apply_dict_to_runtime(None, settings=cfg)
        except Exception:
            pass


def _resolve_llm_effective(
    settings: Settings | None = None,
    db: DuckDBClient | None = None,
) -> tuple[str, str, str | None]:
    cfg = settings or get_settings()
    with _runtime_llm_lock:
        _ensure_runtime_fresh(db, cfg)
        base_url = _validated_url(str(_runtime_llm_cfg.get("base_url") or cfg.llm_base_url))
        model = str(_runtime_llm_cfg.get("model") or cfg.llm_model)
        api_key = _runtime_llm_cfg.get("api_key") or cfg.resolve_llm_api_key()
    return base_url, model, api_key


def resolve_llm_route_chain(
    tier: str = "default",
    settings: Settings | None = None,
    db: DuckDBClient | None = None,
) -> list[tuple[str, str, str | None]]:
    """Resolve ordered failover chain `[(base_url, model, api_key), ...]` for a given tier."""
    base_url, default_model, api_key = _resolve_llm_effective(settings=settings, db=db)
    cfg = settings or get_settings()
    clean_tier = (tier or "default").strip().lower()
    with _runtime_llm_lock:
        fast_m = str(_runtime_llm_cfg.get("fast_model") or cfg.llm_fast_model or "").strip()
        reason_m = str(_runtime_llm_cfg.get("reasoning_model") or cfg.llm_reasoning_model or "").strip()
        pro_m = str(_runtime_llm_cfg.get("pro_model") or cfg.llm_pro_model or "").strip()
        risk_m = str(_runtime_llm_cfg.get("risk_model") or cfg.llm_risk_model or "").strip()
        raw_routes = _runtime_llm_cfg.get("tier_routes")
        routes: dict[str, dict[str, Any]] = (
            {k: dict(v) for k, v in raw_routes.items() if isinstance(v, dict)}
            if isinstance(raw_routes, dict)
            else {}
        )

    def _legacy_model_for(t: str) -> str:
        if t == "fast" and fast_m:
            return fast_m
        if t == "reasoning" and reason_m:
            return reason_m
        if t == "pro":
            return pro_m or fast_m or default_model
        if t == "risk":
            return risk_m or reason_m or default_model
        return default_model

    candidates: list[tuple[str, str, str | None]] = []

    def _push(bu: str, mdl: str, key: str | None) -> None:
        item = (bu.rstrip("/"), mdl.strip(), key)
        if item[0] and item[1] and item not in candidates:
            candidates.append(item)

    # 1. Explicit per-tier multi-provider route override
    tier_spec = routes.get(clean_tier)
    if tier_spec and tier_spec.get("enabled", True):
        t_url = str(tier_spec.get("base_url") or base_url)
        t_model = str(tier_spec.get("model") or _legacy_model_for(clean_tier))
        t_key = str(tier_spec.get("api_key") or "") or api_key
        _push(t_url, t_model, t_key)

    # 2. Legacy model-tier resolution on primary provider
    _push(base_url, _legacy_model_for(clean_tier), api_key)

    # 3. Explicit multi-provider `fallback` route
    fb_spec = routes.get("fallback")
    if fb_spec and fb_spec.get("enabled", True):
        fb_url = str(fb_spec.get("base_url") or base_url)
        fb_model = str(fb_spec.get("model") or default_model)
        fb_key = str(fb_spec.get("api_key") or "") or api_key
        _push(fb_url, fb_model, fb_key)

    # 4. Global default route as final anchor
    _push(base_url, default_model, api_key)

    keyed = [c for c in candidates if c[2]]
    return keyed if keyed else candidates[:1]


def resolve_llm_for_tier(
    tier: str = "default",
    settings: Settings | None = None,
    db: DuckDBClient | None = None,
) -> tuple[str, str, str | None]:
    """Resolve primary `(base_url, model, api_key)` for 'fast' | 'reasoning' | 'pro' | 'risk' | 'default'."""
    chain = resolve_llm_route_chain(tier=tier, settings=settings, db=db)
    return chain[0]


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
    with _runtime_llm_lock:
        raw_routes = _runtime_llm_cfg.get("tier_routes")
        redacted_routes: dict[str, dict[str, Any]] = {}
        if isinstance(raw_routes, dict):
            for tk, tv in raw_routes.items():
                if tk in VALID_TIER_ROUTE_KEYS and isinstance(tv, dict):
                    redacted_routes[tk] = {
                        "base_url": str(tv.get("base_url") or ""),
                        "model": str(tv.get("model") or ""),
                        "enabled": bool(tv.get("enabled", True)),
                        "has_api_key": bool(tv.get("api_key")),
                    }
    any_key = bool(api_key) or any(
        r.get("has_api_key") and r.get("enabled", True) for r in redacted_routes.values()
    )
    return {
        "llm_configured": any_key,
        "base_url": base_url,
        "model": model,
        "fast_model": fast_model,
        "reasoning_model": reasoning_model,
        "pro_model": pro_model,
        "risk_model": risk_model,
        "tier_routes": redacted_routes,
        "engine_mode": "大模型实时研判" if any_key else "内置量化策略引擎（填密钥可升级大模型）",
    }
