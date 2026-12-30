"""Exercise all four scheduled paths and read the persisted report and per-pick evidence back."""

import json
from datetime import datetime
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
    core_catalyst="量价与板块共振",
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
        "refinements": [dict(symbol=LEADER, summary="情绪回暖", four_elements=ELEMENTS)],
    }
    fake = AsyncMock(return_value=(json.dumps(payload), 120, 45))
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
    if slot == "POSTMARKET_1730":
        monkeypatch.setattr(daily.sessions, "now_cn", lambda: datetime.fromisoformat(DAY + "T17:30:00+08:00"))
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


def local_schedule(monkeypatch):
    from app.domains.trading_agent import collector_service

    for module in (daily, collector_service):
        monkeypatch.setattr(module, "ensure_intel_baseline_if_empty", Mock())
    monkeypatch.setattr(daily, "record_background_llm_usage", Mock())
    monkeypatch.setattr(
        daily, "get_current_market_gate", lambda _, trade_date: dict(GATE, trade_date=trade_date)
    )
    monkeypatch.setattr(
        daily,
        "get_hotmoney_panoramic_review",
        lambda _, trade_date: dict(trade_date=trade_date, capital_camps=camps(trade_date)),
    )
    monkeypatch.setattr(daily, "_build_dual_engine_sector_spotlight", lambda *_: {})
    monkeypatch.setattr(daily.slot_effects, "current_close", lambda *_: False)
    monkeypatch.setattr(daily, "enrich_postmarket_memories_with_llm", AsyncMock(return_value={}))
    return collector_service


@pytest.mark.asyncio
@pytest.mark.parametrize("hour", [16, 23])
async def test_premarket_replay_uses_only_known_catalysts(db, model, monkeypatch, hour):
    from datetime import datetime, timedelta

    from app.domains.market import sessions

    market(db)
    collector = local_schedule(monkeypatch)
    at = datetime.fromisoformat(DAY).replace(hour=hour, tzinfo=sessions.CN)
    if hour == 23:
        at += timedelta(days=3)
    monkeypatch.setattr(sessions, "now_cn", lambda: at)
    db.executemany(
        """INSERT INTO intel_catalyst_news(news_id,trade_date,pub_time,title,symbols_json,themes_json,created_at)
        VALUES (?,?,?,?,'[]','[]',?)""",
        [
            ("am", DAY, "08:45:00", "早报已知事项", DAY + " 00:45:00"),
            ("pm", DAY, "14:20:00", "下午公告机器人中标重大合同", DAY + " 00:05:01"),
            ("late", DAY, "07:15:00", "迟到公告", DAY + " 00:45:01"),
        ],
    )
    prev = daily.prior_session(DAY)
    db.execute(
        "INSERT INTO intel_lhb_summary(trade_date,symbol,name,net_yi,updated_at) VALUES (?,?,'前市席位',3,?)",
        [prev, LEADER, prev + " 09:00:00"],
    )
    public = []
    for i, title in enumerate(["公开早讯", "公开迟讯"]):
        row = item(i + 40, title=title)
        row.source_tier = "PUBLIC_FEED"
        row.release_utc = datetime.fromisoformat(DAY + "T08:45:00+08:00") + timedelta(seconds=i)
        public.append(row)
    # A replay needs proof of observation at the cutoff, not merely a timestamp on today's feed.
    live = datetime.fromisoformat(DAY + "T08:45:00+08:00")
    feeds = Mock(return_value=(public, {}))
    monkeypatch.setattr(collector, "collect_public_feeds", feeds)
    with monkeypatch.context() as first:
        first.setattr(sessions, "now_cn", lambda: live)
        await collector.collect_multilayer_intel(db, trade_date=DAY, cutoff_cn=live)
    result = await daily.run_scheduled_slot(db, slot_kind="PREMARKET_0845", trade_date=DAY, bypass_lock=True)
    feeds.assert_called_once()
    payload = json.loads(model.await_args.kwargs["messages"][-1]["content"])
    assert payload["slot"]["signal_day"] == prev
    records = db.fetchall_tuples("SELECT title FROM intel_agent_catalysts WHERE run_id=?", [result["run_id"]])
    for text in (str(records), str(payload["catalysts"])):
        assert all(hit in text for hit in ("公开早讯", "前市席位龙虎榜", "早报已知事项"))
        assert all(hit not in text for hit in ("下午公告", "样本龙虎榜", "迟到公告", "公开迟讯"))
    assert not db.fetch_scalar("SELECT COUNT(*) FROM intel_raw_items WHERE title='公开迟讯'")


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [120, 121, 128, 140])
async def test_long_announcement_is_not_a_brief_title(db, model, size):
    headline = ("合法公司中标公告及股东大会决议进展" * 12)[:size]
    event = item(title=headline)
    opts = dict(
        trade_date=DAY,
        raw_items=[event],
        context=dict(slot_kind="PREMARKET_0845", gate=dict(GATE, trade_date=DAY)),
    )
    copies = (headline, headline[:120], headline[:75], " ".join(headline[:100]))
    for i, title in enumerate((*copies, REPORT["brief_title"])):
        model.return_value = (json.dumps(dict(REPORT, brief_title=title)), 11, 5)
        result = await engine.run_hybrid_funnel(db, run_id=f"title-{i}", **opts)
        if title in copies:
            assert result["brief_title"].startswith(DAY) and headline[:12] not in result["brief_title"]
        else:
            assert result["brief_title"] == title


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "title", ["机器人板块走强，半导体承压，盘前情绪分化", "盘前情绪分化，机器人板块走强，半导体承压"]
)
async def test_premarket_stores_synthesis_in_either_order(db, monkeypatch, model, title):
    from datetime import datetime

    from app.domains.market import sessions

    collector = local_schedule(monkeypatch)
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime.fromisoformat(DAY + "T16:00:00+08:00"))
    monkeypatch.setattr(collector, "collect_public_feeds", lambda *_: ([], {}))
    news = ["机器人板块走强", "半导体资金流出"]
    db.executemany(
        """INSERT INTO intel_catalyst_news(news_id,trade_date,pub_time,title,symbols_json,themes_json,created_at)
        VALUES (?,?,'08:05:00',?,'[]','[]',?)""",
        [(str(i), DAY, text, DAY + " 00:06:00") for i, text in enumerate(news)],
    )
    model.return_value = (json.dumps(dict(REPORT, brief_title=title)), 11, 5)
    run = await daily.run_scheduled_slot(db, slot_kind="PREMARKET_0845", trade_date=DAY, bypass_lock=True)
    payload = json.loads(model.await_args.kwargs["messages"][-1]["content"])
    assert {c["title"] for c in payload["catalysts"]} == set(news)
    row = db.fetchone_dict(
        "SELECT title,summary_md,structured_json FROM agent_daily_briefs WHERE brief_id=?", [run["brief_id"]]
    )
    assert row["title"] == json.loads(row["structured_json"])["brief_title"] == title
    assert title in row["summary_md"] and REPORT["market_thesis"] in row["summary_md"]


