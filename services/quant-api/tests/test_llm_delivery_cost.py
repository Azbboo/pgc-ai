"""Real request handlers and usage records with isolated HTTP transport."""

from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.domains.copilot import delivery, metering
from app.domains.copilot.metering_policy import extract_usage_from_response
from app.domains.trading_agent import advisor_v2_stream, runtime
from app.engines.call_auction.dual_scorer import score_candidates_dual_async
from tests.advisor_v2_support import BODY, ask, setup
from tests.test_llm_protocols import gemini, stream_response
from tests.test_multi_model_hub import HUB, profile
from tests.test_multi_model_hub import hub as hub
from tests.test_research_jobs import OWNER, STOCK
from tests.test_research_jobs import desk as desk

DAY = "2025-06-05"
USAGE = """SELECT model_name, prompt_tokens, completion_tokens, total_tokens, credits_charged,
                  est_cost_cny FROM ai_usage_events ORDER BY model_name"""


def bind(client, *profiles, **scenes):
    order = [p["id"] for p in profiles[1:]]
    assert client.put(
        HUB, json=dict(expected_version=0, profiles=profiles, scene_bindings=scenes, fallback_order=order)
    ).is_success


@pytest.mark.parametrize("streaming", [False, True])
async def test_gemini_thought_tokens_count_once_in_usage_and_budget(hub, desk, monkeypatch, streaming):
    client, db, cfg = hub
    bind(client, profile("gg", protocol="gemini", model="gemini-demo"))
    data = gemini([{"text": BODY}])
    usage = data["usageMetadata"] = dict(promptTokenCount=100, candidatesTokenCount=20, thoughtsTokenCount=80)
    assert extract_usage_from_response(data) == (100, 100, 200)
    usage["totalTokenCount"] = 200
    assert extract_usage_from_response(data) == (100, 100, 200)

    async def reply(body):
        return stream_response([data]) if streaming else httpx.Response(200, json=data)

    setup(monkeypatch, reply)
    spend = Mock()
    monkeypatch.setattr(desk[1], "record_ai_budget_spend", spend)
    monkeypatch.setattr(runtime, "finalize_ai_usage", metering.finalize_ai_usage)
    _, done = await ask(db, settings=cfg, streaming=streaming, model_profile_id="gg")
    assert done["llm_used"]
    assert db.fetchall_tuples(USAGE) == [("gemini-demo", 100, 100, 200, 0, pytest.approx(0.001))]
    assert spend.call_args.kwargs == {"cost_cny": pytest.approx(0.001), "total_tokens": 200}


@pytest.mark.parametrize("streaming", [False, True])
async def test_debate_leg_backup_keeps_judge_and_settles_only_once(hub, desk, monkeypatch, streaming):
    client, db, cfg = hub
    bind(
        client,
        profile("main", protocol="anthropic", model="claude-demo"),
        profile("backup", model="gpt-4o-mini-demo"),
        reasoning="main",
    )

    async def respond(body):
        if body["model"] == "gpt-4o-mini-demo":
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": BODY}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                },
            )
        if "主攻多头派" in body["system"]:
            return httpx.Response(503)
        usage = {"input_tokens": 5, "output_tokens": 2}
        block = {"type": "text", "text": BODY}
        if body.get("stream"):
            return stream_response(
                [
                    {"type": "message_start", "message": {"usage": usage}},
                    {"type": "content_block_start", "content_block": block},
                    {"type": "message_stop"},
                ]
            )
        return httpx.Response(200, json={"content": [block], "usage": usage, "stop_reason": "end_turn"})

    requests, _ = setup(monkeypatch, respond)
    monkeypatch.setattr(runtime, "finalize_ai_usage", metering.finalize_ai_usage)
    spend = Mock()
    monkeypatch.setattr(desk[1], "record_ai_budget_spend", spend)
    receipt = metering.AiCreditReservation(
        OWNER, OWNER, "free", "trading_advisor", "", 3, True, True, False, deferred=True
    )
    monkeypatch.setattr(metering, "get_active_ai_reservation", lambda: receipt)
    events, done = await ask(
        db, settings=cfg, deep_consult=True, streaming=streaming, model_profile_id="main"
    )
    assert len(requests) == 4 and len(done["debate_views"]) == 2
    assert done["llm_used"] and done["engine_mode"] == "大模型交易参谋"
    for packet in (dict(events)["meta"], done):
        assert packet["model_used"] == "claude-demo" and packet["profile_id"] == "main"
        assert packet["fallback_used"] and packet["fallback_reason_cn"]
        assert packet["fallback_from_label"] == "样本main"
        assert "样本backup" in packet["fallback_notice"]
    assert not db.fetchall_tuples(USAGE)
    delivery.finish([(receipt, db, cfg)], True)
    delivery.finish([(receipt, db, cfg)], True)
    assert db.fetchall_tuples(USAGE) == [
        ("claude-demo", 10, 4, 14, 3, pytest.approx(0.00066)),
        ("gpt-4o-mini-demo", 100, 20, 120, 0, pytest.approx(0.000198)),
    ]
    assert spend.call_count == 1
    assert spend.call_args.kwargs == {"cost_cny": pytest.approx(0.000858), "total_tokens": 134}


