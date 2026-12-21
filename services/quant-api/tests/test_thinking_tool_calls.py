"""Regression tests for thinking-mode multi-turn tool calls (e.g. DeepSeek reasoning_content)."""

import json

import httpx
import pytest

from app.domains.audit.redaction import REDACTED_VALUE
from app.domains.copilot.llm_protocol_stream import safe_step_events
from tests.advisor_v2_support import BODY, USAGE, ask, response, setup
from tests.test_research_jobs import desk as desk  # noqa: F401


@pytest.mark.asyncio
@pytest.mark.parametrize("streaming", [True, False])
async def test_thinking_tool_call_passes_reasoning_content_back(desk, monkeypatch, streaming):
    seen_assistant_messages = []

    async def callback(body):
        msgs = body["messages"]
        assistants = [m for m in msgs if m.get("role") == "assistant" and m.get("tool_calls")]
        if not assistants:
            tc = {
                "index": 0,
                "id": "call_think_1",
                "type": "function",
                "function": {"name": "get_market_regime_and_gate", "arguments": "{}"},
            }
            if streaming:
                return response(
                    {"reasoning_content": "先查大盘情绪"},
                    {"reasoning_content": "再给结论"},
                    {"tool_calls": [tc]},
                    finish="tool_calls",
                )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "reasoning_content": "先查大盘情绪再给结论",
                                "tool_calls": [
                                    {
                                        "id": "call_think_1",
                                        "type": "function",
                                        "function": {"name": "get_market_regime_and_gate", "arguments": "{}"},
                                    }
                                ],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ],
                    "usage": USAGE,
                },
            )
        seen_assistant_messages.extend(assistants)
        if "reasoning_content" not in assistants[-1]:
            return httpx.Response(
                400,
                json={"error": {"message": "The `reasoning_content` in the thinking mode must be passed back."}},
            )
        if streaming:
            return response({"reasoning_content": "已拿到情绪"}, {"content": BODY}, finish="stop")
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": BODY}, "finish_reason": "stop"}],
                "usage": USAGE,
            },
        )

    requests, _ = setup(monkeypatch, callback)
    _, done = await ask(desk[0], streaming=streaming)
    assert not done["degraded"] and done["reply"] == BODY
    assert len(requests) == 2
    assert seen_assistant_messages[-1]["reasoning_content"] == "先查大盘情绪再给结论"


@pytest.mark.asyncio
async def test_non_thinking_tool_call_omits_reasoning_content_and_failover_strips_foreign_reasoning(desk, monkeypatch):
    seen_spare_messages = []

    async def callback(body):
        msgs = body["messages"]
        assistants = [m for m in msgs if m.get("role") == "assistant" and m.get("tool_calls")]
        if not assistants:
            tc = {
                "index": 0,
                "id": "call_think_2",
                "type": "function",
                "function": {"name": "get_market_regime_and_gate", "arguments": "{}"},
            }
            return response({"reasoning_content": "主路由思考"}, {"tool_calls": [tc]}, finish="tool_calls")
        if body["model"] == "main":
            assert assistants[-1]["reasoning_content"] == "主路由思考"
            return httpx.Response(503)
        seen_spare_messages.extend(assistants)
        return response({"content": BODY}, finish="stop")

    requests, _ = setup(monkeypatch, callback)
    _, done = await ask(desk[0], streaming=True)
    assert not done["degraded"] and done["reply"] == BODY
    assert [r["model"] for r in requests] == ["main", "main", "spare"]
    assert "reasoning_content" not in seen_spare_messages[-1]


@pytest.mark.asyncio
async def test_plain_tool_call_does_not_add_reasoning_content(desk, monkeypatch):
    seen = []

    async def callback(body):
        assistants = [m for m in body["messages"] if m.get("role") == "assistant" and m.get("tool_calls")]
        if not assistants:
            tc = {
                "index": 0,
                "id": "call_plain_1",
                "type": "function",
                "function": {"name": "get_market_regime_and_gate", "arguments": "{}"},
            }
            return response({"tool_calls": [tc]}, finish="tool_calls")
        seen.extend(assistants)
        return response({"content": BODY}, finish="stop")

    setup(monkeypatch, callback)
    _, done = await ask(desk[0], streaming=True)
    assert not done["degraded"] and done["reply"] == BODY
    assert "reasoning_content" not in seen[-1]


@pytest.mark.asyncio
async def test_safe_step_events_redacts_secret_in_step_complete_reasoning():
    secret = "sk-secret-token-12345"

    async def events():
        yield {
            "kind": "step_complete",
            "content": "结论",
            "reasoning": f"echo {secret} end",
            "tool_calls": [],
        }

    out = [ev async for ev in safe_step_events(events(), secret)]
    assert len(out) == 1
    assert secret not in json.dumps(out[0], ensure_ascii=False)
    assert REDACTED_VALUE in out[0]["reasoning"]
