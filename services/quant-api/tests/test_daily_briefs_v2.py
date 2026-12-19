"""Exercise all four scheduled paths and read the persisted report and per-pick evidence back."""

import json
from unittest.mock import AsyncMock, Mock

import pytest

from app.domains.trading_agent import (
    daily_orchestrator as daily,
)
from app.domains.trading_agent import (
    funnel_engine as engine,
)
from app.domains.trading_agent import (
    funnel_synthesis as synthesis,
)
from app.domains.trading_agent.advisor_v2_actions import FENCE
from app.domains.trading_agent.brief_synthesizer import SLOTS
from tests.test_agent_market_resonance import DAY, GATE, LEADER, item, market
from tests.test_agent_market_resonance import db as db
from tests.test_agent_market_resonance import open_gate as open_gate

REPORT = dict(
    brief_title="主线共振与分歧",
    market_thesis="题材出现分歧",
    sector_playbook="观察机器人板块回流",
    watch_triggers="若缩量回踩则核验承接",
)
ELEMENTS = dict(
    core_catalyst="中标与板块共振",
    structure_entry="低点上抬",
    capital_verify="机构买入",
    fatal_counterpoint="若跌破前低则失效",
)
CHAIN = [("https://fixture.invalid", name, "fixture") for name in ("primary", "spare")]


@pytest.fixture()
def model(monkeypatch, open_gate):
    monkeypatch.setattr(engine, "_optional_llm_refine_picks", synthesis._optional_llm_refine_picks)
    monkeypatch.setattr(synthesis, "resolve_llm_route_chain", lambda *a, **kw: CHAIN)
    monkeypatch.setattr(synthesis, "should_degrade_llm_for_budget", lambda *a, **kw: (False, ""))
    payload = {
        **REPORT,
        "refinements": [dict(symbol=LEADER, grade="S", summary="情绪回暖", four_elements=ELEMENTS)],
    }
    fake = AsyncMock(return_value=(FENCE + "json\n" + json.dumps(payload) + "\n" + FENCE, 120, 45))
    monkeypatch.setattr(synthesis, "call_openai_chat_metered", fake)
    return fake


