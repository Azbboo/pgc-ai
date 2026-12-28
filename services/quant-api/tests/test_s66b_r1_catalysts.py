"""Read aliases, subject resolution, bounded industry evidence and public mission results."""

import json
from unittest.mock import AsyncMock, Mock

import pytest

from app.connectors.research_sources.base import RawIntelRecord
from app.domains.trading_agent import (
    brief_synthesizer,
    briefing_reads,
    catalyst_matching,
    funnel_engine,
    funnel_synthesis,
    market_candidates,
    service,
)
from app.domains.trading_agent.mapper_service import map_text_to_atlas_tracks
from tests.test_s66b_picks_and_catalysts import DAY, GATE, JINTIAN, RONGJI, _seed_c1_market
from tests.test_s66b_picks_and_catalysts import db as db


@pytest.mark.parametrize("alias", ["002474", "SZ002474", " 002474.sz "])
def test_equivalent_ticker_dedup_history_retraction_and_dismissal(db, monkeypatch, alias):
    monkeypatch.setattr(service, "get_current_market_gate", lambda *a, **kw: {"emotion_stage": "分歧"})
    monkeypatch.setattr(briefing_reads, "ensure_intel_baseline_if_empty", lambda *_: None)
    for run, time, code, grade, track in [("am", "08:45", RONGJI, "S", "t"), ("pm", "17:30", alias, "B", "")]:
        db.execute(
            """INSERT INTO agent_runs(run_id,owner_user_id,market,trade_date,run_kind,status,started_at,finished_at)
                   VALUES (?,'','CN_A',?,'SCHEDULED_INTRADAY','COMPLETED',?,?)""",
            [run, DAY, DAY + " " + time, DAY + " " + time],
        )
        db.execute(
            """INSERT INTO intel_agent_picks(pick_id,run_id,market,trade_date,symbol,name,grade,composite_score,atlas_track_key)
                    VALUES (?,?,'CN_A',?,?,'榕基软件',?,90,?)""",
            [run, run, DAY, code, grade, track],
        )
    db.execute(
        """INSERT INTO intel_agent_catalysts(catalyst_id,run_id,market,trade_date,title,atlas_track_key)
                  VALUES ('cam','am','CN_A',?,'题材','t')""",
        [DAY],
    )
    verdict = briefing_reads.get_stock_agent_verdict
    assert verdict(db, RONGJI)["pick"]["pick_id"] == "pm"
    assert verdict(db, alias, pick_id="pm")["pick"]["symbol"] == RONGJI
    assert verdict(db, alias, pick_id="am")["pick"]["grade"] == "S"
    assert service.get_atlas_catalyst_overlays(db)["tracks"]["t"]["top_picks"] == []
    db.execute("UPDATE intel_agent_picks SET grade='A' WHERE pick_id='pm'")
    db.execute(
        """INSERT INTO intel_agent_picks(pick_id,run_id,market,trade_date,symbol,name,grade,composite_score)
                  VALUES ('pm2','pm','CN_A',?,?,'榕基软件','S',80)""",
        [DAY, RONGJI],
    )
    db.execute(
        """INSERT INTO user_agent_sync_log(sync_id,user_id,trade_date,symbol,target_module,status)
                      VALUES ('h','v',?,' sz002474 ','REVIEW_PLAN','DISMISSED')""",
        [DAY],
    )
    for user, expected in (("u", ["pm2"]), ("v", [])):
        bundle = briefing_reads.get_latest_briefings_bundle(db, user_id=user)
        review = service.get_review_ai_picks(db, user_id=user)
        assert [p["pick_id"] for p in bundle["picks"]] == expected
        assert [p["pick_id"] for p in review["items"]] == expected
        assert verdict(db, "002474", user_id=user)["has_verdict"] == bool(expected)


def story(title, summary="", **kwargs):
    return RawIntelRecord(
        item_id="a",
        trade_date=DAY,
        source_tier="INTERNAL",
        source_name="信源",
        category=kwargs.pop("category", "ANNOUNCEMENT"),
        title=title,
        summary=summary,
        **kwargs,
    )


