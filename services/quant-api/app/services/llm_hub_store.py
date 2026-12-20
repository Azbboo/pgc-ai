"""Profile validation, encrypted storage and deterministic scene routing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from fastapi import HTTPException
from pydantic import ValidationError

from app.domains.admin.schemas_llm_hub import AdminLlmHubUpdate
from app.domains.audit.redaction import REDACTED_VALUE, redact_sensitive
from app.infra.secret_crypto import decrypt_secret, encrypt_secret
from app.services.llm_route import LlmRoute, route_identity

SCENES = {"fast": "快速问答", "reasoning": "深度会诊", "brief": "战报复盘"}


@dataclass(frozen=True)
class LlmRoutePlan:
    routes: list[LlmRoute]
    requested_profile_id: str = ""
    requested_label: str = ""
    requested_unavailable_reason: str = ""


def _validated_url(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    try:
        url = urlsplit(value)
        httpx.URL(value)
        if (
            url.scheme in {"http", "https"}
            and url.hostname
            and url.username is None
            and url.port != 0
            and "?" not in value
            and "#" not in value
            and not any(c.isspace() or ord(c) < 32 or c == chr(92) for c in value)
        ):
            return value.rstrip("/")
    except (ValueError, httpx.InvalidURL):
        pass
    raise HTTPException(422, "请填写有效的服务地址，地址中不可包含账号、密码或查询参数")


def validate_fields(fields, secrets):
    for value in fields:
        if value != redact_sensitive(value) or any(s and (s == value or (len(s) >= 8 and s in value)) for s in secrets):
            raise HTTPException(422, "公开字段不可包含访问密钥")


def merge_hub(body: AdminLlmHubUpdate, old: list[dict]) -> dict:
    previous = {p["id"]: p for p in old}
    seen = set()
    rows = []
    for item in body.profiles:
        pid = item.id or f"prof_{uuid4().hex[:8]}"
        if pid in seen or pid == "auto":
            raise HTTPException(422, "模型标识重复或已保留")
        seen.add(pid)
        key = item.api_key
        if key in (None, REDACTED_VALUE):
            key = previous.get(pid, {}).get("api_key", "")
        rows.append(
            {**item.model_dump(), "id": pid, "api_key": key, "base_url": _validated_url(item.base_url)}
        )
    bindings = body.scene_bindings.model_dump()
    if (set(bindings.values()) - {""} | set(body.fallback_order)) - seen:
        raise HTTPException(422, "场景或备援引用了不存在的模型")
    secrets = [r["api_key"] for r in rows + old]
    for row in rows:
        validate_fields([row[k] for k in ("id", "display_name", "model", "base_url", "note")], secrets)
    return dict(
        profiles=sorted(rows, key=lambda p: p["sort_order"]),
        scene_bindings=bindings,
        fallback_order=list(dict.fromkeys(body.fallback_order)),
    )


def load_hub(raw, settings) -> dict:
    if "profiles" not in raw:
        return {}
    try:
        body = AdminLlmHubUpdate.model_validate(
            {k: raw[k] for k in AdminLlmHubUpdate.model_fields if k in raw}
        )
        for p in body.profiles:
            if not p.id:
                return {}
            p.api_key = decrypt_secret(p.api_key, settings=settings)
        return merge_hub(body, [])
    except (HTTPException, ValidationError):
        return {}


def encrypt_config(snapshot: dict, settings) -> dict:
    def encrypted(row):
        data = dict(row)
        if key := data.get("api_key"):
            data["api_key"] = encrypt_secret(key, settings=settings)
        return data

    persisted = encrypted(snapshot)
    if "tier_routes" in snapshot:
        persisted["tier_routes"] = {k: encrypted(v) for k, v in snapshot["tier_routes"].items()}
    if "profiles" in snapshot:
        persisted["profiles"] = [encrypted(p) for p in snapshot["profiles"]]
    return persisted


def redacted_hub(snapshot):
    return dict(
        profiles=[
            {**{k: v for k, v in p.items() if k != "api_key"}, "has_api_key": bool(p["api_key"])}
            for p in snapshot.get("profiles", [])
        ],
        scene_bindings={**dict.fromkeys(SCENES, ""), **snapshot.get("scene_bindings", {})},
        fallback_order=list(snapshot.get("fallback_order", [])),
    )


def available(snapshot) -> dict[str, LlmRoute]:
    return {
        p["id"]: LlmRoute(p["base_url"], p["model"], p["api_key"], p["protocol"], p["id"], p["display_name"])
        for p in sorted(snapshot.get("profiles", []), key=lambda p: p["sort_order"])
        if p["enabled"] and p["api_key"]
    }


def default_profile(snapshot) -> LlmRoute | None:
    active = available(snapshot)
    return active.get(snapshot.get("scene_bindings", {}).get("fast")) or next(iter(active.values()), None)


def plan(snapshot: dict[str, Any], cfg, tier: str, requested: str | None) -> LlmRoutePlan:
    tier = (tier or "default").strip().lower()
    active = available(snapshot)
    bindings = snapshot.get("scene_bindings", {})
    order = snapshot.get("fallback_order", [])
    candidates = []
    seen = set()

    def push(route):
        if route and route[0] and route[1] and (identity := route_identity(route)) not in seen:
            candidates.append(route)
            seen.add(identity)

    def push_backups():
        for item in order:
            push(active.get(item))

    pid = (requested or "").strip()
    if pid == "auto":
        pid = ""
    label = reason = ""
    chosen = active.get(pid)
    if chosen:
        label = chosen.display_name
        push(chosen)
        push_backups()
    elif pid:
        row = next((p for p in snapshot.get("profiles", []) if p["id"] == pid), None)
        if not row:
            reason = "原选模型已移除"
        else:
            label = row["display_name"]
            reason = "原选模型已停用" if not row["enabled"] else "原选模型未配置密钥"

    fast = active.get(bindings.get("fast"))
    reasoning = active.get(bindings.get("reasoning"))
    if tier in ("brief", "pro"):
        scene = active.get(bindings.get("brief")) or reasoning or fast
    elif tier in ("reasoning", "risk"):
        scene = reasoning
    elif tier in ("fast", "default"):
        scene = fast
    else:
        scene = None
    push(scene)
    if tier == "default" and not scene and (not candidates or not order):
        push(default_profile(snapshot))

    base = _validated_url(str(snapshot.get("base_url") or cfg.llm_base_url))
    model = snapshot.get("model") or cfg.llm_model
    key = snapshot.get("api_key") or cfg.resolve_llm_api_key()
    legacy = {
        t: snapshot.get(t + "_model") or getattr(cfg, "llm_" + t + "_model", None)
        for t in ("fast", "reasoning", "risk", "pro")
    }
    legacy["risk"] = legacy["risk"] or legacy["reasoning"]
    legacy["pro"] = legacy["pro"] or legacy["fast"]
    legacy["brief"] = legacy["reasoning"]
    target = legacy.get(tier) or model

    def override(name, default_model):
        spec = snapshot.get("tier_routes", {}).get(name)
        if spec and spec.get("enabled", True):
            push(
                LlmRoute(
                    spec.get("base_url") or base,
                    spec.get("model") or default_model,
                    spec.get("api_key") or key,
                )
            )

    override("reasoning" if tier == "brief" else tier, target)
    push(LlmRoute(base, target, key))
    if not chosen:
        push_backups()
    override("fallback", model)
    push(fast)
    push(LlmRoute(base, model, key))
    keyed = [r for r in candidates if r[2]]
    if not keyed and active and not order:
        keyed = [next(iter(active.values()))]
    return LlmRoutePlan(keyed or candidates[:1] or [LlmRoute(base, model, None)], pid, label, reason)
