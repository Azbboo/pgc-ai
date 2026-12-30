"""One issuer, one event, one verified measurement in both public model projections."""

import json
from unittest.mock import Mock

import httpx
import pytest

from app.domains.copilot import metering
from app.domains.trading_agent import daily_orchestrator as daily
from app.domains.trading_agent import funnel_synthesis as synthesis
from tests.test_s66b_llm_metering import CHAIN, _patch_http
from tests.test_s66d_grounding import AT, DAY, FACTS, SYM, ai, data, events, reply, store

BAD = [
    ("未回购股份", "公司已回购"),
    ("控股股东增持股份", "公司已增持"),
    ("实控人增持", "已增持"),
    ("高管增持公司股份", "公司已增持"),
    ("拟回购", "公司已回购"),
    ("终止回购计划", "公司已回购"),
    ("取消回购", "公司已回购"),
    ("中标项目预算5亿元", "中标5亿元"),
    ("中标300万美元", "中标300万"),
    ("中标300万美元", "中标300万元"),
    ("中标项目5亿元", "中标采购项目5亿元"),
    ("", "主力净流入0.60亿美元"),
    ("", "公司净利润创历史新高"),
    ("", "明日开盘立即买入"),
    ("", "直接买入"),
    ("", "明日满仓"),
    ("", "政策利好"),
    ("", "政策扶持"),
    ("", "重大利好"),
    ("", "数据日期2026-12-30，主线分歧"),
    ("", "数据日期2026-12-29，5亿元"),
]


def brief(m, text):
    pick = dict(
        symbol=SYM,
        name=FACTS["name"],
        grade="A",
        catalyst_id="c",
        quant_facts=dict(FACTS, has_catalyst_resonance=True),
    )
    cats = [
        dict(catalyst_id="c", evidence_item_ids=["receipt"], candidate_symbols=[SYM], catalyst_scope="ENTITY")
    ]
    ref = dict(symbol=SYM, summary=text, catalyst_id="c", evidence_item_ids=["receipt"])
    synthesis._apply_report(None, [pick], cats, json.dumps({"refinements": [ref]}), {}, {}, frozen=m)
    return pick.get("conviction_summary")


def claims(origin, text):
    m = data(events(origin) if origin else {})
    m["trade_date"] = "2026-12-29"
    opts = dict(catalyst_grade="HARD_EVENT", evidence_ids=["receipt"]) if origin else {}
    return m, reply(verdict_reason=text, **opts)


@pytest.mark.parametrize("origin,text", BAD)
def test_reject_wrong_actor_status_property_currency_command_and_date(origin, text):
    m, answer = claims(origin, text)
    assert not brief(m, text)
    with pytest.raises(ValueError):
        ai.validate(answer, m)


@pytest.mark.parametrize(
    "origin,text",
    [
        ("中标项目5亿元", "中标5亿元"),
        ("中标300万美元", "中标300万美元"),
        ("", "数据日期2026-12-29，主线分歧"),
        ("", "尾盘承接有所改善，次日留意分歧后的换手"),
        ("", "主力净流入0.60亿元"),
    ],
)
def test_provable_or_natural_commentary(origin, text):
    m, answer = claims(origin, text)
    assert brief(m, text) == text
    assert ai.validate(answer, m)["rows"][0]["final_tier"] == "A"


def test_date_on_sections_and_summary():
    m = data() | dict(trade_date="2026-12-29")
    for text, valid in (
        ("数据日期2026-12-29，主线分歧", True),
        ("数据日期2026-12-30，主线分歧", False),
        ("数据日期2026-12-29，9亿元", False),
    ):
        res = synthesis._apply_report(None, [], [], json.dumps({"market_thesis": text}), {}, {}, frozen=m)
        assert bool(res) == valid
        batch = json.loads(reply())
        batch["market_mainline_summary"] = text
        if valid:
            assert ai.validate(json.dumps(batch), m)
        else:
            with pytest.raises(ValueError):
                ai.validate(json.dumps(batch), m)
    out = synthesis._apply_report(None, [], [], json.dumps({"market_thesis": "主线分歧"}), {}, {}, frozen=m)
    assert "2026-12-29" in out[1]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode,total,cost", [("both", 25, 35), ("timeout", 15, 15), ("total", 52, 0), ("none", 0, 0)]
)
async def test_paid_legs_are_aggregated_once(monkeypatch, mode, total, cost):
    routes = []

    def respond(request):
        routes.append(request.url.host)
        payload = {"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]}
        if len(routes) == 1:
            if mode != "none":
                payload["usage"] = (
                    {"total_tokens": 52} if mode == "total" else {"prompt_tokens": 10, "completion_tokens": 5}
                )
        else:
            if mode == "timeout":
                raise httpx.ReadTimeout("offline")
            if mode == "both":
                payload["usage"] = {"prompt_tokens": 6, "completion_tokens": 4}
            payload["choices"][0]["message"]["content"] = reply()
        return httpx.Response(200, json=payload)

    _patch_http(monkeypatch, respond)
    ledger, rt, receipt = Mock(), Mock(), Mock()
    monkeypatch.setattr(ai, "resolve_llm_route_chain", lambda *a, **kw: CHAIN)
    monkeypatch.setattr(metering, "should_degrade_llm_for_budget", lambda *a, **kw: (False, ""))
    monkeypatch.setattr(metering, "get_ai_metering_policy", lambda *_: {})
    monkeypatch.setattr(metering, "get_redis_runtime", lambda *_: rt)
    monkeypatch.setattr(metering, "record_ai_usage_event", ledger)
    monkeypatch.setattr(
        metering, "estimate_cost_cny", lambda name, p, c, policy: (p + c) * (1 if name == CHAIN[0][1] else 2)
    )
    monkeypatch.setattr(store, "mark_call", Mock())
    monkeypatch.setattr(store, "receipt", receipt)
    row = dict(
        kind="AUTO",
        run_id="run",
        trade_date=DAY,
        status="RUNNING",
        published_at=None,
        cutoff_at=AT,
        policy_json="{}",
        degrade_label="",
        usage_summary_json="{}",
        call_started_at=None,
    )
    await ai.judge(None, row, data(), None)
    assert routes == ["primary.invalid", "backup.invalid"]
    assert ledger.call_count == 1
    event = ledger.call_args.kwargs
    assert (event["total_tokens"], event["est_cost_cny"]) == (total, cost)
    assert rt.record_ai_budget_spend.call_count == int(total > 0)
    diag = receipt.call_args.args[-1]
    assert diag["metering_status"] == "RECORDED" and len(diag["attempts"]) == 2
    assert diag["attempts"][0].get("content_accepted") is False
    assert sum(x.get("total_tokens") or 0 for x in diag["usage_legs"]) == total
    assert bool(diag["content_accepted"]) == (mode != "timeout")
    daily._record_brief_llm_usage(None, diag)
    assert ledger.call_count == 2 and ledger.call_args.kwargs["est_cost_cny"] == cost
    assert diag["metering_status"] == "RECORDED"
    monkeypatch.setattr(daily, "record_background_llm_usage", Mock(side_effect=RuntimeError))
    daily._record_brief_llm_usage(None, diag)
    assert diag["metering_status"] == "UNKNOWN"
