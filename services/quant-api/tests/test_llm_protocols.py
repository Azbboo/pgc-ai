"""Wire format tests use local transports only."""

import json

import httpx
import pytest

from app.domains.audit.redaction import REDACTED_VALUE, redact_sensitive
from app.domains.copilot import llm_gateway
from app.domains.copilot.llm_protocol_stream import stream_native_step
from app.domains.copilot.llm_protocols import build_request, classify_provider_failure, parse_reply
from app.domains.copilot.metering_policy import extract_usage_from_response
from app.domains.trading_agent.advisor_actions import READERS
from app.domains.trading_agent.advisor_v2_stream import Delivery, routes
from app.domains.trading_agent.tool_registry import get_openai_tool_schemas
from app.engines.call_auction.llm_transport import AuctionLlmCircuitBreaker, route_id
from app.services.llm_route import LlmRoute, as_llm_route, normalize_protocol, route_identity

BASE = "https://example.invalid"
SECRET = "fixture-only"
FN = {
    "name": "quote",
    "description": "行情",
    "parameters": {
        "type": "object",
        "additionalProperties": False,
        "$schema": "unused",
        "properties": {"stock": {"type": "string", "default": "x"}},
    },
}
TOOLS = [{"type": "function", "function": FN}]
ARGS = {"stock": "甲"}
CALL = {"id": "abc", "type": "function", "function": {"name": "quote", "arguments": json.dumps(ARGS)}}
MESSAGES = [
    {"role": "system", "content": "规则"},
    {"role": "system", "content": "说明"},
    {"role": "user", "content": "分析"},
    {
        "role": "user",
        "content": [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,dGVzdA=="}}],
    },
    {"role": "assistant", "content": "核对"},
    {"role": "assistant", "content": None, "tool_calls": [CALL]},
    {"role": "tool", "tool_call_id": "abc", "content": "可查"},
]
A_USAGE = {"input_tokens": 23, "output_tokens": 9}
G_USAGE = {"promptTokenCount": 23, "candidatesTokenCount": 9}
A_PARTS = [
    {"type": "thinking", "thinking": "思考"},
    {"type": "text", "text": "正文"},
    {"type": "tool_use", "name": "quote", "id": "abc", "input": ARGS},
]
G_PARTS = [
    {"thought": True, "text": "思考"},
    {"text": "正文"},
    {"functionCall": {"name": "quote", "args": ARGS}, "thoughtSignature": "signature"},
]


def endpoint(protocol, base=BASE):
    return LlmRoute(base, "models/test", SECRET, protocol, "sample", "样本")


def test_route_and_openai():
    route = endpoint("openai")
    url, model, key = route
    assert route == (BASE, "models/test", SECRET) and all(route)
    assert key == route[2] and model == route[1] and url == BASE
    with pytest.raises(AttributeError):
        route.protocol = "other"
    assert SECRET not in repr(route)
    assert as_llm_route(tuple(route)).protocol == normalize_protocol("other") == "openai"
    assert route_identity(route) == route_identity(endpoint("openai", BASE + "/"))
    for identity in (route_identity, route_id):
        assert len({identity(endpoint(p)) for p in ("openai", "anthropic", "gemini")}) == 3
    url, headers, payload = build_request(tuple(route), MESSAGES, tools=TOOLS, max_tokens=32)
    assert url == BASE + "/chat/completions"
    assert headers["Authorization"] == "Bearer " + SECRET
    assert payload["max_tokens"] == 32 and payload["messages"] == MESSAGES and payload["tools"] == TOOLS
    reply = parse_reply(
        "openai", {"choices": [{"message": {"content": "正文", "reasoning": "思考", "tool_calls": [CALL]}}]}
    )
    assert reply.tool_calls == [CALL] and reply.content == "正文" and reply.reasoning == "思考"


@pytest.mark.parametrize("suffix", ["", "/v1", "/v1/"])
def test_anthropic_request(suffix):
    url, headers, payload = build_request(endpoint("anthropic", BASE + suffix), MESSAGES, tools=TOOLS)
    assert url == BASE + "/v1/messages" and SECRET not in url
    assert headers["x-api-key"] == SECRET and headers["anthropic-version"] == "2023-06-01"
    assert payload["system"] == "规则\n\n说明" and payload["max_tokens"] == 4096
    assert payload["tools"][0]["input_schema"] == FN["parameters"]
    turns = payload["messages"]
    assert [r["role"] for r in turns] == ["user", "assistant", "user"]
    assert turns[0]["content"][1]["source"] == {
        "type": "base64",
        "media_type": "image/jpeg",
        "data": "dGVzdA==",
    }
    assert turns[1]["content"][1] == A_PARTS[2]
    assert turns[2]["content"] == [{"type": "tool_result", "tool_use_id": "abc", "content": "可查"}]


@pytest.mark.parametrize("suffix,version", [("", "/v1beta"), ("/v1/", "/v1"), ("/v1beta", "/v1beta")])
def test_gemini_request(suffix, version):
    route = endpoint("gemini", BASE + suffix)
    url, headers, payload = build_request(route, MESSAGES, tools=TOOLS, max_tokens=260, stream=True)
    assert url == BASE + version + "/models/test:streamGenerateContent?alt=sse"
    assert headers["x-goog-api-key"] == SECRET and "key=" not in url and SECRET not in url
    assert build_request(route, MESSAGES)[0] == BASE + version + "/models/test:generateContent"
    assert payload["generationConfig"]["maxOutputTokens"] == 260
    assert payload["systemInstruction"] == {"parts": [{"text": "规则\n\n说明"}]}
    turns = payload["contents"]
    assert [r["role"] for r in turns] == ["user", "model", "user"]
    assert turns[0]["parts"][1] == {"inlineData": {"mimeType": "image/jpeg", "data": "dGVzdA=="}}
    assert turns[1]["parts"][1]["functionCall"] == G_PARTS[2]["functionCall"]
    assert turns[2]["parts"][0]["functionResponse"] == {"name": "quote", "response": {"result": "可查"}}
    schema = payload["tools"][0]["functionDeclarations"][0]["parameters"]
    assert schema == {"type": "object", "properties": {"stock": {"type": "string"}}}
    assert "default" in FN["parameters"]["properties"]["stock"]


@pytest.mark.parametrize(
    "ids", [(None, "gemini_0"), ("gemini_1", None), ("id1", "id2"), (None, None), ("", "")]
)
@pytest.mark.parametrize("streaming", [True, False])
async def test_gemini_matching_ids_for_out_of_order_parallel_results(ids, streaming):
    parts = []
    for symbol, provider_id in zip(("甲", "乙"), ids, strict=True):
        fn = {"name": "quote", "args": {"stock": symbol}}
        if provider_id is not None:
            fn["id"] = provider_id
        parts.append({"functionCall": fn, "thoughtSignature": "sig-" + symbol})
    if streaming:
        events = await native_events("gemini", stream_response([gemini(parts[:1], None), gemini(parts[1:])]))
        calls = events[-1]["tool_calls"]
    else:
        calls = parse_reply("gemini", gemini(parts)).tool_calls
    assert len({c["id"] for c in calls}) == 2
    assert all(c["id"] not in ids for c in calls)
    for call, provider_id in zip(calls, ids, strict=True):
        assert ("provider_call_id" in call) == bool(provider_id)
        assert call.get("provider_call_id") == (provider_id or None)
    messages = [
        MESSAGES[2],
        {"role": "assistant", "tool_calls": calls},
        {"role": "tool", "tool_call_id": calls[1]["id"], "content": "200"},
        {"role": "tool", "tool_call_id": calls[0]["id"], "content": "100"},
    ]
    turns = build_request(endpoint("gemini"), messages)[2]["contents"]
    for i, provider_id in enumerate(ids):
        expected = {"id": provider_id} if provider_id else {}
        fn = turns[1]["parts"][i]
        assert fn["thoughtSignature"] == parts[i]["thoughtSignature"]
        assert fn["functionCall"] == {"name": "quote", "args": parts[i]["functionCall"]["args"], **expected}
        assert turns[2]["parts"][1 - i]["functionResponse"] == {
            "name": "quote",
            "response": {"result": str(100 * (i + 1))},
            **expected,
        }


def gemini(parts, finish="STOP"):
    return {"candidates": [{"content": {"parts": parts}, "finishReason": finish}], "usageMetadata": G_USAGE}


def test_gemini_declares_all_readers_without_empty_object_schemas():
    tools = [t for t in get_openai_tool_schemas() if t["function"]["name"] in READERS]
    _, _, payload = build_request(endpoint("gemini"), MESSAGES, tools=tools)
    declarations = {fn["name"]: fn for fn in payload["tools"][0]["functionDeclarations"]}
    assert declarations.keys() == READERS
    assert "parameters" not in declarations["get_market_regime_and_gate"]
    assert declarations["search_live_catalysts"]["parameters"]["required"] == ["query"]
    for tool in tools:
        fn = tool["function"]
        params = declarations[fn["name"]].get("parameters")
        if fn["parameters"]["properties"]:
            assert params["properties"] == fn["parameters"]["properties"]
            assert params.get("required") != []
        else:
            assert params is None
    optional = {"function": {**FN, "parameters": {**FN["parameters"], "required": []}}}
    _, _, payload = build_request(endpoint("gemini"), MESSAGES, tools=[optional])
    assert "required" not in payload["tools"][0]["functionDeclarations"][0]["parameters"]
    assert optional["function"]["parameters"]["required"] == []


@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
def test_truncated_history_skips_leading_assistant_preserving_system_and_user(protocol):
    route = endpoint(protocol)
    history = [*MESSAGES[:2], *MESSAGES[4:], *MESSAGES[2:]]
    assert build_request(route, history) == build_request(route, MESSAGES)
    single = build_request(route, [MESSAGES[2]])[2]
    assert (single.get("messages") or single["contents"])[0]["role"] == "user"


def anthropic(parts, finish="end_turn"):
    return {"content": parts, "usage": A_USAGE, "stop_reason": finish}


@pytest.mark.parametrize(
    "protocol,body",
    [
        (
            "anthropic",
            anthropic(
                [
                    {"type": "redacted_thinking", "data": "hidden"},
                    {"type": "thinking", "thinking": None},
                    {"type": "text", "text": None},
                    *A_PARTS[:2],
                ]
            ),
        ),
        ("gemini", gemini([{"text": None}, {"thought": True, "text": None}, *G_PARTS[:2]])),
    ],
)
def test_native_null_text_and_private_thoughts_are_skipped(protocol, body):
    reply = parse_reply(protocol, body)
    assert (reply.reasoning, reply.content) == ("思考", "正文")


@pytest.mark.parametrize(
    "protocol,body",
    [("anthropic", anthropic(A_PARTS, "max_tokens")), ("gemini", gemini(G_PARTS, "MAX_TOKENS"))],
)
def test_native_reply_and_usage(protocol, body):
    reply = parse_reply(protocol, body)
    assert (reply.content, reply.reasoning, reply.truncated) == ("正文", "思考", True)
    assert json.loads(reply.tool_calls[0]["function"]["arguments"]) == ARGS
    again = parse_reply(protocol, body).tool_calls
    if protocol == "gemini":
        assert reply.tool_calls[0]["id"] != again[0]["id"]
    else:
        assert reply.tool_calls == again
    assert extract_usage_from_response(body) == (23, 9, 32)
    if protocol == "gemini":
        assert reply.tool_calls[0]["thoughtSignature"] == "signature"


def stream_response(frames):
    return httpx.Response(200, text="".join("data: " + json.dumps(chunk) + "\n\n" for chunk in frames))


async def native_events(protocol, response):
    url, headers, payload = build_request(endpoint(protocol), MESSAGES, stream=True)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: response)) as client:
        return [
            e
            async for e in stream_native_step(
                client, protocol=protocol, url=url, headers=headers, payload=payload
            )
        ]


