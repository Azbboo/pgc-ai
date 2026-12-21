"""Native streaming steps with the same event contract as the OpenAI reader."""

from __future__ import annotations

import json

import httpx

from app.domains.audit.redaction import REDACTED_VALUE
from app.domains.copilot.llm_protocols import Reply, parse_reply, tool_call
from app.domains.copilot.metering_policy import extract_usage_from_response


async def safe_step_events(events, key):
    """Prevent an upstream echo, including a key split between two text frames."""
    pending = {"delta": "", "reasoning_delta": ""}
    async for event in events:
        kind = event["kind"]
        if key and kind in pending:
            text = (pending[kind] + event["text"]).replace(key, REDACTED_VALUE)
            # Hold only a suffix which could still become the credential.
            cut = text.find(key[0], max(0, len(text) - len(key) + 1))
            while cut != -1 and not key.startswith(text[cut:]):
                cut = text.find(key[0], cut + 1)
            pending[kind] = "" if cut < 0 else text[cut:]
            if cut != 0:
                yield {**event, "text": text if cut < 0 else text[:cut]}
        elif key and kind == "step_complete":
            if len(key) >= 8 and key in json.dumps(event["tool_calls"], ensure_ascii=False):
                yield {"kind": "incomplete"}
                return
            for channel, suffix in pending.items():
                if suffix:
                    yield {"kind": channel, "text": suffix}
            redacted = {**event, "content": event["content"].replace(key, REDACTED_VALUE)}
            if isinstance(event.get("reasoning"), str):
                redacted["reasoning"] = event["reasoning"].replace(key, REDACTED_VALUE)
            yield redacted
        else:
            yield event


def final_events(reply: Reply, data, prompt_chars, *, streaming):
    from app.domains.copilot.llm_gateway import LENGTH_NOTE

    calls = reply.tool_calls
    content = reply.content
    if reply.truncated and (calls or len(content.strip()) < 40):
        yield {"kind": "truncated_empty"}
        return
    if not calls and not content.strip():
        yield {"kind": "incomplete"}
        return
    p, c, _ = extract_usage_from_response(
        data,
        prompt_chars=prompt_chars,
        completion_chars=len(content) + sum(len(t["function"]["arguments"]) for t in calls),
    )
    if not streaming:
        if reply.reasoning:
            yield {"kind": "reasoning_delta", "text": reply.reasoning}
        if content:
            yield {"kind": "delta", "text": content}
    if reply.truncated and not calls:
        yield {"kind": "delta", "text": LENGTH_NOTE}
        content += LENGTH_NOTE
    yield dict(
        kind="step_complete",
        content=content,
        reasoning=reply.reasoning,
        has_reasoning=bool(reply.reasoning),
        tool_calls=calls,
        truncated=reply.truncated,
        prompt_tokens=p,
        completion_tokens=c,
    )


class NativeStep:
    def __init__(self, protocol):
        self.protocol = protocol
        self.usage = {}
        self.complete = False
        self.reasoning = False
        self.reply = Reply()
        self.tools = {}
        self.fragments = {}

    def anthropic(self, chunk):
        kind = chunk.get("type")
        index = chunk.get("index", 0)
        if kind == "message_start":
            self.usage.update(chunk["message"].get("usage") or {})
        elif kind == "content_block_start":
            block = chunk["content_block"]
            if block["type"] == "tool_use":
                self.tools[index] = tool_call(block["name"], block.get("input"), block["id"])
            return block
        elif kind == "content_block_delta":
            delta = chunk.get("delta") or {}
            if delta.get("type") == "input_json_delta":
                self.fragments[index] = self.fragments.get(index, "") + delta["partial_json"]
            return delta
        elif kind == "message_delta":
            self.usage.update(chunk.get("usage") or {})
            self.reply.truncated |= (chunk.get("delta") or {}).get("stop_reason") == "max_tokens"
        elif kind == "message_stop":
            self.complete = True
        return {}

    def consume(self, chunk):
        if chunk.get("error") or chunk.get("type") == "error":
            raise ValueError("接收中断")
        if self.protocol == "gemini":
            delta = parse_reply("gemini", chunk)
            self.reply.tool_calls.extend(delta.tool_calls)
            self.reply.truncated |= delta.truncated
            self.usage.update(chunk.get("usageMetadata") or {})
            thought, text = delta.reasoning, delta.content
            self.complete |= any(
                candidate.get("finishReason") in ("STOP", "MAX_TOKENS")
                for candidate in chunk.get("candidates") or []
            )
        else:
            delta = self.anthropic(chunk)
            thought, text = delta.get("thinking"), delta.get("text")
        if thought:
            if not self.reasoning:
                self.reasoning = True
                yield {"kind": "reasoning_active"}
            yield {"kind": "reasoning_delta", "text": thought}
        if text:
            self.reply.content += text
            yield {"kind": "delta", "text": text}

    def finish(self, payload):
        if not self.complete:
            yield {"kind": "incomplete"}
            return
        for index, call in sorted(self.tools.items()):
            if partial := self.fragments.get(index):
                call["function"]["arguments"] = partial
            self.reply.tool_calls.append(call)
        usage_key = "usageMetadata" if self.protocol == "gemini" else "usage"
        yield from final_events(self.reply, {usage_key: self.usage}, len(str(payload)), streaming=True)


async def stream_native_step(client, *, protocol, url, headers, payload):
    state = NativeStep(protocol)
    accepted = False
    try:
        async with client.stream("POST", url, headers=headers, json=payload) as response:
            if response.status_code != 200:
                yield {"kind": "http_error", "status_code": response.status_code}
                return
            accepted = True
            async for line in response.aiter_lines():
                if not line.strip().startswith("data:"):
                    continue
                raw = line.strip()[5:].strip()
                if raw == "[DONE]":
                    if protocol != "gemini":
                        state.complete = True
                    break
                if raw:
                    for event in state.consume(json.loads(raw)):
                        yield event
                if state.complete and protocol == "anthropic":
                    break
        for event in state.finish(payload):
            yield event
    except Exception as exc:
        if not accepted:
            raise
        yield {"kind": "timeout" if isinstance(exc, (TimeoutError, httpx.TimeoutException)) else "incomplete"}
