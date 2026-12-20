"""AI Metering Policy, Weighted Credits & CNY Model Pricing Configuration."""

from __future__ import annotations

import copy
import math
import threading
import time
from typing import Any

from app.domains.admin.settings_store import KEY_AI_METERING_POLICY, get_setting, set_setting
from app.storage.duckdb_client import DuckDBClient

DEFAULT_CREDIT_WEIGHTS: dict[str, int] = {
    "analyst": 1,
    "sentinel": 1,
    "reviewer": 1,
    "kol_review": 1,
    "us_options_copilot": 1,
    "us_options_draft": 1,
    "copilot": 1,
    "clip_parser": 2,
    "atlas_factory": 2,
    "trading_advisor": 3,
    "intel_mission": 5,
    "research_quick": 1,
    "research_standard": 3,
    "research_deep": 5,
    "strategy_evolution": 0,
    "auction_dual_scorer": 0,
    "daily_briefing": 0,
}

DEFAULT_MODEL_PRICING_CNY_PER_1M: dict[str, dict[str, float]] = {
    "deepseek-chat": {"input": 2.0, "output": 8.0},
    "deepseek-reasoner": {"input": 4.0, "output": 16.0},
    "qwen": {"input": 2.5, "output": 10.0},
    "gemini": {"input": 2.0, "output": 8.0},
    "gpt-4o-mini": {"input": 1.1, "output": 4.4},
    "gpt-4o": {"input": 18.0, "output": 72.0},
    "claude": {"input": 22.0, "output": 110.0},
    "default": {"input": 2.0, "output": 8.0},
}

DEFAULT_AI_METERING_POLICY: dict[str, Any] = {
    "daily_budget_cny": 50.0,
    "soft_warn_ratio": 0.80,
    "credit_weights": dict(DEFAULT_CREDIT_WEIGHTS),
    "model_pricing_cny_per_1m": copy.deepcopy(DEFAULT_MODEL_PRICING_CNY_PER_1M),
}

_POLICY_CACHE_LOCK = threading.Lock()
_POLICY_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_POLICY_CACHE_TTL = 10.0


def invalidate_ai_metering_policy_cache() -> None:
    with _POLICY_CACHE_LOCK:
        _POLICY_CACHE.clear()


def normalize_ai_metering_policy(raw: Any) -> dict[str, Any]:
    out = copy.deepcopy(DEFAULT_AI_METERING_POLICY)
    if not isinstance(raw, dict):
        return out

    if "daily_budget_cny" in raw:
        try:
            val = float(raw["daily_budget_cny"])
            if math.isfinite(val):
                out["daily_budget_cny"] = round(max(0.0, min(100_000.0, val)), 2)
        except (TypeError, ValueError):
            pass

    if "soft_warn_ratio" in raw:
        try:
            ratio = float(raw["soft_warn_ratio"])
            if math.isfinite(ratio):
                out["soft_warn_ratio"] = round(max(0.1, min(0.99, ratio)), 2)
        except (TypeError, ValueError):
            pass

    raw_weights = raw.get("credit_weights")
    if isinstance(raw_weights, dict):
        for k, v in raw_weights.items():
            clean_k = str(k or "").strip().lower()[:32]
            if not clean_k:
                continue
            try:
                out["credit_weights"][clean_k] = max(0, min(100, int(v)))
            except (TypeError, ValueError):
                continue

    raw_pricing = raw.get("model_pricing_cny_per_1m")
    if isinstance(raw_pricing, dict):
        for k, v in raw_pricing.items():
            clean_k = str(k or "").strip().lower()[:64]
            if not clean_k or not isinstance(v, dict):
                continue
            try:
                in_p = float(v.get("input", 2.0))
                out_p = float(v.get("output", 8.0))
                if math.isfinite(in_p) and math.isfinite(out_p):
                    out["model_pricing_cny_per_1m"][clean_k] = {
                        "input": round(max(0.0, min(10_000.0, in_p)), 4),
                        "output": round(max(0.0, min(10_000.0, out_p)), 4),
                    }
            except (TypeError, ValueError):
                continue

    return out


def get_ai_metering_policy(db: DuckDBClient | None) -> dict[str, Any]:
    if db is None:
        return copy.deepcopy(DEFAULT_AI_METERING_POLICY)
    cache_id = str(id(db))
    now = time.monotonic()
    with _POLICY_CACHE_LOCK:
        hit = _POLICY_CACHE.get(cache_id)
        if hit is not None and (now - hit[0]) < _POLICY_CACHE_TTL:
            return copy.deepcopy(hit[1])
    try:
        raw = get_setting(db, KEY_AI_METERING_POLICY, None)
    except Exception:
        raw = None
    norm = normalize_ai_metering_policy(raw)
    with _POLICY_CACHE_LOCK:
        if len(_POLICY_CACHE) > 32:
            _POLICY_CACHE.clear()
        _POLICY_CACHE[cache_id] = (now, copy.deepcopy(norm))
    return norm