@pytest.mark.parametrize("suffix", ["", "data: [DONE]\n\n"])
async def test_gemini_partial_text_requires_a_finish_reason(suffix):
    partial = {"candidates": [{"content": {"parts": [{"text": "前半句"}]}}]}
    response = httpx.Response(200, text=stream_response([partial, {"usageMetadata": G_USAGE}]).text + suffix)
    assert await native_events("gemini", response) == [
        {"kind": "delta", "text": "前半句"},
        {"kind": "incomplete"},
    ]


async def test_gemini_any_candidate_can_signal_completion():
    chunk = {"candidates": [{"content": {"parts": [{"text": "正文"}]}}, {"finishReason": "STOP"}]}
    events = await native_events("gemini", stream_response([chunk, {"usageMetadata": G_USAGE}]))
    assert events[-1]["kind"] == "step_complete" and events[-1]["completion_tokens"] == 9


async def test_anthropic_stream_skips_null_deltas_and_private_thoughts():
    chunks = [
        {"type": "content_block_start", "content_block": {"type": "redacted_thinking", "data": "hidden"}},
        {"type": "content_block_delta", "delta": None},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "正文"}},
        {"type": "message_delta", "delta": None, "usage": A_USAGE},
        {"type": "message_stop"},
    ]
    events = await native_events("anthropic", stream_response(chunks))
    assert events[:-1] == [{"kind": "delta", "text": "正文"}]
    assert events[-1]["kind"] == "step_complete" and events[-1]["completion_tokens"] == 9