def camps(day):
    evidence = dict(symbol=LEADER, name="样本龙头", days_count=3, evidence="连续三日净买")
    return dict(
        data_date=day,
        has_lhb_data=True,
        stock_net_wan={LEADER: {"INST": 2200}},
        camps=[dict(camp_label="真机构", net_yi=0.22)],
        multi_day_accumulations=[evidence],
        resonance_locks=[dict(evidence, evidence="机构与游资锁仓")],
        capital_traps=[],
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("slot", SLOTS)
async def test_scheduled_reports_persist_model_text_and_slot_evidence(monkeypatch, db, model, slot):
    market(db)
    db.execute(
        "INSERT INTO daily_auction_tick_features(trade_date,symbol,tail_pattern,tick_count) VALUES (?,?,'SEVERE_DUMP',9)",
        [DAY, LEADER],
    )
    event = item(symbols=[LEADER])
    event.materiality_passed = True
    collector = AsyncMock(return_value=([event, item(2, title="无效噪音")], {"materiality_passed": 1}))
    monkeypatch.setattr(daily, "collect_multilayer_intel", collector)
    monkeypatch.setattr(daily, "ensure_intel_baseline_if_empty", Mock())
    monkeypatch.setattr(daily, "record_background_llm_usage", Mock())
    monkeypatch.setattr(
        daily, "get_current_market_gate", lambda _, trade_date: dict(GATE, trade_date=trade_date)
    )
    monkeypatch.setattr(
        daily,
        "evaluate_auction_verdicts",
        lambda *a, **kw: dict(recorded=True, confirmed=[], aborted=[LEADER], source="frozen_0925_matrix"),
    )
    monkeypatch.setattr(
        daily,
        "get_hotmoney_panoramic_review",
        lambda _, trade_date: dict(trade_date=trade_date, capital_camps=camps(trade_date)),
    )
    monkeypatch.setattr(
        daily, "_build_dual_engine_sector_spotlight", lambda *_: dict(focus_top5=[dict(sector_name="机器人")])
    )
    monkeypatch.setattr(daily, "enrich_postmarket_memories_with_llm", AsyncMock(return_value={}))
    monkeypatch.setattr(daily.slot_effects, "current_close", lambda *_: False)
    monkeypatch.setattr(daily.slot_effects, "during_session", lambda *_: False)
    result = await daily.run_scheduled_slot(db, slot_kind=slot, trade_date=DAY, bypass_lock=True)
    row = db.fetchone_dict(
        "SELECT title,summary_md,structured_json FROM agent_daily_briefs WHERE brief_id=?",
        [result["brief_id"]],
    )
    report = json.loads(row["structured_json"])
    assert not report["degraded"] and row["title"] == REPORT["brief_title"]
    for field, value in REPORT.items():
        assert report[field] == value and value in row["summary_md"]
    model.assert_awaited_once()
    opts = model.await_args.kwargs
    assert opts["timeout"].as_dict() == dict(connect=10, read=60, write=15, pool=10)
    assert opts["fallback_routes"] == CHAIN[1:]
    context = json.loads(opts["messages"][-1]["content"])["slot"]
    assert context["slot_kind"] == slot
    if slot == "AUCTION_0926":
        assert report["auction_tail"] and report["auction"]["aborted"] == [LEADER]
        assert "竞价尾段" in row["summary_md"]
        collector.assert_not_awaited()
        return
    assert collector.await_args.kwargs["include_personal_clips"] is False
    assert report["structure_signals"][0]["chan"] and report["structure_signals"][0]["dna"]
    if slot == "INTRADAY_ALERT":
        assert report["events"] == [event.title]
    else:
        assert report["capital_camps_summary"]["multi_day_accumulations"][0]["days_count"] == 3
        assert "机构与游资锁仓" in row["summary_md"] and "机器人" in row["summary_md"]
        assert report["signal_day"] == (daily.prior_session(DAY) if slot == "PREMARKET_0845" else DAY)
    if slot == "POSTMARKET_1730":
        pick = db.fetchone_dict(
            "SELECT grade,quant_facts_json FROM intel_agent_picks WHERE run_id=? AND symbol=?",
            [result["run_id"], LEADER],
        )
        facts = json.loads(pick["quant_facts_json"])
        assert facts["has_hard_veto"] and pick["grade"] == "AVOID"
        assert facts["capital_camps"]["three_day_buy"] and facts["auction_tail"]["hard_block"]
        assert facts["structure"]["chan"] and all(facts["four_elements"].values())
        assert facts["four_elements"] != ELEMENTS


@pytest.mark.asyncio
async def test_model_elements_persist_and_offline_headline_is_synthesized(db, model):
    market(db)
    event = item(symbols=[LEADER])
    opts = dict(raw_items=[event], trade_date=DAY, camps=camps(DAY))
    await engine.run_hybrid_funnel(db, run_id="ok", **opts)
    raw = db.fetch_scalar(
        "SELECT quant_facts_json FROM intel_agent_picks WHERE run_id='ok' AND symbol=?", [LEADER]
    )
    assert json.loads(raw)["four_elements"] == ELEMENTS
    off = await engine.run_hybrid_funnel(
        db, run_id="off", context=dict(slot_kind="POSTMARKET_1730", offline_only=True), **opts
    )
    assert event.title not in off["brief_title"] and "盘后复盘" in off["brief_title"]
    assert all(set(p["quant_facts"]["four_elements"]) == set(ELEMENTS) for p in off["picks"])
    model.assert_awaited_once()


def test_cut_off_report_keeps_only_complete_fields():
    raw = FENCE + 'json\n{"market_thesis":"完整判断","refinements":[{"symbol":"截断'
    assert synthesis.parse_report(raw) == {"market_thesis": "完整判断"}
    assert synthesis.parse_report("没有可核验对象") == {}
