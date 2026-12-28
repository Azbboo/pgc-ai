"""Use real scheduled writes and an offline gateway for receipt and narrative regressions."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.domains.copilot import llm_gateway
from app.domains.trading_agent import candidate_review, funnel_engine
from app.domains.trading_agent import daily_orchestrator as daily
from app.domains.trading_agent import funnel_synthesis as synthesis
from tests.test_s66b_llm_metering import CHAIN, _patch_http, _patch_perf_counter
from tests.test_s66b_llm_metering import l1_env as l1_env
from tests.test_s66b_picks_and_catalysts import DAY, GATE, RONGJI, _seed_c1_market
from tests.test_s66b_picks_and_catalysts import db as db
from tests.test_s66b_r1_catalysts import story


@pytest.mark.parametrize("case", ["content_filter", "invalid_content", "403", "timeout", "empty", "no_usage"])
async def test_usage_and_model_stay_on_the_same_route(l1_env, monkeypatch, case, caplog):
    caplog.set_level(logging.INFO, logger=daily.logger.name)
    dual = case in {"403", "timeout", "empty"}
    calls = []

    def reply(req):
        calls.append(req.url.host)
        if len(calls) == 2 and case == "timeout":
            raise httpx.ReadTimeout("private-response")
        if len(calls) == 2 and case == "403":
            return httpx.Response(403)
        finish = "content_filter" if case == "content_filter" else "stop"
        content = ["private-response"] if case == "invalid_content" else ""
        if case == "no_usage":
            content = '{"market_thesis":"有效研判"}'
        data = {"choices": [dict(finish_reason=finish, message=dict(content=content))]}
        if len(calls) == 1 and case != "no_usage":
            data["usage"] = {"prompt_tokens": 44, "completion_tokens": 8}
        return httpx.Response(200, json=data)

    monkeypatch.setattr(synthesis, "resolve_llm_route_chain", lambda *a, **kw: CHAIN if dual else CHAIN[:1])
    _patch_http(monkeypatch, reply)
    _patch_perf_counter(monkeypatch, 0.427)
    await daily.run_scheduled_slot(l1_env, slot_kind="AUCTION_0926", trade_date=DAY, bypass_lock=True)
    rows = l1_env.fetchall_dicts("SELECT * FROM ai_usage_events")
    assert len(calls) == 1 + int(dual) and len(rows) == 1
    event = rows[0]
    assert (event["status"], event["model_name"], event["latency_ms"]) == ("OK", "primary-model", 427)
    if case == "no_usage":
        assert event["total_tokens"] == 0 and event["est_cost_cny"] == 0
    else:
        assert (event["prompt_tokens"], event["completion_tokens"]) == (44, 8)
        assert "content_degraded" in caplog.text and "403" not in event["engine_mode"]
        assert event["user_id"] is None and event["credits_charged"] == 0
    assert "private-response" not in caplog.text and llm_gateway.pop_last_llm_usage() == (0, 0)


async def test_empty_auction_cannot_invent_news(l1_env, monkeypatch):
    fake = AsyncMock(
        return_value=(
            json.dumps(
                dict(
                    brief_title="榕基软件宣布百亿订单",
                    market_thesis="市场分化。该公司披露净利润翻倍。",
                    watch_triggers="已签订百亿供货协议",
                )
            ),
            23,
            9,
        )
    )
    monkeypatch.setattr(synthesis, "call_openai_chat_metered", fake)
    await daily.run_scheduled_slot(l1_env, slot_kind="AUCTION_0926", trade_date=DAY, bypass_lock=True)
    stored = str(l1_env.fetchall_tuples("SELECT title,summary_md,structured_json FROM agent_daily_briefs"))
    assert "百亿" not in stored and "翻倍" not in stored and "竞价核验" in stored


@pytest.fixture
def model_case(db, monkeypatch):
    _seed_c1_market(db)
    verdict = SimpleNamespace(gate_passed=True, allow_new_buy=True, objective_score=100, veto_reasons=[])
    monkeypatch.setattr(candidate_review, "evaluate_unified_stock", lambda *a, **kw: verdict)
    monkeypatch.setattr(candidate_review, "get_stock_intel_dossier", lambda *a, **kw: {})
    monkeypatch.setattr(funnel_engine, "get_current_market_gate", lambda *a, **kw: GATE)
    monkeypatch.setattr(synthesis, "resolve_llm_route_chain", lambda *a, **kw: CHAIN[:1])
    monkeypatch.setattr(synthesis, "should_degrade_llm_for_budget", lambda *a, **kw: (False, ""))
    rec = story("榕基软件中标重大合同", symbols=[RONGJI])
    rec.materiality_passed = True

    async def fake(**kwargs):
        payload = json.loads(kwargs["messages"][-1]["content"])
        ev = next(row for row in payload["picks"] if row["symbol"] == RONGJI)["approved_evidence"]
        kwargs["usage_out"].update(
            provider_usage=True, provider_prompt_tokens=27, provider_completion_tokens=13, model="m"
        )
        proposal = dict(
            symbol=RONGJI,
            catalyst_id=ev["catalyst_id"],
            evidence_item_ids=ev["evidence_item_ids"],
            summary="榕基软件受铜加工扩产研报提振",
            extra_risk="公告大幅减持并被立案",
            four_elements=dict(
                core_catalyst="成交放量",
                structure_entry="回踩确认",
                capital_verify="公告签订百亿供货协议",
                fatal_counterpoint="已披露减持计划",
            ),
        )
        return (
            json.dumps(
                dict(
                    brief_title="榕基软件签署百亿供货协议",
                    market_thesis="榕基软件走强。该公司公告中标百亿项目。",
                    sector_playbook="榕基软件获铜加工研报上调目标价",
                    watch_triggers="观察主线回流",
                    refinements=[proposal],
                )
            ),
            27,
            13,
        )

    model = AsyncMock(side_effect=fake)
    monkeypatch.setattr(synthesis, "call_openai_chat_metered", model)
    return db, rec, model


@pytest.mark.parametrize("approved", [True, False])
async def test_no_unverified_prose_in_any_field_or_persisted_copy(model_case, approved):
    db, article, model = model_case
    result = await funnel_engine.run_hybrid_funnel(
        db, run_id="r", trade_date=DAY, raw_items=[article] if approved else [], camps={}
    )
    pick = next(p for p in result["picks"] if p["symbol"] == RONGJI)
    stored = db.fetchone_dict(
        "SELECT conviction_summary,risk_counterpoints_json,quant_facts_json FROM intel_agent_picks WHERE symbol=?",
        [RONGJI],
    )
    for text in (
        str(pick),
        result["brief_title"],
        str(result["report"]),
        result["brief_summary"],
        str(stored),
    ):
        assert not any(claim in text for claim in ("减持", "百亿", "立案", "铜加工"))
    assert result["report"].get("watch_triggers") == "观察主线回流"
    assert model.await_count == 1


async def test_intraday_alert_reuses_checked_summary(model_case, monkeypatch):
    db, article, model = model_case
    monkeypatch.setattr(
        daily, "collect_multilayer_intel", AsyncMock(return_value=([article], {"materiality_passed": 1}))
    )
    monkeypatch.setattr(daily, "ensure_intel_baseline_if_empty", Mock())
    monkeypatch.setattr(daily, "get_current_market_gate", lambda *a, **kw: dict(GATE, trade_date=DAY))
    monkeypatch.setattr(daily, "_build_dual_engine_sector_spotlight", lambda *_: {})
    monkeypatch.setattr(daily.slot_effects, "during_session", lambda *_: True)
    alert = Mock()
    monkeypatch.setattr(daily, "emit_intraday_sentinel_alert", alert)
    await daily.run_scheduled_slot(db, slot_kind="INTRADAY_ALERT", trade_date=DAY, bypass_lock=True)
    assert alert.call_count == 1 and model.await_count == 1
    assert "铜加工" not in str(alert.call_args)
    assert alert.call_args.args[3] == db.fetch_scalar(
        "SELECT conviction_summary FROM intel_agent_picks WHERE symbol=?", [RONGJI]
    )


@pytest.mark.parametrize("fail_site", ["_record_diag", "_build_pick_guards"])
async def test_after_response_failure_preserves_receipt_without_retry(model_case, monkeypatch, fail_site):
    db, article, model = model_case
    original = getattr(synthesis, fail_site)
    calls = []

    def transient(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise TypeError("diagnostic")
        return original(*args, **kwargs)

    monkeypatch.setattr(synthesis, fail_site, transient)
    diag = []
    await funnel_engine.run_hybrid_funnel(
        db, run_id="test", trade_date=DAY, raw_items=[article], camps={}, on_llm_done=diag.append
    )
    assert model.await_count == 1 and len(diag) == 1
    assert (diag[0]["prompt_tokens"], diag[0]["completion_tokens"], diag[0]["model_name"]) == (27, 13, "m")
    assert diag[0]["latency_ms"] is not None