def frames(protocol, *, truncated=False):
    if protocol == "gemini":
        return [{"candidates": [{"content": {"parts": [part]}}]} for part in G_PARTS[:2]] + [
            gemini([] if truncated else G_PARTS[2:], "MAX_TOKENS" if truncated else "STOP")
        ]
    chunks = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 23}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "思考"}},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": "正"}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "文"}},
    ]
    if not truncated:
        chunks.append(
            {"type": "content_block_start", "index": 2, "content_block": {**A_PARTS[2], "input": {}}}
        )
        for frag in ['{"stock":', '"甲"}']:
            chunks.append(
                {
                    "type": "content_block_delta",
                    "index": 2,
                    "delta": {"type": "input_json_delta", "partial_json": frag},
                }
            )
    return [
        *chunks,
        {
            "type": "message_delta",
            "delta": {"stop_reason": "max_tokens" if truncated else "tool_use"},
            "usage": {"output_tokens": 9},
        },
        {"type": "message_stop"},
    ]


@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
@pytest.mark.parametrize("truncated", [True, False])
async def test_native_stream(protocol, truncated):
    url, headers, payload = build_request(endpoint(protocol), MESSAGES, tools=TOOLS, stream=True)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: stream_response(frames(protocol, truncated=truncated)))
    ) as client:
        events = [
            e
            async for e in stream_native_step(
                client, protocol=protocol, url=url, headers=headers, payload=payload
            )
        ]
    assert events[:2] == [{"kind": "reasoning_active"}, {"kind": "reasoning_delta", "text": "思考"}]
    assert "".join(e["text"] for e in events if e["kind"] == "delta") == "正文"
    last = events[-1]
    if truncated:
        assert last["kind"] == "truncated_empty"
    else:
        assert last["kind"] == "step_complete"
        assert last["prompt_tokens"] == 23 and last["completion_tokens"] == 9
        call = last["tool_calls"][0]
        assert json.loads(call["function"]["arguments"]) == ARGS
        followup = [
            *MESSAGES[:4],
            {"role": "assistant", "content": last["content"], "tool_calls": [call]},
            {"role": "tool", "tool_call_id": call["id"], "content": "结果"},
        ]
        _, _, body = build_request(endpoint(protocol), followup)
        if protocol == "gemini":
            assert body["contents"][-2]["parts"][-1]["thoughtSignature"] == "signature"
            assert body["contents"][-1]["parts"][0]["functionResponse"]["name"] == "quote"
        else:
            assert body["messages"][-1]["content"][0]["tool_use_id"] == "abc"


