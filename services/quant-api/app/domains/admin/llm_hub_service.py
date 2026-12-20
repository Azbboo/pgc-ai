"""Admin-only profile maintenance. Probe a single endpoint without any failover."""

from __future__ import annotations

import time

from fastapi import HTTPException

from app.domains.admin.schemas_llm_hub import AdminLlmTestRequest
from app.domains.audit.logger import write_audit_log
from app.domains.audit.redaction import REDACTED_VALUE, redact_sensitive
from app.domains.copilot.llm_gateway import LENGTH_NOTE, call_openai_chat_metered
from app.services.llm_config_service import (
    read_llm_hub,
    read_persisted_llm_snapshot,
    save_llm_hub,
)
from app.services.llm_hub_store import _validated_url, validate_fields

PRESETS = [
    dict(label=label, protocol=protocol, base_url=url, model=model)
    for label, protocol, url, model in (
        ("DeepSeek", "openai", "https://api.deepseek.com/v1", "deepseek-chat"),
        ("通义千问", "openai", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
        ("智谱", "openai", "https://open.bigmodel.cn/api/paas/v4", "glm-4-plus"),
        ("Kimi", "openai", "https://api.moonshot.cn/v1", "moonshot-v1-8k"),
        ("Anthropic 官方", "anthropic", "https://api.anthropic.com/v1", ""),
        ("Google Gemini", "gemini", "https://generativelanguage.googleapis.com/v1beta", ""),
        ("本地服务", "openai", "http://localhost:11434/v1", ""),
        ("自定义", "openai", "", ""),
    )
]


def read_hub(db, settings):
    return _hub_view(read_llm_hub(db, settings))


def _hub_view(status):
    return {
        k: status[k]
        for k in ("version", "llm_configured", "engine_mode", "profiles", "scene_bindings", "fallback_order")
    } | {"presets": PRESETS}


def _audit_view(snapshot):
    return {k: snapshot[k] for k in ("profiles", "scene_bindings", "fallback_order")}


def update_hub(db, settings, admin, body, ip):
    before, status = save_llm_hub(body, db=db, settings=settings, updated_by=admin.user_id)
    after = _hub_view(status)
    write_audit_log(
        db,
        category="admin_action",
        action="llm_config_update",
        actor_user_id=admin.user_id,
        actor_username=admin.username,
        resource_type="llm_config",
        resource_id="global",
        ip_address=ip,
        before=_audit_view(before),
        after=_audit_view(after),
    )
    return after


async def probe(db, settings, body: AdminLlmTestRequest):
    row = {}
    version = 0
    if body.profile_id:
        snapshot = read_persisted_llm_snapshot(db, settings)
        version = snapshot.get("hub_version", 0)
        if body.expected_version is not None and version != body.expected_version:
            raise HTTPException(409, "配置版本已更新，请先加载最新配置后再测通")
        profiles = snapshot.get("profiles", [])
        row = next((r for r in profiles if r["id"] == body.profile_id), {})
        if not row:
            raise HTTPException(404, "原选模型已移除")
    protocol = body.protocol or row.get("protocol")
    model = body.model or row.get("model")
    url = _validated_url(body.base_url or row.get("base_url", ""))
    key = body.api_key.strip() if body.api_key is not None else None
    if key in (None, REDACTED_VALUE):
        key = row.get("api_key")
    if not (protocol and model and url and key):
        raise HTTPException(422, "请补全协议、服务地址、模型名称和访问密钥")
    validate_fields([model, url], [key])
    start = time.perf_counter()
    usage = {}
    text, _, _ = await call_openai_chat_metered(
        protocol=protocol,
        base_url=url,
        model=model,
        api_key=key,
        temperature=0,
        messages=[{"role": "user", "content": "只回复OK"}],
        max_tokens=128,
        min_truncated_chars=1,
        timeout=15.0,
        usage_out=usage,
        bypass_request_guard=True,
    )
    if text and usage.get("truncated"):
        text = text.removesuffix(LENGTH_NOTE)
    preview = redact_sensitive((text or "").replace(key, REDACTED_VALUE))[:64]
    return dict(
        version=version,
        ok=bool(text),
        latency_ms=int((time.perf_counter() - start) * 1000),
        protocol=protocol,
        model=model,
        status_code=usage.get("status_code"),
        error_code="" if text else usage.get("error_code", "empty_reply"),
        message_cn="连通正常" if text else usage.get("message_cn", "未收到有效回复"),
        reply_preview=preview,
    )
