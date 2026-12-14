"""Prevent old, partial and unrelated observations from turning into current research."""

from datetime import datetime

import pytest

from app.domains.intel.dossier_service import get_stock_intel_dossier
from app.domains.market import sessions
from app.domains.trading_agent import advisor_views, collector_service
from app.domains.trading_agent.briefing_reads import get_stock_agent_verdict
from app.domains.trading_agent.personas_loader import evaluate_hard_risk_gate, with_stock_limits
from app.domains.trading_agent.stock_evidence import intel_evidence, price_evidence
from app.services import agent_service
from tests.test_shared_market_cycle import DAY, PRIOR, sample
from tests.test_shared_market_cycle import db as db

STOCK = "600410.SH"


def chart(n=11):
    days = sessions.recent_sessions(DAY, n) if n else []
    bars = [
        {"iso": day, "c": 21 - i, "referenceRatio": (21 - i) / (20 - i), "hasTrades": True}
        for i, day in zip(reversed(range(n)), days, strict=True)
    ]
    return {
        "symbol": STOCK, "name": "样本甲", "bars": bars, "latest_trade_date": DAY, "data_origin": "offline",
        "quote": {"price": 21, "ma5": 19, "ma10": 16.5, "ma20": 16, "volMult": 1, "macd": 0,
                  "turnoverYi": 0, "turnoverKnown": False, "pctChg": 5},
        "chip_bins": [{"price": 17, "weight": 0}],
        "curated": {"trade_date": PRIOR, "strike_low": 19, "strike_high": 22, "stop_price": 15},
    }


def test_dated_history_never_promotes_a_partial_series():
    for size in (1, 4, 5, 9, 10, 11):
        evidence = price_evidence(chart(size))
        assert evidence["as_of"] == DAY and evidence["observations"] == size
        assert evidence["ma5"] == (19 if size >= 5 else None)
        assert evidence["ma10"] == (16.5 if size >= 10 else None)
        assert evidence["vol_mult"] == (1 if size >= 6 else None)
        assert evidence["ma20"] is evidence["macd"] is evidence["turnover_yi"] is evidence["peak_chip_price"] is None
        assert evidence["ret_5d"] == (31.25 if size >= 5 else None)
        assert evidence["ret_10d"] == (90.91 if size >= 10 else None)
    source = chart()
    source["bars"][4]["c"] = 0
    assert price_evidence(source)["observations"] == 6
    source["bars"][-2]["iso"] = DAY
    assert price_evidence(source)["observations"] == 1


@pytest.mark.parametrize("reason", ["empty", "no_price", "no_date", "mismatch", "future", "unavailable"])
def test_missing_data_remains_missing_through_both_views(db, monkeypatch, reason):
    source = chart(0 if reason == "empty" else 11)
    if reason == "no_price":
        source["quote"]["price"] = 0
    if reason == "no_date":
        source["bars"][-1].pop("iso")
    if reason == "mismatch":
        source["quote"]["price"] = 19
        source["is_closed_final"] = True
    if reason == "future":
        source["bars"][-1]["iso"] = "2999-06-02"
    if reason == "unavailable":
        source["data_origin"] = reason
    monkeypatch.setattr(agent_service, "get_universal_kline", lambda *a, **kw: source)
    ctx = agent_service._build_stock_grounding_context(db, STOCK)
    assert not ctx["has_plan"] and not ctx["quote_available"]
    assert ctx["price"] is ctx["strike_low"] is ctx["target_price"] is ctx["stop_price"] is None
    result = agent_service._quant_diagnose_fallback(ctx, "核对走势")
    assert "资料缺口" in result and "0.00" not in result
    gate = {"market_known": False, "trade_date": DAY, "position_cap_pct": 0}
    views = advisor_views._build_persona_debate_views(gate, ctx)
    card = advisor_views._build_structured_verdict_card(gate, ctx, [])
    message = advisor_views._build_engine_b_four_section_reply(
        market_gate=gate, stock_dossier=ctx, persona_views=views, memories=[], message="核对走势",
    )
    assert "无法确认" in card["invalidation_rule"]
    assert "缺少带日期" in message and "暂不判断仓位" in message
    assert all(s not in message for s in ("0.00", "17.00", "None", "总仓 0%", "五日线 19"))


