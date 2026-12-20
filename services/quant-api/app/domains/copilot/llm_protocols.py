"""Translate the internal chat format at the HTTP boundary."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

from app.services.llm_route import Route, as_llm_route


def classify_provider_failure(
    status_code: int | None = None, exc: BaseException | None = None
) -> tuple[str, str]:
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)) or status_code in (408, 504):
        return "timeout", "响应超时"
    if status_code in (401, 403):
        return "auth_error", "访问密钥无效或权限不足"
    if status_code == 404:
        return "not_found", "未找到模型或服务地址"
    if status_code == 429:
        return "rate_limit", "请求过于频繁"
    if status_code in (400, 422):
        return "invalid_request", "请求格式不受支持"
    if status_code is not None and status_code >= 500:
        return "upstream_error", "模型服务暂时异常"
    if isinstance(exc, (httpx.RequestError, OSError)):
        return "network_error", "网络连接失败"
    if status_code in (None, 200) and not isinstance(exc, httpx.HTTPError):
        return "empty_reply", "未收到有效回复"
    return "upstream_error", "模型服务暂时异常"


def _schema(value, properties=False):
    if isinstance(value, list):
        return [_schema(v) for v in value]
    if not isinstance(value, dict):
        return value
    unsupported = {"additionalProperties", "$schema", "default", "examples", "$id", "title", "strict"}
    return {
        k: _schema(v, not properties and k == "properties")
        for k, v in value.items()
        if properties or (k not in unsupported and not (k == "required" and v == []))
    }


def _gemini_declaration(fn):
    declaration = _schema(fn)
    params = declaration.get("parameters") or {}
    if params.get("type") == "object" and not params.get("properties"):
        del declaration["parameters"]
    return declaration


def _blocks(content, gemini):
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    for part in content or []:
        if part.get("type") == "text" and part.get("text"):
            yield {"text": part["text"]} if gemini else {"type": "text", "text": part["text"]}
        elif part.get("type") == "image_url":
            src = part["image_url"]
            url = src["url"] if isinstance(src, dict) else src
            header, _, data = url.partition(",")
            match = re.fullmatch(r"data:(image/[\w.+-]+);base64", header)
            if not match or not data:
                raise ValueError("图片格式不受支持")
            mime = match[1]
            if gemini:
                yield {"inlineData": {"mimeType": mime, "data": data}}
            else:
                yield {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}


def _turns(messages, gemini):
    turns, system, names = [], [], {}
    key = "parts" if gemini else "content"
    for msg in messages:
        role = msg["role"]
        content = msg.get("content")
        if role == "system":
            system.extend(block["text"] for block in _blocks(content, gemini) if "text" in block)
            continue
        # A trimmed history may start mid-reply or with an orphaned tool result.
        if not turns and role != "user":
            continue
        if role == "tool":
            role = "user"
            cid = msg["tool_call_id"]
            if gemini:
                name, provider_id = names.get(cid, (msg.get("name"), None))
                result = {"name": name, "response": {"result": content}}
                if provider_id is not None:
                    result["id"] = provider_id
                blocks = [{"functionResponse": result}]
            else:
                blocks = [{"type": "tool_result", "tool_use_id": cid, "content": str(content)}]
        else:
            blocks = list(_blocks(content, gemini))
            for call in msg.get("tool_calls") or []:
                fn, cid = call["function"], call["id"]
                name = fn["name"]
                provider_id = call.get("provider_call_id")
                names[cid] = name, provider_id
                args = fn.get("arguments") or {}
                if isinstance(args, str):
                    args = json.loads(args)
                if not isinstance(args, dict):
                    raise ValueError("工具参数格式不正确")
                if gemini:
                    block = {"functionCall": {"name": name, "args": args}}
                    if provider_id is not None:
                        block["functionCall"]["id"] = provider_id
                    if signature := call.get("thoughtSignature"):
                        block["thoughtSignature"] = signature
                    blocks.append(block)
                else:
                    blocks.append({"type": "tool_use", "id": cid, "name": name, "input": args})
            if gemini and role == "assistant":
                role = "model"
        if blocks:
            if turns and turns[-1]["role"] == role:
                turns[-1][key].extend(blocks)
            else:
                turns.append({"role": role, key: blocks})
    return "\n\n".join(system), turns


def build_request(
    route: Route, messages: list[dict], *, temperature=0.4, tools=None, max_tokens=None, stream=False
) -> tuple[str, dict, dict]:
    endpoint = as_llm_route(route)
    base, model, key = endpoint
    headers = {"Content-Type": "application/json"}
    if endpoint.protocol == "openai":
        headers["Authorization"] = f"Bearer {key}"
        payload = dict(model=model, temperature=temperature, messages=messages)
        if tools:
            payload.update(tools=tools, tool_choice="auto")
        if max_tokens:
            payload["max_tokens"] = max_tokens
        return base + "/chat/completions", headers, payload

    gemini = endpoint.protocol == "gemini"
    system, turns = _turns(messages, gemini)
    functions = [item["function"] for item in tools or []]
    if not gemini:
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        payload = dict(model=model, messages=turns, temperature=temperature, max_tokens=max_tokens or 4096)
        if stream:
            payload["stream"] = True
        if system:
            payload["system"] = system
        if functions:
            payload["tools"] = [
                dict(
                    name=fn["name"],
                    description=fn.get("description", ""),
                    input_schema=fn.get("parameters") or {"type": "object"},
                )
                for fn in functions
            ]
        return base + ("/messages" if base.endswith("/v1") else "/v1/messages"), headers, payload

    headers["x-goog-api-key"] = key
    if not base.endswith(("/v1beta", "/v1")):
        base += "/v1beta"
    method = "streamGenerateContent?alt=sse" if stream else "generateContent"
    name = quote(model.removeprefix("models/"), safe="-._")
    payload = {"contents": turns, "generationConfig": {"temperature": temperature}}
    if max_tokens:
        payload["generationConfig"]["maxOutputTokens"] = max_tokens
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    if functions:
        payload["tools"] = [{"functionDeclarations": [_gemini_declaration(fn) for fn in functions]}]
    return f"{base}/models/{name}:{method}", headers, payload


def tool_call(name, args, cid):
    return {
        "type": "function",
        "id": cid,
        "function": {
            "name": name,
            "arguments": json.dumps(args or {}, ensure_ascii=False, separators=(",", ":")),
        },
    }


@dataclass
class Reply:
    content: str = ""
    reasoning: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    truncated: bool = False


def parse_reply(protocol: str, data: dict[str, Any], offset=0) -> Reply:
    if data.get("error"):
        raise ValueError("模型服务返回异常")
    if protocol == "openai":
        choice = (data.get("choices") or [{}])[0]
        finish = choice.get("finish_reason")
        if finish not in (None, "stop", "tool_calls", "length"):
            raise ValueError("未收到完整回复")
        msg = choice.get("message") or {}
        text = msg.get("content") or ""
        if not isinstance(text, str):
            raise ValueError("未收到有效回复")
        return Reply(
            text,
            msg.get("reasoning_content") or msg.get("reasoning") or "",
            msg.get("tool_calls") or [],
            finish == "length",
        )
    reply = Reply()
    if protocol == "anthropic":
        reply.truncated = data.get("stop_reason") == "max_tokens"
        for block in data.get("content") or []:
            if block["type"] == "text":
                reply.content += block.get("text") or ""
            elif block["type"] == "thinking":
                reply.reasoning += block.get("thinking") or ""
            elif block["type"] == "tool_use":
                reply.tool_calls.append(tool_call(block["name"], block.get("input"), block["id"]))
    else:
        choice = (data.get("candidates") or [{}])[0]
        finish = choice.get("finishReason")
        if finish not in (None, "STOP", "MAX_TOKENS"):
            raise ValueError("未收到完整回复")
        reply.truncated = finish == "MAX_TOKENS"
        for part in (choice.get("content") or {}).get("parts") or []:
            if fn := part.get("functionCall"):
                cid = fn.get("id") if fn.get("id") is not None else f"gemini_{offset + len(reply.tool_calls)}"
                call = tool_call(fn["name"], fn.get("args"), cid)
                if fn.get("id") is not None:
                    call["provider_call_id"] = cid
                if part.get("thoughtSignature"):
                    call["thoughtSignature"] = part["thoughtSignature"]
                reply.tool_calls.append(call)
            elif part.get("thought") is True:
                reply.reasoning += part.get("text") or ""
            else:
                reply.content += part.get("text") or ""
    return reply