def build(db, article):
    return catalyst_matching.build_structured_catalysts(db, "test", DAY, [article])


@pytest.mark.parametrize(
    "title", ["金田股份（002474）发布研报", "采购项目编号为002474", "榕基软件与金田股份拟减持"]
)
def test_conflicting_code_identifier_or_ambiguous_subject_is_background(db, title):
    cat = build(db, story(title, symbols=[JINTIAN]))
    assert [c["catalyst_scope"] for c in cat] == ["MARKET"]
    assert not cat[0]["candidate_symbols"] and not cat[0]["subtheme_codes"]


def test_duplicate_name_requires_a_consistent_code(db):
    db.execute("""INSERT INTO stock_directory(symbol,code,name,industry,updated_at)
                  VALUES ('600002.SH','600002','榕基软件','软件开发','2026-11-30')""")
    assert build(db, story("榕基软件股东减持"))[0]["candidate_symbols"] == []
    assert build(db, story("榕基软件(002474)股东减持"))[0]["candidate_symbols"] == [RONGJI]


def test_comparison_is_not_an_actor(db):
    cats = build(db, story("金田股份发布年报", "同行企业中，榕基软件仅作对照。"))
    assert [c["candidate_symbols"] for c in cats] == [[JINTIAN]]
    assert "榕基软件" not in cats[0]["summary"]


def test_separate_facts_before_bear_override(db):
    _seed_c1_market(db)
    cats = build(db, story("金田股份中标订单，榕基软件股东拟减持"))
    pairs = catalyst_matching.match_candidates(
        market_candidates.build_market_candidates(db, DAY, cats), cats, run_id="test", trade_date=DAY
    )
    by_sym = {ctx["symbol"]: c for ctx, c in pairs}
    for symbol, title, direction in [
        (JINTIAN, "金田股份中标订单", "BULL"),
        (RONGJI, "榕基软件股东拟减持", "BEAR"),
    ]:
        cat = by_sym[symbol]
        assert cat["direction"] == direction and cat["title"] == cat["summary"] == title
        assert cat["candidate_symbols"] == [symbol]


@pytest.mark.parametrize("overseas", [True, False])
def test_unattributed_or_unsubstantiated_events_never_diffuse(db, overseas):
    _seed_c1_market(db)
    tracks = map_text_to_atlas_tracks("网络安全 软件开发")
    record = (
        story("海外资本市场昨夜收高", category="OVERSEAS", atlas_tracks=[t["track_key"] for t in tracks])
        if overseas
        else story("关于网络安全项目中标的公告", themes=["网络安全"])
    )
    cats = build(db, record)
    candidates = market_candidates.build_market_candidates(db, DAY, cats)
    pairs = catalyst_matching.match_candidates(candidates, cats, run_id="test", trade_date=DAY)
    assert pairs and not any(ctx["has_catalyst_resonance"] for ctx, _ in pairs)
    assert not any("消息催化" in str(ctx["market_sources"]) for ctx in candidates)
    assert cats[0]["catalyst_scope"] == "MARKET"


def test_industry_evidence_does_not_become_direct_on_render(db):
    cats = build(db, story("网络安全行业政策", category="FLASH", themes=["网络安全"]))
    pick = dict(catalyst_id=cats[0]["catalyst_id"], grade="S", quant_facts={"has_catalyst_resonance": True})
    md, _ = brief_synthesizer.render_brief(
        {}, dict(market_gate={}, brief_title="观察", brief_summary="简报", picks=[pick], catalysts=cats)
    )
    assert "市场与行业背景快讯" in md and "个股直接催化" not in md


