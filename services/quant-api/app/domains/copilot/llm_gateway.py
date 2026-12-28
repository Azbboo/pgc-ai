"""Shared OpenAI-compatible Chat & Streaming Gateway with Token Usage Extraction & Budget Guard."""

from __future__ import annotations

import inspect
import ssl
import time
from collections.abc import AsyncIterator, Callable
from contextvars import ContextVar
from typing import Any

import certifi
import httpx

from app.domains.audit.redaction import REDACTED_VALUE
from app.domains.copilot.llm_protocol_stream import safe_step_events, stream_native_step
from app.domains.copilot.llm_protocols import build_request, classify_provider_failure, parse_reply
from app.domains.copilot.metering import (
    extract_usage_from_response,
    is_current_request_llm_allowed,
)
from app.services.llm_route import LlmRoute, as_llm_route, delivery_info, route_identity

LLM_CONNECT_TIMEOUT = 10.0
LLM_READ_TIMEOUT = 60.0
LLM_WRITE_TIMEOUT = 15.0
LLM_POOL_TIMEOUT = 10.0
ADVISOR_TOTAL_BUDGET_S = 120.0
LENGTH_NOTE = "\n\n> 注：单次输出已达长度上限，可发送「继续」展开剩余分析。"


def llm_timeout(timeout: float | httpx.Timeout = LLM_READ_TIMEOUT) -> httpx.Timeout:
    if isinstance(timeout, httpx.Timeout):
        return timeout
    return httpx.Timeout(
        connect=min(LLM_CONNECT_TIMEOUT, float(timeout)),
        read=float(timeout),
        write=LLM_WRITE_TIMEOUT,
        pool=LLM_POOL_TIMEOUT,
    )


def failure(out: dict | None, code: str = "provider_error") -> None:
    if out is not None:
        out.update(degraded=True, reason_code=code, used_llm=False)


_LAST_LLM_USAGE: ContextVar[tuple[int, int] | None] = ContextVar("pgc_last_llm_usage", default=None)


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
    base_url, model, api_key, fallback_routes=None, protocol="openai", profile_id="", display_name=""
) -> list[LlmRoute]:
    attempts = {}
    first = LlmRoute(base_url or "", model or "", api_key, protocol, profile_id, display_name)
    for route in [first, *(fallback_routes or [])]:
        if all(route):
            attempts.setdefault(route_identity(route), as_llm_route(route))
    return list(attempts.values())


def _failure_info(out, status=None, exc=None):
    code, message = classify_provider_failure(status, exc)
    failure(out, "timeout" if code == "timeout" else "provider_error")
    out.update(error_code=code, message_cn=message, status_code=status)
    return message


async def call_openai_chat_metered(
    *,
    base_url: str,
    model: str,
    api_key: str | None,
    messages: list[dict[str, Any]],
    temperature: float = 0.4,
    timeout: float | httpx.Timeout = LLM_READ_TIMEOUT,
    usage_out: dict[str, Any] | None = None,
    bypass_request_guard: bool = False,
    fallback_routes: list[tuple[str, str, str | None]] | None = None,
    protocol: str = "openai",
    profile_id: str = "",
    display_name: str = "",
    requested_label: str = "",
    requested_unavailable_reason: str = "",
    max_tokens: int | None = None,
    min_truncated_chars: int = 40,
) -> tuple[str | None, int, int]:
    """Call OpenAI-compatible Chat Completions with optional automatic multi-provider failover."""
    attempts = _build_route_attempts(
        base_url, model, api_key, fallback_routes, protocol, profile_id, display_name
    )
    reset_last_llm_usage()
    if not attempts:
        failure(usage_out, "no_api_key")
        return None, 0, 0
    if not bypass_request_guard and not is_current_request_llm_allowed():
        failure(usage_out, "quota_budget")
        return None, 0, 0

    prompt_chars = _estimate_messages_chars(messages)
    out = usage_out if usage_out is not None else {}
    attempts_log: list[dict[str, Any]] = []
    out["attempts"] = attempts_log
    reason = requested_unavailable_reason
    for route in attempts:
        status = None
        t_route = time.perf_counter()
        try:
            url, headers, payload = build_request(
                route, messages, temperature=temperature, max_tokens=max_tokens
            )
            async with httpx.AsyncClient(
                timeout=llm_timeout(timeout), verify=ssl.create_default_context(cafile=certifi.where())
            ) as client:
                resp = await client.post(url, headers=headers, json=payload)
            status = resp.status_code
            route_ms = max(0, int(round((time.perf_counter() - t_route) * 1000)))
            if status != 200:
                reason = _failure_info(out, status)
                out["model"] = route[1]
                attempts_log.append(
                    {
                        "model": route[1],
                        "status_code": status,
                        "error_code": out.get("error_code", ""),
                        "latency_ms": route_ms,
                        "used_llm": False,
                    }
                )
                continue
            data = resp.json()
            real_p, real_c, _ = extract_usage_from_response(data, prompt_chars=0, completion_chars=0)
            has_provider_usage = (real_p + real_c) > 0
            reply = parse_reply(route.protocol, data)
            text = reply.content.replace(route[2], REDACTED_VALUE).strip()
            if not text or reply.tool_calls or (reply.truncated and len(text) < min_truncated_chars):
                reason = _failure_info(out, status)
                if reply.truncated:
                    failure(out, "truncated_empty")
                out.update(
                    model=route[1],
                    provider_usage=has_provider_usage,
                    provider_prompt_tokens=real_p,
                    provider_completion_tokens=real_c,
                )
                attempts_log.append(
                    {
                        "model": route[1],
                        "status_code": status,
                        "error_code": "truncated_empty" if reply.truncated else "empty_reply",
                        "latency_ms": route_ms,
                        "used_llm": False,
                        "provider_usage": has_provider_usage,
                        "prompt_tokens": real_p,
                        "completion_tokens": real_c,
                    }
                )
                continue
            p_tok, c_tok, _ = extract_usage_from_response(
                data, prompt_chars=prompt_chars, completion_chars=len(text)
            )
            _LAST_LLM_USAGE.set((p_tok, c_tok))
            attempts_log.append(
                {
                    "model": route[1],
                    "status_code": 200,
                    "error_code": "",
                    "latency_ms": route_ms,
                    "used_llm": True,
                    "provider_usage": has_provider_usage,
                    "prompt_tokens": p_tok,
                    "completion_tokens": c_tok,
                }
            )
            out.update(
                truncated=reply.truncated,
                used_llm=True,
                degraded=False,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                provider_usage=has_provider_usage,
                provider_prompt_tokens=real_p,
                provider_completion_tokens=real_c,
                reason_code="",
                error_code="",
                message_cn="",
                status_code=200,
                **delivery_info(route, attempts[0], requested_label, reason),
            )
            return text + (LENGTH_NOTE if reply.truncated else ""), p_tok, c_tok
        except Exception as exc:
            route_ms = max(0, int(round((time.perf_counter() - t_route) * 1000)))
            reason = _failure_info(out, status, exc)
            out["model"] = route[1]
            attempts_log.append(
                {
                    "model": route[1],
                    "status_code": status,
                    "error_code": out.get("error_code", ""),
                    "latency_ms": route_ms,
                    "used_llm": False,
                }
            )
    return None, 0, 0