@pytest.mark.parametrize("samples", [1, 2])
async def test_auction_native_channels_bill_their_actual_models(hub, monkeypatch, samples):
    client, db, cfg = hub
    bind(
        client,
        profile("gg", protocol="gemini", model="gemini-demo"),
        profile("cc", protocol="anthropic", model="claude-demo"),
        brief="gg",
        reasoning="cc",
    )

    async def respond(body):
        if "contents" in body:
            data = gemini([{"text": '{"pro_score":70}'}])
            data["usageMetadata"] = dict(promptTokenCount=100, candidatesTokenCount=10)
            return httpx.Response(200, json=data)
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": '{"k3_risk":22,"veto":false}'}],
                "usage": {"input_tokens": 100, "output_tokens": 10},
            },
        )

    requests, _ = setup(monkeypatch, respond)
    await score_candidates_dual_async(
        db, [{"symbol": STOCK}], trade_date=DAY, market_ctx={}, samples=samples, settings=cfg
    )
    assert len(requests) == 2 * samples
    rows = db.fetchall_tuples(USAGE)
    assert rows == [
        (name, 100 * samples, 10 * samples, 110 * samples, 0, pytest.approx(price * samples))
        for name, price in [("claude-demo", 0.0033), ("gemini-demo", 0.00028)]
    ]
    assert sum(row[-1] for row in rows) == pytest.approx(0.00358 * samples)


@pytest.mark.parametrize("protocol", ["gemini", "anthropic"])
@pytest.mark.parametrize("streaming", [True, False])
async def test_truncated_tool_call_never_runs_or_retries(hub, monkeypatch, protocol, streaming):
    client, db, cfg = hub
    bind(client, profile("main", protocol=protocol), profile("backup"))
    fn = "get_market_regime_and_gate"
    reader = AsyncMock(return_value={"gate": "test"})
    monkeypatch.setattr(advisor_v2_stream, "read_tool", reader)

    async def reply(body):
        if protocol == "gemini":
            data = gemini([{"text": BODY}, {"functionCall": {"name": fn, "args": {}}}], "MAX_TOKENS")
            return stream_response([data]) if streaming else httpx.Response(200, json=data)
        block = {"type": "tool_use", "name": fn, "input": {}, "id": "one"}
        if streaming:
            return stream_response(
                [
                    {"type": "content_block_start", "content_block": block},
                    {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}},
                    {"type": "message_stop"},
                ]
            )
        return httpx.Response(200, json={"content": [block], "stop_reason": "max_tokens"})

    requests, _ = setup(monkeypatch, reply)
    events, done = await ask(db, settings=cfg, streaming=streaming, model_profile_id="main")
    assert len(requests) == 1 and not done["llm_used"] and done["degraded"]
    assert "tool_call" not in dict(events)
    reader.assert_not_called()


@pytest.mark.parametrize(
    "path,body", [("daily-review?trade_date=" + DAY, None), ("sentinel-brief", {"event_text": "核对异动"})]
)
def test_brief_endpoint_reports_all_fallback_fields(hub, monkeypatch, path, body):
    client, _, _ = hub
    bind(client, profile("main"), profile("spare"), fast="main", brief="main")

    async def respond(payload):
        if payload["model"] == "internal-main":
            return httpx.Response(503)
        return httpx.Response(200, json={"choices": [{"message": {"content": BODY}}]})

    requests, _ = setup(monkeypatch, respond)
    res = client.post("/api/v1/agents/" + path, json=body)
    assert res.is_success and [r["model"] for r in requests] == ["internal-main", "internal-spare"]
    data = res.json()
    assert data["llm_used"] and data["engine_mode"] == "大模型"
    assert (data["model_used"], data["profile_id"], data["model_label"]) == (
        "internal-spare",
        "spare",
        "样本spare",
    )
    assert data["fallback_used"] and data["fallback_from_label"] == "样本main"
    assert data["fallback_reason_cn"] in data["fallback_notice"] and "样本spare" in data["fallback_notice"]