def test_no_chance_of_stale_plan_or_offday_rank(db, monkeypatch):
    sample(db)
    db.execute("INSERT INTO intel_anomaly_watch(trade_date,symbol,name) VALUES (?,?, '样本甲')", [DAY, STOCK])
    db.execute("INSERT INTO intel_lhb_summary(trade_date,symbol,name) VALUES (?,?, '样本甲')", [PRIOR, STOCK])
    insert = """INSERT INTO intel_hot_ranks(trade_date,source,symbol,code,name,rank_num)
                VALUES (?, 'test', ?, '600410', '样本甲', ?)"""
    db.execute(insert, [PRIOR, STOCK, 28])
    monkeypatch.setattr(agent_service, "get_universal_kline", lambda *a, **kw: chart())
    ctx = agent_service._build_stock_grounding_context(db, STOCK)
    assert not ctx["has_plan"] and ctx["strike_high"] is None
    intel = ctx["intel"]
    assert intel["anomaly_risk"] is intel["lhb_profile"] is intel["hot_rank"] is intel["crowd_score"] is None
    db.execute(insert, [DAY, STOCK, 30])
    dossier = get_stock_intel_dossier(db, STOCK, as_of=DAY)
    dossier["catalysts"] = [{"trade_date": "2999-08-01", "title": "未来"}, {"trade_date": PRIOR, "title": "上次"}]
    same = intel_evidence(dossier, DAY)
    assert same["hot_rank"] == 30 and same["crowd_score"] is not None
    assert "未来" not in str(same) and "上次" in same["top_catalyst"]


def test_veto_is_consistent_and_explains_only_the_triggered_condition():
    gate = evaluate_hard_risk_gate(emotion_stage="分歧", index_regime="指数待确认")
    assert not gate["allow_new_buy"] and gate["hard_vetoes"]
    assert "破位" not in str(gate["hard_vetoes"]) and "退潮" not in str(gate["hard_vetoes"])
    assert not with_stock_limits(gate, emotion_stage="主升")["allow_new_buy"]
    assert not with_stock_limits({"hard_vetoes": ["资料缺口"]}, emotion_stage="主升")["allow_new_buy"]


