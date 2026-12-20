"""Encrypted platform configuration and tuple-compatible multi-provider route resolution."""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager, nullcontext
from typing import Any

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.domains.admin.settings_store import KEY_LLM_CONFIG, get_setting, set_setting
from app.domains.audit.redaction import REDACTED_VALUE
from app.infra.oltp_store import PostgresOLTPStore
from app.infra.secret_crypto import decrypt_secret
from app.services import llm_hub_store as hub
from app.services.llm_hub_store import LlmRoutePlan, _validated_url
from app.services.llm_route import LlmRoute
from app.storage.duckdb_client import DuckDBClient

VALID_TIER_ROUTE_KEYS = ("fast", "reasoning", "pro", "risk", "fallback")
_RUNTIME_REFRESH_INTERVAL = 30.0

_runtime_llm_lock = threading.Lock()
_runtime_llm_cfg: dict[str, Any] = {}
_runtime_llm_loaded_at: float = 0.0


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


def _decode_config(raw: Any, *, settings: Settings | None = None, tolerant: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    decoded = hub.load_hub(raw, settings)
    version = raw.get("hub_version")
    if type(version) is int and version >= 0:
        decoded["hub_version"] = version
    for field in ("model", "fast_model", "reasoning_model", "pro_model", "risk_model"):
        if name := str(raw.get(field) or "").strip():
            decoded[field] = name
    try:
        if url := _validated_url(str(raw.get("base_url") or "")):
            decoded["base_url"] = url
    except HTTPException:
        if not tolerant:
            raise
    if secret := decrypt_secret(raw.get("api_key"), settings=settings):
        decoded["api_key"] = secret
    routes = {}
    if isinstance(raw.get("tier_routes"), dict):
        for tier, spec in raw["tier_routes"].items():
            try:
                routes.update(_sanitize_tier_routes_in({tier: spec}, decrypt_keys=True, settings=settings))
            except HTTPException:
                if not tolerant:
                    raise
    if routes:
        decoded["tier_routes"] = routes
    return decoded


def _publish(decoded):
    global _runtime_llm_loaded_at
    _runtime_llm_cfg.clear()
    _runtime_llm_cfg.update(decoded)
    _runtime_llm_loaded_at = time.monotonic()
    return dict(decoded)


def _apply_dict_to_runtime(raw: Any, *, settings: Settings | None = None) -> dict[str, Any]:
    return _publish(_decode_config(raw, settings=settings))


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


@contextmanager
def _edit_config(db, settings, updated_by):
    """Both legacy and profile writers lock the same row, then publish only after commit."""
    with _runtime_llm_lock:
        transaction = getattr(db, "oltp_transaction", None)
        with transaction() if transaction else nullcontext(db) as tx:
            if tx is None:
                snapshot = dict(_runtime_llm_cfg)
            else:
                store = getattr(tx, "oltp", tx)
                if isinstance(store, PostgresOLTPStore):
                    store.execute(
                        "INSERT INTO platform_settings(setting_key,value_json) VALUES(?,?) "
                        "ON CONFLICT(setting_key) DO NOTHING", [KEY_LLM_CONFIG, "{}"],
                    )
                    store.fetch_scalar(
                        "SELECT setting_key FROM platform_settings WHERE setting_key=? FOR UPDATE",
                        [KEY_LLM_CONFIG],
                    )
                raw = get_setting(tx, KEY_LLM_CONFIG, {})
                snapshot = _decode_config(raw, settings=settings, tolerant=True)
            version = snapshot.get("hub_version", 0)
            yield snapshot
            if tx is not None:
                snapshot["hub_version"] = version + 1
                set_setting(tx, KEY_LLM_CONFIG, hub.encrypt_config(snapshot, settings), updated_by=updated_by)
        _publish(snapshot)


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
    cfg = settings or get_settings()
    with _edit_config(db, cfg, updated_by) as snapshot:
        if tier_routes is not None:
            merged_routes = _sanitize_tier_routes_in(
                tier_routes,
                existing=snapshot.get("tier_routes")
                if isinstance(snapshot.get("tier_routes"), dict)
                else None,
                decrypt_keys=False,
                settings=settings,
            )
        if base_url is not None:
            clean_url = _validated_url(base_url)
            if clean_url:
                snapshot["base_url"] = clean_url
            else:
                snapshot.pop("base_url", None)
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
                    snapshot[field_name] = clean_val
                else:
                    snapshot.pop(field_name, None)
        if tier_routes is not None:
            if merged_routes:
                snapshot["tier_routes"] = merged_routes
            else:
                snapshot.pop("tier_routes", None)
    return _redacted_status(snapshot, cfg)


def _ensure_runtime_fresh(db: DuckDBClient | None, cfg: Settings) -> None:
    """Reload runtime LLM config from DB if empty or past 30s multi-replica refresh interval."""
    if db is None:
        return
    now = time.monotonic()
    if not _runtime_llm_cfg or (now - _runtime_llm_loaded_at) >= _RUNTIME_REFRESH_INTERVAL:
        try:
            raw = get_setting(db, KEY_LLM_CONFIG, None)
        except Exception:
            return
        try:
            _apply_dict_to_runtime(raw if isinstance(raw, dict) else None, settings=cfg)
        except HTTPException:
            _apply_dict_to_runtime(None, settings=cfg)


def runtime_snapshot(settings=None, *, db=None):
    with _runtime_llm_lock:
        _ensure_runtime_fresh(db, settings or get_settings())
        return dict(_runtime_llm_cfg)


def read_persisted_llm_snapshot(db, settings):
    """Read admin settings and probe credentials at one revision, bypassing the runtime cache."""
    raw = get_setting(db, KEY_LLM_CONFIG, {})
    return _decode_config(raw, settings=settings, tolerant=True)


def read_llm_hub(db, settings):
    return _redacted_status(read_persisted_llm_snapshot(db, settings), settings)


def save_llm_hub(body, *, db, settings, updated_by):
    with _edit_config(db, settings, updated_by) as snapshot:
        if snapshot.get("hub_version", 0) != body.expected_version:
            raise HTTPException(409, "配置已被其他窗口更新，请先加载最新配置后重新核对保存")
        before = hub.redacted_hub(snapshot)
        snapshot.update(hub.merge_hub(body, snapshot.get("profiles", [])))
    return before, _redacted_status(snapshot, settings)


def _resolve_llm_effective(settings: Settings | None = None, db: DuckDBClient | None = None) -> LlmRoute:
    cfg = settings or get_settings()
    snapshot = runtime_snapshot(cfg, db=db)
    return hub.default_profile(snapshot) or LlmRoute(
        _validated_url(snapshot.get("base_url") or cfg.llm_base_url),
        snapshot.get("model") or cfg.llm_model,
        snapshot.get("api_key") or cfg.resolve_llm_api_key(),
    )


def is_llm_configured(settings=None, *, db=None) -> bool:
    cfg = settings or get_settings()
    return _configured(runtime_snapshot(cfg, db=db), cfg)


def _configured(snapshot, cfg):
    return bool(
        hub.available(snapshot)
        or snapshot.get("api_key")
        or cfg.resolve_llm_api_key()
        or any(r.get("enabled", True) and r.get("api_key") for r in snapshot.get("tier_routes", {}).values())
    )


def resolve_llm_route_plan(
    tier: str = "default",
    settings: Settings | None = None,
    db: DuckDBClient | None = None,
    *,
    model_profile_id: str | None = None,
) -> LlmRoutePlan:
    cfg = settings or get_settings()
    return hub.plan(runtime_snapshot(cfg, db=db), cfg, tier, model_profile_id)


def resolve_llm_route_chain(
    tier: str = "default",
    settings: Settings | None = None,
    db: DuckDBClient | None = None,
    *,
    model_profile_id: str | None = None,
) -> list[LlmRoute]:
    return resolve_llm_route_plan(tier, settings, db, model_profile_id=model_profile_id).routes


def list_public_chat_models(settings=None, *, db=None) -> dict:
    snapshot = runtime_snapshot(settings, db=db)
    active = hub.available(snapshot)
    bindings = snapshot.get("scene_bindings", {})
    default = hub.default_profile(snapshot)
    return dict(
        default_mode="auto",
        llm_configured=_configured(snapshot, settings or get_settings()),
        models=[
            dict(
                id=pid,
                label=r.display_name,
                is_default=pid == default.profile_id,
                scenes=[name for scene, name in hub.SCENES.items() if bindings.get(scene) == pid],
            )
            for pid, r in active.items()
        ],
    )


def resolve_llm_for_tier(
    tier: str = "default",
    settings: Settings | None = None,
    db: DuckDBClient | None = None,
) -> LlmRoute:
    """Resolve primary `(base_url, model, api_key)` for 'fast' | 'reasoning' | 'pro' | 'risk' | 'default'."""
    chain = resolve_llm_route_chain(tier=tier, settings=settings, db=db)
    return chain[0]


def get_redacted_llm_status(
    settings: Settings | None = None,
    *,
    db: DuckDBClient | None = None,
) -> dict[str, Any]:
    cfg = settings or get_settings()
    return _redacted_status(runtime_snapshot(cfg, db=db), cfg)


def _redacted_status(snapshot, cfg):
    default = hub.default_profile(snapshot)
    tiers = {
        f"{tier}_model": hub.plan(snapshot, cfg, tier, None).routes[0][1]
        for tier in ("fast", "reasoning", "pro", "risk")
    }
    redacted_routes = {
        tier: {
            "base_url": spec.get("base_url", ""),
            "model": spec.get("model", ""),
            "enabled": spec.get("enabled", True),
            "has_api_key": bool(spec.get("api_key")),
        }
        for tier, spec in snapshot.get("tier_routes", {}).items()
    }
    any_key = _configured(snapshot, cfg)
    return {
        "version": snapshot.get("hub_version", 0),
        "llm_configured": any_key,
        "base_url": default[0] if default else _validated_url(snapshot.get("base_url") or cfg.llm_base_url),
        "model": default[1] if default else snapshot.get("model") or cfg.llm_model,
        **tiers,
        "tier_routes": redacted_routes,
        **hub.redacted_hub(snapshot),
        "engine_mode": "大模型实时研判" if any_key else "内置量化策略引擎（填密钥可升级大模型）",
    }
