"""The model, chart events and delivery should agree for one bounded request."""

import asyncio
import json
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.domains.market import kline_service, sessions
from app.domains.market.chan_service import get_chan_overlay
from app.domains.trading_agent import advisor_v2_stream as stream
from app.domains.trading_agent import runtime, tool_readers, tool_readers_structure
from app.services.agent_service import stream_stock_analyst
from tests.advisor_v2_support import BODY, DAY, LEADER, OWNER, ask, response, setup, suspension_sample
from tests.test_chan_overlay_causal import waves
from tests.test_research_jobs import desk as desk


@pytest.fixture
def market(desk, monkeypatch):
    db = desk[0]
    monkeypatch.setattr(kline_service, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: False))
    monkeypatch.setattr(tool_readers, "fetch_stock_risk_and_fundamentals", lambda *args: {})
    suspension_sample(db)
    db.executemany(
        "INSERT INTO kline_cache VALUES (?, 'day', ?, ?, ?, ?, ?, 10, 1, 100, 1)",
        [(LEADER, d, b["open"], b["high"], b["low"], b["close"])
         for d, b in zip(sessions.recent_sessions(DAY, 240), waves(), strict=False)],
    )
    return db


def prompt_structure(body):
    text = body["messages"][-1]["content"]
    return json.loads(text.split("锁定个股：")[1].split("\n")[0])["structure"]


@pytest.mark.asyncio
@pytest.mark.parametrize("diagnose", [False, True])
async def test_prompt_and_both_streams_share_single_verified_chart(market, monkeypatch, diagnose):
    expected = get_chan_overlay(market, LEADER)
    read = Mock(wraps=get_chan_overlay)
    monkeypatch.setattr(runtime, "get_chan_overlay", read)

    async def callback(body):
        return response({"content": prompt_structure(body)["chan"]["overlay_summary_cn"] + BODY})

    requests, meter = setup(monkeypatch, callback)
    if diagnose:
        frames = [json.loads(frame[6:]) async for frame in stream_stock_analyst(
            market, OWNER, LEADER, "中枢在哪里", lens="trend_chan") if "[DONE]" not in frame]
        event = next(f["chart_anchors"] for f in frames if "chart_anchors" in f)
        done = next(f["done"] for f in frames if "done" in f)
    else:
        events, done = await ask(market, symbol=LEADER, question="看一下中枢", lens="balanced")
        event = dict(events)["chart_anchors"]
    read.assert_called_once_with(market, LEADER, "day", "1y", "qfq")
    structure = prompt_structure(requests[0])
    assert structure["strategy_chan"]["pivot"] == [10.0, 11.74]
    chan = structure["chan"]
    assert "pivot" not in chan and "signal" not in chan
    assert done["reply"].startswith(expected.summary_cn)
    assert chan["overlay_summary_cn"] == expected.summary_cn == done["chan_meta"]["summary_cn"]
    assert done["chart_anchors"] == event["chart_anchors"] == expected.model_dump()["anchors"]
    pivot = next(a for a in done["chart_anchors"] if a["kind"] == "pivot")
    assert [chan["latest_pivot"][k] for k in ("zd", "zg")] == [pivot["price_low"], pivot["price_high"]]
    meter.assert_called_once()


@pytest.mark.asyncio
async def test_last_matching_tool_supplies_model_and_chart(market, monkeypatch):
    async def callback(body):
        if body["messages"][-1]["role"] == "tool":
            return response({"content": BODY})
        calls = [
            dict(index=i, id=str(i), function=dict(
                name="get_stock_chan_structure",
                arguments=json.dumps(dict(symbol=symbol, period=period, adjust="none"))))
            for i, (symbol, period) in enumerate([(LEADER, "week"), (LEADER, "month"), ("600410.SH", "day")])
        ]
        return response({"tool_calls": calls}, finish="tool_calls")

    requests, meter = setup(monkeypatch, callback)
    events, done = await ask(market, symbol=LEADER, question="周线和月线中枢")
    tools = [json.loads(m["content"]) for m in requests[-1]["messages"] if m["role"] == "tool"]
    assert tools[-2]["period"] == done["chan_meta"]["period"] == "month"
    assert tools[-2]["overlay_summary_cn"] == done["chan_meta"]["summary_cn"]
    assert tools[-2]["anchors"] == done["chart_anchors"] == dict(events)["chart_anchors"]["chart_anchors"]
    meter.assert_called_once()