async def test_mission_result_has_exact_public_catalyst_keys(db, monkeypatch):
    monkeypatch.setattr(
        service, "collect_multilayer_intel", AsyncMock(return_value=([story("金田股份中标重大合同")], {}))
    )
    monkeypatch.setattr(service, "_latest_db_trade_date", lambda *_: DAY)
    monkeypatch.setattr(service, "get_trading_profile", lambda *_: {})
    monkeypatch.setattr(service, "finalize_ai_usage", Mock())
    monkeypatch.setattr(funnel_engine, "get_current_market_gate", lambda *a, **kw: GATE)
    monkeypatch.setattr(funnel_engine, "build_market_candidates", lambda *a, **kw: [])
    monkeypatch.setattr(funnel_synthesis, "resolve_llm_route_chain", lambda *a, **kw: [])
    events = [
        line
        async for line in service.stream_user_research_mission(db, user_id="u", query="", offline_only=True)
    ]
    result = next(line for line in events if line.startswith("event: result"))
    assert "catalyst_scope" not in result and "grounded_themes" not in result
    cat = json.loads(result.split("data: ")[1])["catalysts"][0]
    assert set(cat) == {
        "catalyst_id",
        "run_id",
        "market",
        "trade_date",
        "title",
        "summary",
        "event_type",
        "direction",
        "atlas_track_key",
        "atlas_part_id",
        "strength",
        "themes",
        "candidate_symbols",
        "subtheme_codes",
        "evidence_item_ids",
        "score",
    }


def test_overseas_issuer_alone_is_not_industry_evidence(db):
    _seed_c1_market(db)
    cats = build(db, story("Cloudflare released its annual report", category="OVERSEAS"))
    assert cats[0]["catalyst_scope"] == "MARKET" and not cats[0]["subtheme_codes"]
    cats = build(db, story("Cloudflare expands cybersecurity services", category="OVERSEAS"))
    candidates = market_candidates.build_market_candidates(db, DAY, cats)
    pairs = catalyst_matching.match_candidates(candidates, cats, run_id="test", trade_date=DAY)
    assert any(ctx["has_catalyst_resonance"] for ctx, _ in pairs)


def test_comparison_with_explicit_code_and_unresolved_company(db):
    cats = build(db, story("金田股份中标订单", "榕基软件（002474.SZ）仅作对照"))
    assert [c["candidate_symbols"] for c in cats] == [[JINTIAN]]
    assert "榕基软件" not in cats[0]["summary"]
    cats = build(db, story("金田股份中标订单，未收录科技股份有限公司被立案"))
    assert all(c["catalyst_scope"] == "MARKET" for c in cats)


def test_normalize_before_batch_tie_break_and_user_hide(db, monkeypatch):
    monkeypatch.setattr(briefing_reads, "ensure_intel_baseline_if_empty", Mock())
    monkeypatch.setattr(service, "get_current_market_gate", lambda *a, **kw: {"emotion_stage": "分歧"})
    db.execute(
        """INSERT INTO agent_runs(run_id,owner_user_id,market,trade_date,run_kind,status,started_at,finished_at)
                  VALUES ('am','','CN_A',?,'SCHEDULED_INTRADAY','COMPLETED',?,?)""",
        [DAY, DAY, DAY],
    )
    db.executemany(
        """INSERT INTO intel_agent_picks(pick_id,run_id,market,trade_date,symbol,name,grade,composite_score)
                      VALUES (?,'am','CN_A',?,?,'榕基软件',?,?)""",
        [
            ("s2", DAY, RONGJI, "S", 85),
            ("s1", DAY, "sz002474", "S", 85),
            ("a", DAY, "002474", "A", 90),
            ("s3", DAY, " 002474.sz ", "S", 70),
        ],
    )
    for expected in (["s1"], []):
        bundle = briefing_reads.get_latest_briefings_bundle(db, user_id="u")
        review = service.get_review_ai_picks(db, user_id="u")
        assert [p["pick_id"] for p in bundle["picks"]] == expected
        assert [p["pick_id"] for p in review["items"]] == expected
        if expected:
            db.execute(
                """INSERT INTO user_agent_sync_log(sync_id,user_id,trade_date,symbol,target_module,status)
                        VALUES ('h','u',?,'002474','REVIEW_PLAN','DISMISSED')""",
                [DAY],
            )
