"""Shared OpenAI-compatible Chat & Streaming Gateway with Token Usage Extraction & Budget Guard."""

from __future__ import annotations

import json
import logging
import ssl
from collections.abc import AsyncIterator
from contextvars import ContextVar
from typing import Any

import certifi
import httpx

from app.domains.copilot.metering import (
    extract_usage_from_response,
    is_current_request_llm_allowed,
)

logger = logging.getLogger("pgc_ai.llm_gateway")

_LAST_LLM_USAGE: ContextVar[tuple[int, int] | None] = ContextVar(
    "pgc_last_llm_usage", default=None
)


def reset_last_llm_usage() -> None:
    _LAST_LLM_USAGE.set(None)


def pop_last_llm_usage(*, prompt_chars: int = 0, completion_chars: int = 0) -> tuple[int, int]:
    """Return `(prompt_tokens, completion_tokens)` from the last metered call, or char fallback."""
    val = _LAST_LLM_USAGE.get()
    _LAST_LLM_USAGE.set(None)
    if val is not None:
        return val
    p_tok = max(1, int(prompt_chars // 2)) if prompt_chars > 0 else 0
    c_tok = max(1, int(completion_chars // 2)) if completion_chars > 0 else 0
    return p_tok, c_tok


def _estimate_messages_chars(messages: list[dict[str, Any]]) -> int:
    total = 0
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            total += len(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    total += len(str(part.get("text") or ""))
    return total


def _build_route_attempts(
    base_url: str,
    model: str,
    api_key: str | None,
    fallback_routes: list[tuple[str, str, str | None]] | None = None,
) -> list[tuple[str, str, str]]:
    attempts: list[tuple[str, str, str]] = []
    for bu, mdl, key in [(base_url, model, api_key), *(fallback_routes or [])]:
        clean_bu = str(bu or "").strip().rstrip("/")
        clean_mdl = str(mdl or "").strip()
        if clean_bu and clean_mdl and key:
            item = (clean_bu, clean_mdl, key)
            if item not in attempts:
                attempts.append(item)
    return attempts


async def call_openai_chat_metered(
    *,
    base_url: str,
    model: str,
    api_key: str | None,
    messages: list[dict[str, Any]],
    temperature: float = 0.4,
    timeout: float = 28.0,
    bypass_request_guard: bool = False,
    fallback_routes: list[tuple[str, str, str | None]] | None = None,
) -> tuple[str | None, int, int]:
    """Call OpenAI-compatible Chat Completions with optional automatic multi-provider failover."""
    attempts = _build_route_attempts(base_url, model, api_key, fallback_routes)
    if not attempts:
        return None, 0, 0
    if not bypass_request_guard and not is_current_request_llm_allowed():
        return None, 0, 0

    prompt_chars = _estimate_messages_chars(messages)
    _LAST_LLM_USAGE.set(None)

    for idx, (cur_url, cur_model, cur_key) in enumerate(attempts):
        url = f"{cur_url}/chat/completions"
        headers = {"Authorization": f"Bearer {cur_key}", "Content-Type": "application/json"}
        payload = {
            "model": cur_model,
            "temperature": temperature,
            "messages": messages,
        }
        try:
            async with httpx.AsyncClient(timeout=timeout, verify=ssl.create_default_context(cafile=certifi.where())) as client:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code != 200:
                    if idx + 1 < len(attempts):
                        logger.warning(
                            "Model route %d unavailable (status %d), retrying.", idx + 1, resp.status_code,
                        )
                    continue
                data = resp.json()
                choices = data.get("choices") or []
                if not choices:
                    continue
                if choices[0].get("finish_reason") not in (None, "stop"):
                    continue
                text = choices[0].get("message", {}).get("content")
                if not isinstance(text, str) or not (text := text.strip()):
                    continue
                p_tok, c_tok, _ = extract_usage_from_response(
                    data, prompt_chars=prompt_chars, completion_chars=len(text)
                )
                _LAST_LLM_USAGE.set((p_tok, c_tok))
                return text, p_tok, c_tok
        except Exception:
            if idx + 1 < len(attempts):
                logger.warning(
                    "Model route %d failed, retrying.", idx + 1,
                )
            continue
    return None, 0, 0


async def stream_openai_chat_metered(
    *,
    base_url: str,
    model: str,
    api_key: str | None,
    messages: list[dict[str, Any]],
    temperature: float = 0.4,
    timeout: float = 35.0,
    usage_out: dict[str, Any] | None = None,
    fallback_routes: list[tuple[str, str, str | None]] | None = None,
) -> AsyncIterator[str]:
    """Stream deltas from OpenAI-compatible Chat Completions with pre-first-token multi-provider failover."""
    if usage_out is not None:
        usage_out.setdefault("prompt_tokens", 0)
        usage_out.setdefault("completion_tokens", 0)
        usage_out.update(used_llm=False, incomplete=False)
    attempts = _build_route_attempts(base_url, model, api_key, fallback_routes)
    if not attempts or not is_current_request_llm_allowed():
        return

    prompt_chars = _estimate_messages_chars(messages)

    for idx, (cur_url, cur_model, cur_key) in enumerate(attempts):
        url = f"{cur_url}/chat/completions"
        headers = {"Authorization": f"Bearer {cur_key}", "Content-Type": "application/json"}
        for include_usage in (True, False):
            payload: dict[str, Any] = {
                "model": cur_model,
                "stream": True,
                "temperature": temperature,
                "messages": messages,
            }
            if include_usage:
                payload["stream_options"] = {"include_usage": True}

            yielded = complete = meaningful = False
            completion_chars = 0
            raw_usage: dict[str, Any] | None = None
            retry_without_stream_opts = False

            try:
                async with httpx.AsyncClient(timeout=timeout, verify=ssl.create_default_context(cafile=certifi.where())) as client:
                    async with client.stream("POST", url, headers=headers, json=payload) as resp:
                        if resp.status_code == 400 and include_usage:
                            retry_without_stream_opts = True
                        elif resp.status_code == 200:
                            async for line in resp.aiter_lines():
                                if not line.startswith("data:"):
                                    continue
                                chunk = line[5:].strip()
                                if not chunk:
                                    continue
                                if chunk == "[DONE]":
                                    complete = True
                                    break
                                obj = json.loads(chunk)
                                if obj.get("error"):
                                    raise ValueError("Stream error")
                                if isinstance(obj.get("usage"), dict):
                                    raw_usage = obj["usage"]
                                choice = (obj.get("choices") or [{}])[0]
                                if choice.get("finish_reason") not in (None, "stop"):
                                    raise ValueError("Truncated reply")
                                if choice.get("finish_reason") == "stop":
                                    complete = True
                                delta = (choice.get("delta") or {}).get("content")
                                if delta is not None and not isinstance(delta, str):
                                    raise ValueError("Malformed reply")
                                if delta:
                                    yielded = True
                                    meaningful = meaningful or bool(delta.strip())
                                    completion_chars += len(delta)
                                    yield delta
            except Exception:
                complete = False

            if retry_without_stream_opts:
                continue

            if yielded:
                # A partial answer must never be joined to a retry or counted as a delivery.
                if not complete or not meaningful:
                    if usage_out is not None:
                        usage_out["incomplete"] = True
                    return
                p_tok, c_tok, _ = extract_usage_from_response(
                    {"usage": raw_usage} if raw_usage else None,
                    prompt_chars=prompt_chars,
                    completion_chars=completion_chars,
                )
                if usage_out is not None:
                    usage_out["prompt_tokens"] = p_tok
                    usage_out["completion_tokens"] = c_tok
                    usage_out["used_llm"] = True
                    usage_out["model"] = cur_model
                return
            break
        if idx + 1 < len(attempts):
            logger.warning(
                "Streaming model route %d returned no reply, retrying.", idx + 1,
            )