def test_announcement_dominating_a_title_still_falls_back():
    short = "机器人板块走强"
    long = "机器人板块走强带动核心零部件龙头厂商集体放量"
    for source, title in (
        (short, short),
        (short, "机器人 板块走强！"),
        (short, short + "，速览"),
        (long, long + "，盘前情绪分化，观察主线承接，核对尾盘成交"),
    ):
        assert not synthesis._brief_title(title, [{"title": source}])


@pytest.mark.asyncio
async def test_missing_optional_flow_preserves_offline_close(db, monkeypatch, open_gate):
    from duckdb import CatalogException, IOException

    from app.domains.trading_agent import tool_readers_structure

    market(db)
    local_schedule(monkeypatch)
    monkeypatch.setattr(
        daily, "collect_multilayer_intel", AsyncMock(return_value=([item(symbols=[LEADER])], {}))
    )
    original = db.fetchall_dicts

    def cropped(query, *args, **kwargs):
        if "stock_capital_flow_daily" in query:
            raise CatalogException("stock_capital_flow_daily missing")
        return original(query, *args, **kwargs)

    monkeypatch.setattr(db, "fetchall_dicts", cropped)
    monkeypatch.setattr(daily.sessions, "now_cn", lambda: datetime.fromisoformat(DAY + "T17:30:00+08:00"))
    result = await daily.run_scheduled_slot(
        db, slot_kind="POSTMARKET_1730", trade_date=DAY, offline_only=True, bypass_lock=True
    )
    assert result["brief_id"]
    facts = json.loads(
        db.fetch_scalar(
            "SELECT quant_facts_json FROM intel_agent_picks WHERE run_id=? AND symbol=?",
            [result["run_id"], LEADER],
        )
    )
    evidence = facts["capital_camps"]
    assert evidence["main_flow_missing"] and evidence["main_flow_5d"] == []
    assert evidence["three_day_buy"] and facts["structure"]["chan"]
    with pytest.raises(IOException):
        tool_readers_structure.capital_evidence(
            Mock(fetchall_dicts=Mock(side_effect=IOException("read failed"))), LEADER, DAY, {}
        )


@pytest.mark.asyncio
async def test_auction_replay_rejects_late_freeze_and_uses_previous_close(db, monkeypatch, model):
    from datetime import datetime

    from app.domains.market import sessions

    local_schedule(monkeypatch)
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 12, 4, 18, tzinfo=sessions.CN))
    # Independently attest the same match on both sides of the revision cutoff.
    match = json.dumps({"frozen_match": {"m_price": 10.1, "auc_pct_chg": 1, "auc_vol": 200, "auc_amt": 2000}})
    db.executemany(
        """INSERT INTO auction_ai_score_traces(trace_id,trade_date,symbol,created_at,model_routing_json)
           VALUES (?,?,?,?,?)""",
        [(sym, DAY, sym, DAY + " 01:25:00", match) for sym in ("600410.SH", LEADER)],
    )
    for i, stamp in enumerate(("01:26:00", "01:26:01")):
        sym = ("600410.SH", LEADER)[i]
        db.execute(
            """INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,name,is_frozen,created_at,updated_at,verdict_tier)
            VALUES (?,?,?,'测试',TRUE,?,?,'CORE_MEAT')""",
            [str(i), DAY, sym, DAY + " 01:25:00", DAY + " " + stamp],
        )
        db.execute(
            """INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_vol,auc_amt,auc_pct_chg)
            VALUES (?,?,'测试',10.1,200,2000,1)""",
            [DAY, sym],
        )
    result = await daily.run_scheduled_slot(db, slot_kind="AUCTION_0926", trade_date=DAY, bypass_lock=True)
    slot = json.loads(model.await_args.kwargs["messages"][-1]["content"])["slot"]
    assert slot["cutoff_cn"] == DAY + "T09:26:00+08:00" and slot["gate"][
        "trade_date"
    ] == sessions.prior_session(DAY)
    assert [r["symbol"] for r in result["auction"]["confirmed"]] == ["600410.SH"]
    assert LEADER not in str(slot)
