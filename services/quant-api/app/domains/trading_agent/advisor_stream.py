"""Read content and tool events from a streamed model response."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.domains.copilot.metering import extract_usage_from_response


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
    complete = False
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
                async for raw_line in resp.aiter_lines():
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
                    finish = choices[0].get("finish_reason")
                    if finish and finish not in ("stop", "tool_calls"):
                        yield {"kind": "incomplete"}
                        return
                    if finish:
                        complete = True
                    delta = choices[0].get("delta") or {}

                    reasoning_piece = delta.get("reasoning_content")
                    if reasoning_piece and not emitted_reasoning_hint and not content_parts:
                        emitted_reasoning_hint = True
                        yield {"kind": "reasoning_active"}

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
    p_tok, c_tok, _ = extract_usage_from_response(
        {"usage": raw_usage} if raw_usage else None,
        prompt_chars=prompt_chars,
        completion_chars=len(comp_text) + sum(len(t["function"]["arguments"]) for t in assembled_tcs),
    )
    yield {
        "kind": "step_complete",
        "content": comp_text,
        "tool_calls": assembled_tcs,
        "prompt_tokens": p_tok,
        "completion_tokens": c_tok,
    }