@pytest.mark.parametrize("streaming", [True, False])
async def test_gateway_fallback_across_protocols(monkeypatch, streaming):
    original = httpx.AsyncClient
    observed = []

    def wire(request):
        observed.append(request.url.path)
        if len(observed) == 1:
            return httpx.Response(429)
        assert request.headers["x-goog-api-key"] == SECRET
        return (
            stream_response([gemini(G_PARTS[:2])])
            if streaming
            else httpx.Response(200, json=gemini(G_PARTS[:2]))
        )

    monkeypatch.setattr(httpx, "AsyncClient", lambda **_: original(transport=httpx.MockTransport(wire)))
    monkeypatch.setattr(llm_gateway, "is_current_request_llm_allowed", lambda: True)
    usage = {}
    params = dict(
        base_url=BASE,
        model="models/test",
        api_key=SECRET,
        display_name="主模型",
        messages=MESSAGES,
        fallback_routes=[endpoint("gemini")],
        usage_out=usage,
    )
    if streaming:
        reasoning = []
        text = "".join(
            [
                part
                async for part in llm_gateway.stream_openai_chat_metered(
                    **params, on_reasoning=reasoning.append
                )
            ]
        )
        assert reasoning == ["思考"]
    else:
        text, p, c = await llm_gateway.call_openai_chat_metered(**params)
        assert (p, c) == (23, 9)
    assert text == "正文" and usage["protocol"] == "gemini" and usage["profile_id"] == "sample"
    assert usage["fallback_used"] and usage["fallback_from_label"] == "主模型"
    assert "频繁" in usage["fallback_notice"] and "样本" in usage["fallback_notice"]
    assert len(observed) == 2 and not usage["degraded"]