def update_ai_metering_policy(
    db: DuckDBClient,
    patch: dict[str, Any],
    *,
    updated_by: str | None = None,
) -> dict[str, Any]:
    current = get_ai_metering_policy(db)
    merged = copy.deepcopy(current)
    if "daily_budget_cny" in patch and patch["daily_budget_cny"] is not None:
        merged["daily_budget_cny"] = patch["daily_budget_cny"]
    if "soft_warn_ratio" in patch and patch["soft_warn_ratio"] is not None:
        merged["soft_warn_ratio"] = patch["soft_warn_ratio"]
    if isinstance(patch.get("credit_weights"), dict):
        merged["credit_weights"].update(patch["credit_weights"])
    if isinstance(patch.get("model_pricing_cny_per_1m"), dict):
        merged["model_pricing_cny_per_1m"].update(patch["model_pricing_cny_per_1m"])
    validated = normalize_ai_metering_policy(merged)
    set_setting(db, KEY_AI_METERING_POLICY, validated, updated_by=updated_by)
    invalidate_ai_metering_policy_cache()
    return validated


def get_credit_weight(policy: dict[str, Any], agent_role: str) -> int:
    clean = (agent_role or "copilot").strip().lower()
    weights = policy.get("credit_weights") or {}
    if clean in weights:
        return max(0, int(weights[clean]))
    return 1


def extract_usage_from_response(
    data: dict[str, Any] | None,
    *,
    prompt_chars: int = 0,
    completion_chars: int = 0,
) -> tuple[int, int, int]:
    """Extract (prompt_tokens, completion_tokens, total_tokens) from provider usage with char fallback."""
    p_tok = 0
    c_tok = 0
    t_tok = 0
    usage = (data.get("usage") or data.get("usageMetadata")) if isinstance(data, dict) else None
    if isinstance(usage, dict):
        try:
            p_tok = max(0, int(usage.get("prompt_tokens") or usage.get("input_tokens") or usage.get("promptTokenCount") or 0))
            c_tok = max(0, int(usage.get("completion_tokens") or usage.get("output_tokens") or usage.get("candidatesTokenCount") or 0))
            if "thoughtsTokenCount" in usage:
                c_tok += max(0, int(usage.get("thoughtsTokenCount") or 0))
            t_tok = max(0, int(usage.get("total_tokens") or usage.get("totalTokenCount") or 0))
        except (TypeError, ValueError, OverflowError):
            p_tok = c_tok = t_tok = 0

    if p_tok == 0 and prompt_chars > 0:
        p_tok = max(1, int(prompt_chars // 2))
    if c_tok == 0 and completion_chars > 0:
        c_tok = max(1, int(completion_chars // 2))
    if t_tok <= 0:
        t_tok = p_tok + c_tok
    return p_tok, c_tok, t_tok


def aggregate_usage_legs(legs: list[tuple[str, int, int]]) -> dict[str, tuple[int, int]]:
    totals: dict[str, tuple[int, int]] = {}
    for name, prompt, completion in legs:
        p, c = totals.get(name, (0, 0))
        totals[name] = p + max(0, int(prompt)), c + max(0, int(completion))
    return totals


def estimate_cost_cny(
    model_name: str,
    prompt_tokens: int,
    completion_tokens: int,
    policy: dict[str, Any],
) -> float:
    pricing = policy.get("model_pricing_cny_per_1m") or DEFAULT_MODEL_PRICING_CNY_PER_1M
    clean_model = (model_name or "").strip().lower()
    matched_spec = pricing.get("default") or {"input": 2.0, "output": 8.0}
    best_len = -1
    for prefix, spec in pricing.items():
        if prefix == "default":
            continue
        if clean_model and prefix in clean_model and len(prefix) > best_len:
            best_len = len(prefix)
            matched_spec = spec

    in_price = max(0.0, float(matched_spec.get("input", 2.0)))
    out_price = max(0.0, float(matched_spec.get("output", 8.0)))
    cost = (max(0, int(prompt_tokens)) * in_price + max(0, int(completion_tokens)) * out_price) / 1_000_000.0
    if not math.isfinite(cost):
        return 0.0
    return round(cost, 6)
