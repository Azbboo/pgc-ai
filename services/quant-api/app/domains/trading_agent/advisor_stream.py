"""Read content and tool events from a streamed model response."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.domains.copilot.llm_gateway import LENGTH_NOTE
from app.domains.copilot.metering import extract_usage_from_response


async def _accepted_lines(resp):
    # A successful status commits the stream, even if the body breaks before its first token.
    try:
        async for line in resp.aiter_lines():
            yield line
    except (TimeoutError, httpx.TimeoutException):
        yield "timeout"
    except Exception:
        yield "incomplete"


async def _stream_llm_step(
    client: httpx.AsyncClient,
    *,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
) -> AsyncIterator[dict[str, Any]]:
    """Consume one OpenAI-compatible streaming Chat Completions step, yielding live deltas & assembled tool_calls."""
    tool_calls_acc: dict[int, dict[str, str]] = {}
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    has_reasoning = False
    complete = truncated = False
    emitted_reasoning_hint = False
    raw_usage: dict[str, Any] | None = None
    prompt_chars = sum(len(str(m.get("content") or "")) for m in (payload.get("messages") or []))

    for include_usage in (True, False):
        req_payload = {**payload, "stream": True}
        if include_usage:
            req_payload["stream_options"] = {"include_usage": True}

        retry_no_opts = False
        async with client.stream("POST", url, headers=headers, json=req_payload) as resp:
            if resp.status_code == 400 and include_usage:
                retry_no_opts = True
            elif resp.status_code != 200:
                yield {"kind": "http_error", "status_code": resp.status_code}
                return
            else:
                async for raw_line in _accepted_lines(resp):
                    if raw_line in ("incomplete", "timeout"):
                        yield {"kind": raw_line}
                        return
                    line = raw_line.strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        if data_str == "[DONE]":
                            complete = True
                            break
                        continue
                    try:
                        chunk = json.loads(data_str)
                    except ValueError:
                        yield {"kind": "incomplete"}
                        return
                    if not isinstance(chunk, dict) or chunk.get("error"):
                        yield {"kind": "incomplete"}
                        return

                    if isinstance(chunk.get("usage"), dict):
                        raw_usage = chunk["usage"]

                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    if (
                        not isinstance(choices, list)
                        or not isinstance(choices[0], dict)
                        or not isinstance(choices[0].get("delta") or {}, dict)
                    ):
                        yield {"kind": "incomplete"}
                        return
                    finish = choices[0].get("finish_reason")
                    if finish and finish not in ("stop", "tool_calls", "length"):
                        yield {"kind": "incomplete"}
                        return
                    if finish:
                        complete = True
                        truncated |= finish == "length"
                    delta = choices[0].get("delta") or {}

                    if "reasoning_content" in delta or "reasoning" in delta:
                        has_reasoning = True
                    reasoning_piece = delta.get("reasoning_content") or delta.get("reasoning")
                    if reasoning_piece and not emitted_reasoning_hint:
                        emitted_reasoning_hint = True
                        yield {"kind": "reasoning_active"}

                    if isinstance(reasoning_piece, str) and reasoning_piece:
                        reasoning_parts.append(reasoning_piece)
                        yield {"kind": "reasoning_delta", "text": reasoning_piece}

                    content_piece = delta.get("content")
                    if content_piece is not None and not isinstance(content_piece, str):
                        yield {"kind": "incomplete"}
                        return
                    if content_piece:
                        txt = content_piece
                        content_parts.append(txt)
                        yield {"kind": "delta", "text": txt}

                    tc_deltas = delta.get("tool_calls") or []
                    for tc in tc_deltas:
                        idx = int(tc.get("index") or 0)
                        entry = tool_calls_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                        if tc.get("id"):
                            entry["id"] = str(tc["id"])
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            entry["name"] += str(fn["name"])
                        if fn.get("arguments"):
                            entry["arguments"] += str(fn["arguments"])
        if retry_no_opts:
            continue
        break

    if not complete:
        yield {"kind": "incomplete"}
        return

    assembled_tcs = [
        {
            "id": v["id"] or f"tc_{uuid.uuid4().hex[:8]}",
            "type": "function",
            "function": {"name": v["name"], "arguments": v["arguments"] or "{}"},
        }
        for _, v in sorted(tool_calls_acc.items())
        if v["name"]
    ]
    comp_text = "".join(content_parts)
    if truncated:
        if len(comp_text.strip()) < 40:
            yield {"kind": "truncated_empty"}
            yield {"kind": "incomplete"}
            return
        assembled_tcs.clear()
        yield {"kind": "delta", "text": LENGTH_NOTE}
    if not assembled_tcs and not comp_text.strip():
        yield {"kind": "incomplete"}
        return
    p_tok, c_tok, _ = extract_usage_from_response(
        {"usage": raw_usage} if raw_usage else None,
        prompt_chars=prompt_chars,
        completion_chars=len(comp_text) + sum(len(t["function"]["arguments"]) for t in assembled_tcs),
    )
    yield {
        "kind": "step_complete",
        "content": comp_text + (LENGTH_NOTE if truncated else ""),
        "reasoning": "".join(reasoning_parts),
        "has_reasoning": has_reasoning,
        "truncated": truncated,
        "tool_calls": assembled_tcs,
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
    }