@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
async def test_invalid_accepted_native_stream_cannot_retry(protocol):
    calls = []

    def wire(req):
        calls.append(req.url.path)
        return httpx.Response(200, text="data: {\n\n")

    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        events = [
            e
            async for e in routes(
                client, [endpoint(protocol), endpoint("openai")], MESSAGES, TOOLS, True, Delivery()
            )
        ]
    assert events == [{"kind": "incomplete"}] and len(calls) == 1


@pytest.mark.parametrize("protocol", ["gemini", "anthropic"])
async def test_auction_native(protocol):
    def wire(req):
        body = json.loads(req.content)
        text = '{"pro_score":73}'
        if protocol == "gemini":
            assert body["generationConfig"]["maxOutputTokens"] == 260
            data = gemini([{"text": text}])
        else:
            assert body["max_tokens"] == 260
            data = anthropic([{"type": "text", "text": text}])
        return httpx.Response(200, json=data)

    breaker = AuctionLlmCircuitBreaker(("", "", None))
    async with httpx.AsyncClient(transport=httpx.MockTransport(wire)) as client:
        breaker.client = client
        assert await breaker._post(endpoint(protocol), "规则", "提问", 0.1) == {"pro_score": 73}
    assert breaker.usage == [("models/test", 23, 9)]


def test_redaction_and_classification():
    key = "AIza" + "a_3-" * 8
    for val in (key, "x-api-key: " + SECRET, "x-goog-api-key=" + SECRET, {"x-goog-api-key": SECRET}):
        result = str(redact_sensitive(val))
        assert REDACTED_VALUE in result and SECRET not in result and key not in result
    assert classify_provider_failure(exc=httpx.ConnectError(SECRET))[0] == "network_error"
    for status, code in [
        (403, "auth_error"),
        (400, "invalid_request"),
        (422, "invalid_request"),
        (500, "upstream_error"),
        (200, "empty_reply"),
    ]:
        assert classify_provider_failure(status)[0] == code


@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
async def test_native_eof_and_output_redaction(protocol, monkeypatch):
    original = httpx.AsyncClient

    def wire(req):
        if protocol == "gemini":
            chunks = [
                {"candidates": [{"content": {"parts": [{"text": part}]}}]}
                for part in ("正文" + SECRET[:4], SECRET[4:] + "结尾")
            ]
            chunks.append(gemini([]))
        else:
            chunks = [
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": part}}
                for part in ("正文" + SECRET[:4], SECRET[4:] + "结尾")
            ]
            chunks.append({"type": "message_stop"})
        return stream_response(chunks)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **_: original(transport=httpx.MockTransport(wire)))
    monkeypatch.setattr(llm_gateway, "is_current_request_llm_allowed", lambda: True)
    output = [
        piece
        async for piece in llm_gateway.stream_openai_chat_metered(
            base_url=BASE, model="model", api_key=SECRET, protocol=protocol, messages=MESSAGES
        )
    ]
    assert "".join(output) == "正文" + REDACTED_VALUE + "结尾"
