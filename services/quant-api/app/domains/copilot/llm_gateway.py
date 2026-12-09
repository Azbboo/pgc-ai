"""Shared OpenAI-compatible Chat & Streaming Gateway with Token Usage Extraction & Budget Guard."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextvars import ContextVar
from typing import Any

import certifi
import httpx

from app.domains.copilot.metering import (
    extract_usage_from_response,
    is_current_request_llm_allowed,
)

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


async def call_openai_chat_metered(
    *,
    base_url: str,
    model: str,
    api_key: str | None,
    messages: list[dict[str, Any]],
    temperature: float = 0.4,
    timeout: float = 28.0,
    bypass_request_guard: bool = False,
) -> tuple[str | None, int, int]:
    """Call OpenAI-compatible Chat Completions. Returns `(reply_text, prompt_tokens, completion_tokens)`."""
    if not api_key:
        return None, 0, 0
    if not bypass_request_guard and not is_current_request_llm_allowed():
        return None, 0, 0

    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "temperature": temperature,
        "messages": messages,
    }
    prompt_chars = _estimate_messages_chars(messages)
    _LAST_LLM_USAGE.set(None)
    try:
        async with httpx.AsyncClient(timeout=timeout, verify=certifi.where()) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                return None, 0, 0
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                return None, 0, 0
            text = str(choices[0].get("message", {}).get("content") or "").strip() or None
            if not text:
                return None, 0, 0
            p_tok, c_tok, _ = extract_usage_from_response(
                data, prompt_chars=prompt_chars, completion_chars=len(text)
            )
            _LAST_LLM_USAGE.set((p_tok, c_tok))
            return text, p_tok, c_tok
    except Exception:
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
) -> AsyncIterator[str]:
    """Stream deltas from OpenAI-compatible Chat Completions, requesting `stream_options.include_usage`."""
    if usage_out is not None:
        usage_out.setdefault("prompt_tokens", 0)
        usage_out.setdefault("completion_tokens", 0)
        usage_out.setdefault("used_llm", False)
    if not api_key or not is_current_request_llm_allowed():
        return

    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    prompt_chars = _estimate_messages_chars(messages)

    for include_usage in (True, False):
        payload: dict[str, Any] = {
            "model": model,
            "stream": True,
            "temperature": temperature,
            "messages": messages,
        }
        if include_usage:
            payload["stream_options"] = {"include_usage": True}

        yielded = False
        completion_chars = 0
        raw_usage: dict[str, Any] | None = None
        retry_without_stream_opts = False

        try:
            async with httpx.AsyncClient(timeout=timeout, verify=certifi.where()) as client:
                async with client.stream("POST", url, headers=headers, json=payload) as resp:
                    if resp.status_code == 400 and include_usage:
                        retry_without_stream_opts = True
                    elif resp.status_code == 200:
                        async for line in resp.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            chunk = line[5:].strip()
                            if chunk == "[DONE]":
                                break
                            try:
                                obj = json.loads(chunk)
                                if isinstance(obj.get("usage"), dict):
                                    raw_usage = obj["usage"]
                                delta = (obj.get("choices") or [{}])[0].get("delta", {}).get("content")
                                if delta:
                                    s_delta = str(delta)
                                    yielded = True
                                    completion_chars += len(s_delta)
                                    yield s_delta
                            except Exception:
                                continue
        except Exception:
            return

        if retry_without_stream_opts:
            continue

        if yielded:
            p_tok, c_tok, _ = extract_usage_from_response(
                {"usage": raw_usage} if raw_usage else None,
                prompt_chars=prompt_chars,
                completion_chars=completion_chars,
            )
            if usage_out is not None:
                usage_out["prompt_tokens"] = p_tok
                usage_out["completion_tokens"] = c_tok
                usage_out["used_llm"] = True
        return
