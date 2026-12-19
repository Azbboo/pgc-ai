"""Shared OpenAI-compatible Chat & Streaming Gateway with Token Usage Extraction & Budget Guard."""

from __future__ import annotations

import inspect
import logging
import ssl
from collections.abc import AsyncIterator, Callable
from contextvars import ContextVar
from typing import Any

import certifi
import httpx

from app.domains.copilot.metering import (
    extract_usage_from_response,
    is_current_request_llm_allowed,
)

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


logger = logging.getLogger("pgc_ai.llm_gateway")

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
    timeout: float | httpx.Timeout = LLM_READ_TIMEOUT,
    usage_out: dict[str, Any] | None = None,
    bypass_request_guard: bool = False,
    fallback_routes: list[tuple[str, str, str | None]] | None = None,
) -> tuple[str | None, int, int]:
    """Call OpenAI-compatible Chat Completions with optional automatic multi-provider failover."""
    attempts = _build_route_attempts(base_url, model, api_key, fallback_routes)
    reset_last_llm_usage()
    if not attempts:
        failure(usage_out, "no_api_key")
        return None, 0, 0
    if not bypass_request_guard and not is_current_request_llm_allowed():
        failure(usage_out, "quota_budget")
        return None, 0, 0

    prompt_chars = _estimate_messages_chars(messages)
    _LAST_LLM_USAGE.set(None)

    for idx, (cur_url, cur_model, cur_key) in enumerate(attempts):
        failure(usage_out)
        url = f"{cur_url}/chat/completions"
        headers = {"Authorization": f"Bearer {cur_key}", "Content-Type": "application/json"}
        payload = {
            "model": cur_model,
            "temperature": temperature,
            "messages": messages,
        }
        try:
            async with httpx.AsyncClient(
                timeout=llm_timeout(timeout), verify=ssl.create_default_context(cafile=certifi.where())
            ) as client:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code != 200:
                    if idx + 1 < len(attempts):
                        logger.warning(
                            "Model route %d unavailable (status %d), retrying.",
                            idx + 1,
                            resp.status_code,
                        )
                    continue
                data = resp.json()
                choices = data.get("choices") or []
                if not choices:
                    continue
                truncated = choices[0].get("finish_reason") == "length"
                if choices[0].get("finish_reason") not in (None, "stop", "length"):
                    continue
                text = choices[0].get("message", {}).get("content")
                if truncated and (not isinstance(text, str) or len(text.strip()) < 40):
                    failure(usage_out, "truncated_empty")
                    continue
                if not isinstance(text, str) or not (text := text.strip()):
                    continue
                p_tok, c_tok, _ = extract_usage_from_response(
                    data, prompt_chars=prompt_chars, completion_chars=len(text)
                )
                _LAST_LLM_USAGE.set((p_tok, c_tok))
                if usage_out is not None:
                    usage_out.update(
                        truncated=truncated,
                        used_llm=True,
                        degraded=False,
                        model=cur_model,
                        prompt_tokens=p_tok,
                        completion_tokens=c_tok,
                        reason_code="",
                    )
                return text + (LENGTH_NOTE if truncated else ""), p_tok, c_tok
        except (httpx.TimeoutException, TimeoutError):
            failure(usage_out, "timeout")
        except Exception:
            if idx + 1 < len(attempts):
                logger.warning(
                    "Model route %d failed, retrying.",
                    idx + 1,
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
    timeout: float | httpx.Timeout = LLM_READ_TIMEOUT,
    usage_out: dict[str, Any] | None = None,
    fallback_routes: list[tuple[str, str, str | None]] | None = None,
    on_reasoning: Callable[[str], Any] | None = None,
) -> AsyncIterator[str]:
    """Only fail over before accepting an upstream stream."""
    from app.domains.trading_agent.advisor_stream import _stream_llm_step

    out = usage_out if usage_out is not None else {}
    out.update(prompt_tokens=0, completion_tokens=0, used_llm=False, incomplete=False, truncated=False)
    attempts = _build_route_attempts(base_url, model, api_key, fallback_routes)
    if not attempts or not is_current_request_llm_allowed():
        failure(out, "no_api_key" if not attempts else "quota_budget")
        return
    for url, name, key in attempts:
        accepted = False
        failure(out)
        try:
            async with httpx.AsyncClient(
                timeout=llm_timeout(timeout), verify=ssl.create_default_context(cafile=certifi.where())
            ) as client:
                async for event in _stream_llm_step(
                    client,
                    url=url + "/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    payload={"model": name, "temperature": temperature, "messages": messages},
                ):
                    kind = event["kind"]
                    if kind == "http_error":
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
                            model=name,
                            degraded=False,
                            reason_code="",
                        )
                        return
        except (httpx.TimeoutException, TimeoutError):
            failure(out, "timeout")
        except (ValueError, TypeError, AttributeError, KeyError, IndexError):
            accepted = True
            failure(out)
        except Exception:
            failure(out)
        if accepted:
            out["incomplete"] = True
            return