@pytest.mark.asyncio
async def test_slow_optional_read_inside_heartbeat_budget_falls_back_once(market, monkeypatch):
    stop = threading.Event()

    def read(*args):
        stop.wait(3)
        return None

    async def callback(body):
        return response({"content": BODY})

    snapshot = tool_readers_structure.stock_structure(market, LEADER, DAY)["chan"]
    requests, meter = setup(monkeypatch, callback)
    monkeypatch.setattr(runtime, "get_chan_overlay", read)
    monkeypatch.setattr(runtime, "ADVISOR_TOTAL_BUDGET_S", .6)
    monkeypatch.setattr(stream, "HEARTBEAT_INTERVAL_S", .01)
    try:
        events, done = await asyncio.wait_for(ask(market, symbol=LEADER, lens="trend_chan"), .85)
    finally:
        stop.set()
    assert any(k == "heartbeat" and "缠论" in v["label"] for k, v in events)
    assert prompt_structure(requests[0])["chan"]["overlay_summary_cn"] == done["chan_meta"]["summary_cn"]
    assert done["chart_anchors"] == snapshot["anchors"] and done["llm_used"]
    meter.assert_called_once()


@pytest.mark.asyncio
async def test_disconnect_during_read_cancels_producer_releases_reservation_once(market, monkeypatch):
    from app.domains.copilot import delivery

    entered, release = threading.Event(), threading.Event()

    def read(*args):
        entered.set()
        release.wait(3)

    requests, meter = setup(monkeypatch, None)
    monkeypatch.setattr(runtime, "get_chan_overlay", read)
    reservation = SimpleNamespace(finalized=False, delivery=None)
    finish = Mock()
    monkeypatch.setattr(delivery, "finalize_ai_usage", finish)

    async def serve(scope, receive, send):
        delivery.attach(scope, reservation, market, None)
        await ask(market, symbol=LEADER, lens="trend_chan")

    task = asyncio.create_task(delivery.AnswerSettlement(serve)({"type": "http"}, None, None))
    try:
        assert await asyncio.to_thread(entered.wait, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 1)
    finally:
        release.set()
    assert not requests and not meter.called
    finish.assert_called_once()
    assert finish.call_args.kwargs["status_str"] == "ERROR"


def test_full_dossier_preserves_both_band_edges_and_all_evidence(market):
    doc = tool_readers.exec_stock_full_dossier(market, LEADER, "")
    note = "回踩缩量后再观察" * 40
    seats = [dict(seat_name=note, seat_category="机构", net_yi=1.05, buy_yi=2.1, sell_yi=1.05)] * 6
    doc.update(
        prices={"close": 10.25, "range": [9.98, 10.9]},
        auction_snapshot=dict(auc_pct_chg=2.1, hard_block=True, tail_summary=note, tail_label="尾段砸盘"),
        auction_tail=dict(hard_block=True, tail_summary=note),
        lhb_buy_seats=seats, lhb_sell_seats=seats, lhb_note=note, anomaly_note=note, crowd_verdict=note,
        catalysts=[dict(trade_date=DAY, title=note)] * 6,
        capital_camps=dict(camp_net_yi={"真机构": 1.2}, main_flow_5d=[dict(day=DAY, main_net_yi=2.5)] * 5,
                           resonance_locks=[note] * 4, capital_traps=[note] * 3),
        risk_and_fundamentals=dict(is_st=True, is_suspended=False, risk_alerts=[note] * 4,
                                   latest_forecast=dict(type="预减", p_change_min=-55, summary=note)),
    )
    doc["structure"]["chan"].update(pivot=[9.98, 10.90], signal=dict(signal_type="buy2", summary_cn=note))
    doc["structure"]["breakout_pullback"] = {"support_price": 10.1, "summary_cn": note}
    for source in (doc, dict(reversed(doc.items()))):
        text = tool_readers_structure.compact_tool_payload(source)
        data = json.loads(text)
        assert len(text) <= 4200 and all(k in data for k, v in doc.items() if v is not None)
        assert data["structure"]["chan"]["pivot"] == data["prices"]["range"] == [9.98, 10.9]
        assert data["capital_camps"]["camp_net_yi"] == {"真机构": 1.2}
        assert data["risk_and_fundamentals"]["latest_forecast"]["type"] == "预减"
        assert data["auction_snapshot"]["hard_block"] and data["auction_tail"]["hard_block"]
        assert data["lhb_buy_seats"][0]["net_yi"] == 1.05 and data["structure"]["stock_dna"]


@pytest.mark.asyncio
async def test_expired_total_budget_starts_no_chart_read_and_finishes_once(market, monkeypatch):
    snapshot = tool_readers_structure.stock_structure(market, LEADER, DAY)
    read = Mock()
    fallback = await stream.prepare_chart(market, LEADER, DAY, {"structure": snapshot}, 0, read)
    assert fallback == snapshot["chan"]
    requests, meter = setup(monkeypatch, None)
    monkeypatch.setattr(runtime, "ADVISOR_TOTAL_BUDGET_S", 0)
    monkeypatch.setattr(runtime, "get_chan_overlay", read)
    events, done = await ask(market, symbol=LEADER, lens="trend_chan")
    assert done["degraded"] and done["degraded_info"]["reason_code"] == "timeout"
    assert sum(kind == "done" for kind, _ in events) == 1 and not requests
    read.assert_not_called()
    meter.assert_called_once()
    assert not meter.call_args.kwargs["llm_used"]