async def stream_openai_chat_metered(
    *,
    base_url: str,
    model: str,
    api_key: str | None,
    messages: list[dict[str, Any]],
    temperature: float = 0.4,
    timeout: float | httpx.Timeout = LLM_READ_TIMEOUT,
    usage_out: dict[str, Any] | None = None,
    fallback_routes: list[tuple[str, str, str | None]] | None = None,
    on_reasoning: Callable[[str], Any] | None = None,
    protocol: str = "openai",
    profile_id: str = "",
    display_name: str = "",
    requested_label: str = "",
    requested_unavailable_reason: str = "",
    max_tokens: int | None = None,
) -> AsyncIterator[str]:
    """Only fail over before accepting an upstream stream."""
    from app.domains.trading_agent.advisor_stream import _stream_llm_step

    out = usage_out if usage_out is not None else {}
    out.update(prompt_tokens=0, completion_tokens=0, used_llm=False, incomplete=False, truncated=False)
    attempts = _build_route_attempts(
        base_url, model, api_key, fallback_routes, protocol, profile_id, display_name
    )
    if not attempts or not is_current_request_llm_allowed():
        failure(out, "no_api_key" if not attempts else "quota_budget")
        return
    reason = requested_unavailable_reason
    for route in attempts:
        accepted = False
        failure(out)
        try:
            async with httpx.AsyncClient(
                timeout=llm_timeout(timeout), verify=ssl.create_default_context(cafile=certifi.where())
            ) as client:
                url, headers, payload = build_request(
                    route, messages, temperature=temperature, stream=True, max_tokens=max_tokens
                )
                args = dict(url=url, headers=headers, payload=payload)
                events = (
                    _stream_llm_step(client, **args)
                    if route.protocol == "openai"
                    else stream_native_step(client, protocol=route.protocol, **args)
                )
                async for event in safe_step_events(events, route[2]):
                    kind = event["kind"]
                    if kind == "http_error":
                        reason = _failure_info(out, event["status_code"])
                        break
                    accepted = True
                    if kind == "reasoning_delta" and on_reasoning:
                        pending = on_reasoning(event["text"])
                        if inspect.isawaitable(pending):
                            await pending
                    if kind == "delta":
                        yield event["text"]
                    elif kind in ("truncated_empty", "timeout"):
                        failure(out, kind)
                    elif kind == "step_complete" and event["content"].strip() and not event["tool_calls"]:
                        out.update(
                            prompt_tokens=event["prompt_tokens"],
                            completion_tokens=event["completion_tokens"],
                            truncated=event["truncated"],
                            used_llm=True,
                            **delivery_info(route, attempts[0], requested_label, reason),
                            status_code=200,
                            error_code="",
                            message_cn="",
                            degraded=False,
                            reason_code="",
                        )
                        return
        except Exception as exc:
            reason = _failure_info(out, exc=exc)
            if isinstance(exc, (ValueError, TypeError, AttributeError, KeyError, IndexError)):
                accepted = True
        if accepted:
            out["incomplete"] = True
            return
