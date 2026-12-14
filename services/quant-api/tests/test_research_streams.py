"""An interrupted answer cannot be billed or copied into a completed rules report."""

import json

import httpx
import pytest

from app.domains.copilot import llm_gateway
from app.domains.trading_agent import advisor_stream, runtime
from app.services import agent_service
from tests.test_research_jobs import OWNER, STOCK
from tests.test_research_jobs import desk as desk

PART = 'data: {"choices":[{"delta":{"content":"未经核验的片段"}}]}\n\n'
DONE = "data: [DONE]\n\n"
CUT = 'data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n\n'
FINAL = CUT.replace("length", "stop")
ROUTE = ("https://fixture.invalid", "unit", "unused")


def local(monkeypatch, body):
    original = httpx.AsyncClient
    calls = []

    def reply(_request):
        calls.append(True)
        return httpx.Response(200, text=body)

    def client(**_kwargs):
        return original(transport=httpx.MockTransport(reply))

    monkeypatch.setattr(llm_gateway.httpx, "AsyncClient", client)
    monkeypatch.setattr(llm_gateway, "is_current_request_llm_allowed", lambda: True)
    return calls


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tail", ["", CUT + DONE, 'data: {"error":{ "message":"断开" }}\n\n' + DONE, "data: {\n\n" + DONE]
)
async def test_incomplete_replies_do_not_trigger_a_second_route_after_emitting(monkeypatch, tail):
    calls = local(monkeypatch, PART + tail)
    usage = {}
    chunks = [
        v
        async for v in llm_gateway.stream_openai_chat_metered(
            base_url=ROUTE[0],
            model=ROUTE[1],
            api_key=ROUTE[2],
            messages=[],
            usage_out=usage,
            fallback_routes=[(ROUTE[0], "unused-2", "unused")],
        )
    ]
    assert chunks == ["未经核验的片段"] and len(calls) == 1 and usage["incomplete"] and not usage["used_llm"]
    async with httpx.AsyncClient() as client:
        packets = [
            x async for x in advisor_stream._stream_llm_step(client, url=ROUTE[0], headers={}, payload={})
        ]
    assert packets[-1] == {"kind": "incomplete"}
    assert not any(p["kind"] == "step_complete" for p in packets)


@pytest.mark.asyncio
@pytest.mark.parametrize("tail", [DONE, FINAL, FINAL + DONE])
async def test_complete_replies_recognize_terminal_frames(monkeypatch, tail):
    local(monkeypatch, PART + tail)
    usage = {}
    chunks = [
        v
        async for v in llm_gateway.stream_openai_chat_metered(
            base_url=ROUTE[0],
            model=ROUTE[1],
            api_key=ROUTE[2],
            messages=[],
            usage_out=usage,
        )
    ]
    assert chunks and usage["used_llm"] and not usage["incomplete"]


@pytest.mark.asyncio
async def test_diagnosis_resets_before_recording_a_fallback(monkeypatch, desk):
    db, _, _, _ = desk
    local(monkeypatch, PART)
    history = []
    monkeypatch.setattr(agent_service, "resolve_llm_route_chain", lambda *_a, **_k: [ROUTE])
    monkeypatch.setattr(agent_service, "_save_agent_pair", lambda *args: history.append(args[-1]))
    monkeypatch.setattr(
        agent_service,
        "_build_stock_grounding_context",
        lambda *_: {"basis": "样本日线", "symbol": STOCK, "name": "甲"},
    )
    monkeypatch.setattr(agent_service, "build_unified_stock_diagnosis", lambda *_a, **_k: ("规则", "问题"))
    monkeypatch.setattr(agent_service, "_quant_diagnose_fallback", lambda *_: "行情待核对")
    frames = [s async for s in agent_service.stream_stock_analyst(db, OWNER, STOCK, "核对")]
    assert frames[-1] == DONE
    values = [json.loads(s.split("data: ", 1)[1]) for s in frames[:-1]]
    assert any("replace" in v for v in values)
    assert values[-1]["meta"]["engine_mode"] == "量化规则视图"
    assert history == ["数据范围 · 样本日线\n行情待核对"]


@pytest.mark.asyncio
async def test_advisor_replaces_truncated_stream_without_charging_for_model(monkeypatch, desk):
    db, _, _, _ = desk
    local(monkeypatch, PART + CUT + DONE)
    metered = []
    monkeypatch.setattr(runtime, "resolve_llm_for_tier", lambda *_a, **_k: ROUTE)
    monkeypatch.setattr(runtime, "is_current_request_llm_allowed", lambda: True)
    monkeypatch.setattr(runtime, "finalize_ai_usage", lambda _db, **fields: metered.append(fields))
    frames = [s async for s in runtime.stream_trading_advisor_chat(db, user_id=OWNER, message="看一下市场")]
    assert any(s.startswith("event: reset") for s in frames)
    last = json.loads(frames[-1].split("data: ", 1)[1])
    assert last["replaced"] and last["engine_mode"] == "量化规则视图"
    assert last["reply"] and "未经核验的片段" not in last["reply"]
    assert (
        db.fetch_scalar("SELECT brief_summary FROM agent_runs WHERE run_id=?", [last["run_id"]])
        == last["reply"][:1900]
    )
    assert len(metered) == 1 and not metered[0]["llm_used"]