def test_member_verdict_only_uses_same_run_and_visible_public_evidence(db):
    db.execute("""INSERT INTO agent_runs(run_id,owner_user_id,trade_date,status,run_kind) VALUES
        ('member','me',?,'COMPLETED','USER_MISSION'),('older','me',?,'COMPLETED','USER_MISSION'),
        ('private','other',?,'COMPLETED','USER_MISSION'),('busy','',?,'RUNNING','USER_MISSION')""",
               [DAY, PRIOR, DAY, DAY])
    db.execute("""INSERT INTO intel_agent_picks(pick_id,run_id,trade_date,symbol,catalyst_id)
        SELECT run_id,run_id,?,'600410.SH','one' FROM agent_runs""", [DAY])
    db.execute("""INSERT INTO intel_agent_catalysts(catalyst_id,run_id,trade_date,title,evidence_item_ids_json)
        VALUES ('one','older',?,'事件','["late","clip","verified","unknown","backward"]')""", [DAY])
    assert not get_stock_agent_verdict(db, STOCK)["has_verdict"]
    assert not get_stock_agent_verdict(db, STOCK, user_id="else")["has_verdict"]
    first = get_stock_agent_verdict(db, STOCK, user_id="me")
    assert first["run_kind"]=="USER_MISSION"
    assert first["pick"]["pick_id"] == "member" and first["catalyst"] is None
    db.execute("UPDATE intel_agent_catalysts SET run_id='member'")
    db.execute("""INSERT INTO intel_raw_items(item_id,trade_date,category,title,content_hash,symbols_json) VALUES
         ('late','2999-01-01','FLASH','未来','f','[]'),
         ('clip',?,'CLIP','个人笔记','c','[]'),
         ('verified',?,'FLASH','确认时间','v','["600410.SH"]'),
         ('unknown',?,'FLASH','时间待核','u','[]'),
         ('backward',?,'FLASH','时间冲突','b','[]')""", [DAY] * 4)
    # Public ingestion explicitly writes naive UTC instants, regardless of host timezone.
    db.execute("UPDATE intel_raw_items SET published_at='2026-12-04 01:54:00', created_at='2026-12-04 01:55:00'")
    db.execute("""INSERT INTO intel_release_times VALUES
        ('verified','v','2026-12-04 01:44:00','2026-12-04 01:54:00'),
        ('backward','b','2026-12-04 01:45:00','2026-12-04 01:00:00')""")
    result = get_stock_agent_verdict(db, STOCK, user_id="me")
    rows = result["evidence_items"]
    assert [r["item_id"] for r in rows] == ["verified", "unknown"]
    assert rows[0]["published_at"] == DAY + "T09:44+08:00" and not rows[1]["published_at"]
    db.execute("""INSERT INTO intel_raw_items(item_id,trade_date,title,content_hash,importance_score)
        SELECT 'other-' || i, ?, '热点', 'h' || i, 90 FROM range(130) AS r(i)""", [DAY])
    db.execute("UPDATE intel_raw_items SET published_at='2026-12-04 01:54:00', created_at='2026-12-04 01:55:00'")
    assert collector_service.query_intel_raw_feed(db, q=STOCK.lower())[0]["title"] == "确认时间"
    assert collector_service.query_intel_raw_feed(db, q="个人笔记") == []
    assert not get_stock_agent_verdict(db,STOCK,user_id="me",pick_id="private")["has_verdict"]
    assert not get_stock_agent_verdict(db,STOCK,user_id="me",pick_id="busy")["has_verdict"]
    db.execute("UPDATE agent_runs SET finished_at='2026-12-04 01:53:00' WHERE run_id='member'")
    assert not get_stock_agent_verdict(db,STOCK,user_id="me",pick_id="member")["evidence_items"]


def test_local_feed_never_invents_a_time_or_uses_future_news(db, monkeypatch):
    now = datetime(2026, 12, 4, 10, 27, tzinfo=sessions.CN)
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    db.execute("""INSERT INTO intel_catalyst_news
        (news_id,trade_date,pub_time,title,symbols_json,themes_json,created_at) VALUES
        ('a',?,'','时间待核','[]','["光伏"]','2026-12-04 01:00:00'),
        ('b',?,'12:01','未来','[]','[]','2026-12-04 01:00:00'),
        ('c',?,'09:35','已发布','[]','[]','2026-12-04 01:40:00'),
        ('d',?,'09:45','尚未采集','[]','[]','2026-12-04 04:00:00')""", [DAY] * 4)
    rows = collector_service.query_intel_raw_feed(db)
    assert {r["item_id"]: r["published_at"] for r in rows} == {"a": "", "c": DAY+"T09:35+08:00"}
    assert collector_service.query_intel_raw_feed(db, q="光伏")[0]["item_id"] == "a"
    assert not collector_service.query_intel_raw_feed(db, category="ANNOUNCEMENT")
    assert {r.title for r in collector_service._collect_internal_l1(db, DAY)} == {"时间待核", "已发布"}


def test_corporate_actions_and_calendar_gaps_use_only_verified_ratios():
    adjusted = chart()
    for b in adjusted["bars"][-5:]:
        b["referenceRatio"] = 1.01
    assert price_evidence(adjusted)["ret_5d"] == 5.1
    adjusted["bars"][-2]["referenceRatio"] = None
    assert price_evidence(adjusted)["ret_5d"] is None
    assert price_evidence(adjusted)["ma5"] == 19
    adjusted["bars"].pop(-3)
    gap = price_evidence(adjusted)
    assert gap["observations"] == 2 and gap["ma5"] is gap["ret_5d"] is None
    adjusted["bars"][-2]["hasTrades"] = False
    assert price_evidence(adjusted)["observations"] == 1
    adjusted["bars"][-1]["hasTrades"] = False
    missing = price_evidence(adjusted)
    assert not missing["quote_available"] and missing["price"] is missing["pct_chg"] is None
