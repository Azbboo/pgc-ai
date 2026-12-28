"""S66B P-01 & C1 red-to-green tests: latest visible run semantics & 3-stage catalyst isolation."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.research_sources.base import RawIntelRecord
from app.domains.market import sessions
from app.domains.market.sessions import recent_sessions
from app.domains.trading_agent import (
    brief_synthesizer,
    briefing_reads,
    candidate_review,
    catalyst_matching,
    funnel_engine,
    funnel_synthesis,
    market_candidates,
    service,
)
from app.domains.trading_agent.personas_loader import evaluate_hard_risk_gate
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-04"
PREV = "2026-12-03"
FUTURE = "2026-12-07"
JINTIAN = "601609.SH"
RONGJI = "002474.SZ"
QIMING = "002439.SZ"
CHUTIAN = "003040.SZ"
GATE = evaluate_hard_risk_gate(emotion_stage="主升", index_regime="双指数多头")


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 12, 4, 18, 0, tzinfo=sessions.CN))
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    store.executemany(
        "INSERT INTO stock_directory(symbol,code,name,industry,updated_at) VALUES (?,?,?,?,'2026-11-30')",
        [
            (JINTIAN, "601609", "金田股份", "有色金属"),
            (RONGJI, "002474", "榕基软件", "软件开发"),
            (QIMING, "002439", "启明星辰", "软件开发"),
            (CHUTIAN, "003040", "楚天龙", "软件开发"),
        ],
    )
    yield store
    store.close()


def test_p01_latest_visible_run_across_four_read_surfaces(db, monkeypatch):
    monkeypatch.setattr(service, "get_current_market_gate", lambda *a, **kw: {"emotion_stage": "分歧"})
    # Yesterday public S pick, today morning public S pick (track t), today afternoon public B pick (track cleared '').
    db.executemany(
        """INSERT INTO agent_runs(run_id,owner_user_id,market,trade_date,run_kind,status,started_at,finished_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        [
            ("r_prev", "", "CN_A", PREV, "SCHEDULED_POSTMARKET", "COMPLETED", f"{PREV} 17:20:00", f"{PREV} 17:30:00"),
            ("r_am", "", "CN_A", DAY, "SCHEDULED_PREMARKET", "COMPLETED", f"{DAY} 08:40:00", f"{DAY} 08:45:00"),
            ("r_null", "", "CN_A", DAY, "SCHEDULED_INTRADAY", "COMPLETED", f"{DAY} 08:30:00", None),
            ("r_pm", "", "CN_A", DAY, "SCHEDULED_POSTMARKET", "COMPLETED", f"{DAY} 17:20:00", f"{DAY} 17:30:00"),
            ("r_priv", "other_u", "CN_A", DAY, "USER_MISSION", "COMPLETED", f"{DAY} 17:50:00", f"{DAY} 17:55:00"),
            ("r_fut", "", "CN_A", FUTURE, "SCHEDULED_POSTMARKET", "COMPLETED", f"{FUTURE} 17:20:00", f"{FUTURE} 17:30:00"),
        ],
    )
    db.executemany(
        "INSERT INTO intel_agent_catalysts(catalyst_id,run_id,market,trade_date,title,atlas_track_key) VALUES (?,?,'CN_A',?,?,?)",
        [
            ("c_am", "r_am", DAY, "早盘催化", "track_a"),
            ("c_pm", "r_pm", DAY, "晚盘催化", "track_a"),
        ],
    )
    db.executemany(
        """INSERT INTO intel_agent_picks
           (pick_id,run_id,catalyst_id,market,trade_date,symbol,name,grade,composite_score,atlas_track_key)
           VALUES (?,?,?,'CN_A',?,?,?,?,?,?)""",
        [
            ("pk_prev_s", "r_prev", "", PREV, RONGJI, "榕基软件", "S", 92.0, "track_a"),
            ("pk_am_s", "r_am", "c_am", DAY, RONGJI, "榕基软件", "S", 91.0, "track_a"),
            ("pk_null_s", "r_null", "", DAY, RONGJI, "榕基软件", "S", 95.0, "track_a"),
            ("pk_pm_b", "r_pm", "c_pm", DAY, RONGJI, "榕基软件", "B", 62.0, ""),
            ("pk_pm_b_dup", "r_pm", "c_pm", DAY, RONGJI.lower(), "榕基软件", "B", 62.0, ""),
            ("pk_priv_s", "r_priv", "", DAY, RONGJI, "榕基软件", "S", 99.0, "track_a"),
            ("pk_fut_s", "r_fut", "", FUTURE, RONGJI, "榕基软件", "S", 98.0, "track_a"),
        ],
    )

    # 1. stock/{symbol}/verdict default MUST return afternoon B (not morning S, null-finished S, private S, or future S).
    verdict = briefing_reads.get_stock_agent_verdict(db, RONGJI)
    assert verdict["has_verdict"] is True
    assert verdict["pick"]["pick_id"] == "pk_pm_b"
    assert verdict["pick"]["grade"] == "B"

    # Explicit historical pick_id still resolves; private pick_id returns has_verdict=False without falling back.
    explicit = briefing_reads.get_stock_agent_verdict(db, RONGJI, pick_id="pk_am_s")
    assert explicit["has_verdict"] and explicit["pick"]["pick_id"] == "pk_am_s"
    assert briefing_reads.get_stock_agent_verdict(db, RONGJI, pick_id="pk_priv_s")["has_verdict"] is False

    # 2. review-picks without explicit trade_date: today has only B -> returns today's empty list, NEVER yesterday's S!
    review = service.get_review_ai_picks(db, user_id="")
    assert review["trade_date"] == DAY
    assert review["items"] == []

    # 3. atlas-overlays: afternoon run cleared track_a -> MUST NOT resurrect morning S on track_a!
    overlays = service.get_atlas_catalyst_overlays(db, trade_date=DAY)
    assert overlays["tracks"]["track_a"]["top_picks"] == []

    # 4. briefings/latest: returns latest visible completed batch; empty later run does not merge old picks.
    db.execute(
        """INSERT INTO agent_runs(run_id,owner_user_id,market,trade_date,run_kind,status,started_at,finished_at)
           VALUES ('r_empty','','CN_A',?,'SCHEDULED_INTRADAY','COMPLETED',?,?)""",
        [DAY, f"{DAY} 17:40:00", f"{DAY} 17:45:00"],
    )
    bundle = briefing_reads.get_latest_briefings_bundle(db)
    assert bundle["latest_run"]["run_id"] == "r_empty"
    assert bundle["picks"] == []


def _seed_c1_market(db: DuckDBClient) -> None:
    days = recent_sessions(DAY, 20)
    bar_rows = []
    for sym, name, base, last_chg, amt in [
        (JINTIAN, "金田股份", 8.0, 5.0, 6.0),
        (RONGJI, "榕基软件", 10.0, 5.0, 8.0),
        (QIMING, "启明星辰", 20.0, 3.5, 6.0),
        (CHUTIAN, "楚天龙", 15.0, 3.3, 5.0),
    ]:
        prev = base
        for td in days:
            chg = last_chg if td == DAY else 0.2
            close = round(prev * (1 + chg / 100.0), 3)
            vol = 2200 if td == DAY else 1000
            bar_rows.append((td, sym, name, prev, round(max(prev, close) * 1.01, 3), round(min(prev, close) * 0.99, 3), close, prev, chg, vol, amt))
            prev = close
    db.executemany(
        """INSERT INTO screener_daily_snapshot
           (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        bar_rows,
    )
    # Put all 4 stocks in a shared concept/subtheme to prove entity-exclusive stories NEVER leak across peers.
    db.executemany(
        "INSERT INTO sector_universe_daily(trade_date,parent_sector_id,level,sector_code,sector_name,resonance_score,lifecycle_stage) VALUES (?,'lag1-v1:','CONCEPT',?,?,90,'FERMENTING')",
        [(DAY, "sw", "软件开发")],
    )
    db.executemany(
        "INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol) VALUES (?,'CONCEPT','sw','软件开发',?)",
        [(DAY, RONGJI), (DAY, QIMING), (DAY, CHUTIAN)],
    )
    db.executemany(
        "INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol) VALUES (?,'CONCEPT','cyber','网络安全',?)",
        [(DAY, JINTIAN), (DAY, RONGJI), (DAY, QIMING), (DAY, CHUTIAN)],
    )
    db.execute(
        "INSERT INTO strategy_daily_picks(trade_date,version_id,strategy_id,symbol,name,rank_idx,score,grade,factors_json) VALUES (?,'v1','trend_breakout',?,'榕基软件',1,85,'A','{}')",
        [DAY, RONGJI],
    )


def test_c1_entity_isolation_prevents_diffusion_and_peer_bear_override(db):
    _seed_c1_market(db)
    raw_items = [
        # Exclusive report for 金田股份 (with deliberate wrong software tag & subtheme tag + comparison mention of 榕基软件)
        RawIntelRecord(
            item_id="jt_1",
            trade_date=DAY,
            source_tier="PUBLIC_FEED",
            source_name="研报",
            category="ANNOUNCEMENT",
            title="金田股份(601609)铜加工产能扩张研报",
            summary="金田股份铜加工毛利提升，相比榕基软件更受益有色周期，涉及网络安全信息化系统",
            published_at=datetime(2026, 12, 4, 1, 0, tzinfo=UTC),
            symbols=[JINTIAN, RONGJI],
            themes=["铜加工", "软件开发"],
            subtheme_codes=["SUB:CYBER_SEC"],
        ),
        # Another peer's BEAR (启明星辰减持) MUST NOT override 楚天龙's direct BULL!
        RawIntelRecord(
            item_id="qm_bear",
            trade_date=DAY,
            source_tier="INTERNAL",
            source_name="公告",
            category="ANNOUNCEMENT",
            title="启明星辰股东拟减持股份",
            summary="启明星辰公告股东拟减持不超过2%",
            symbols=[QIMING],
            themes=["软件开发"],
        ),
        RawIntelRecord(
            item_id="ct_bull",
            trade_date=DAY,
            source_tier="INTERNAL",
            source_name="公告",
            category="ANNOUNCEMENT",
            title="楚天龙中标重大数字政务合同",
            summary="楚天龙中标核心项目合同金额2亿元",
            symbols=[CHUTIAN],
            themes=["软件开发"],
        ),
    ]
    cats = catalyst_matching.build_structured_catalysts(db, "r1", DAY, raw_items)
    jt_cat = next(c for c in cats if "金田股份" in c["title"])
    assert jt_cat["candidate_symbols"] == [JINTIAN]
    assert jt_cat["subtheme_codes"] == []

    # Pre-recall isolation: market_candidates MUST NOT broadcast 金田股份's report as "消息催化" to 榕基软件/启明星辰/楚天龙.
    cands = market_candidates.build_market_candidates(db, DAY, cats)
    by_sym = {c["symbol"]: c for c in cands}
    for peer in (RONGJI, QIMING, CHUTIAN):
        assert not any("消息催化" in tag for tag in by_sym[peer]["market_sources"])

    # Matching isolation: 榕基软件 gets market-only bucket (no catalyst resonance), 楚天龙 keeps direct BULL (not 启明星辰's BEAR).
    pairs = {ctx["symbol"]: (ctx, cat) for ctx, cat in catalyst_matching.match_candidates(cands, cats, run_id="r1", trade_date=DAY)}
    rj_ctx, rj_cat = pairs[RONGJI]
    assert rj_ctx["has_catalyst_resonance"] is False
    assert rj_cat["event_type"] == "盘面主线驱动"
    assert "金田" not in rj_cat["title"] and "铜加工" not in rj_cat["title"]
    assert pairs[CHUTIAN][1]["direction"] == "BULL" and "楚天龙" in pairs[CHUTIAN][1]["title"]
    assert pairs[QIMING][1]["direction"] == "BEAR"


@pytest.mark.asyncio
@pytest.mark.parametrize("check_input", [True, False], ids=["evidence-contract", "reply-isolation"])
async def test_c1_llm_cross_stock_narrative_rejected_even_with_matching_ids(db, monkeypatch, check_input):
    _seed_c1_market(db)
    verdict = SimpleNamespace(gate_passed=True, allow_new_buy=True, objective_score=100, veto_reasons=[])
    monkeypatch.setattr(candidate_review, "evaluate_unified_stock", lambda *a, **kw: verdict)
    monkeypatch.setattr(candidate_review, "get_stock_intel_dossier", lambda *a, **kw: {})
    monkeypatch.setattr(funnel_engine, "get_current_market_gate", lambda *a, **kw: GATE)
    monkeypatch.setattr(funnel_synthesis, "resolve_llm_route_chain", lambda *a, **kw: [("https://fixture.invalid", "m1", "k1")])
    monkeypatch.setattr(funnel_synthesis, "should_degrade_llm_for_budget", lambda *a, **kw: (False, ""))

    raw_items = [
        RawIntelRecord(
            item_id="jt_1",
            trade_date=DAY,
            source_tier="INTERNAL",
            source_name="研报",
            category="ANNOUNCEMENT",
            title="金田股份(601609)铜加工产能扩张研报",
            summary="金田股份铜加工订单饱满",
            symbols=[JINTIAN],
            themes=["铜加工"],
        ),
    ]

    # Simulated adversarial LLM: inspects the exact catalyst_id of 榕基软件, returns RIGHT symbol & RIGHT catalyst_id,
    # but hallucinates 金田股份's 铜加工研报 into 榕基软件's summary, extra_risk, four_elements, and market_thesis!
    observed = {}

    async def adversarial_llm(**kwargs):
        user_payload = json.loads(kwargs["messages"][-1]["content"])
        rj_row = next(r for r in user_payload["picks"] if r["symbol"] == RONGJI)
        observed.update(rj_row.get("approved_evidence") or {})
        bad_reply = {
            "brief_title": "榕基软件受益铜加工研报领涨",
            "market_thesis": "榕基软件受铜加工研报带动走强。",
            "sector_playbook": "观察软件开发主线承接。",
            "watch_triggers": "若缩量回踩五日线则观察承接。",
            "refinements": [
                {
                    "symbol": RONGJI,
                    "catalyst_id": observed.get("catalyst_id", ""),
                    "evidence_item_ids": [],
                    "summary": "榕基软件受益金田股份铜加工研报提振，主升加速",
                    "extra_risk": "铜价波动影响铜加工毛利率",
                    "four_elements": {
                        "core_catalyst": "铜加工产能扩张研报催化",
                        "structure_entry": "低点上抬观察承接",
                        "capital_verify": "主力资金流入",
                        "fatal_counterpoint": "跌破止损位失效",
                    },
                }
            ],
        }
        return json.dumps(bad_reply, ensure_ascii=False), 120, 60

    monkeypatch.setattr(funnel_synthesis, "call_openai_chat_metered", adversarial_llm)
    res = await funnel_engine.run_hybrid_funnel(db, run_id="c1_run", trade_date=DAY, raw_items=raw_items, camps={})
    if check_input:
        assert observed.get("status") == "暂无独立消息"
        assert observed.get("catalyst_id") and observed.get("evidence_item_ids") == []
        return
    rj_pick = next(p for p in res["picks"] if p["symbol"] == RONGJI)
    assert "铜加工" not in rj_pick["conviction_summary"] and "金田" not in rj_pick["conviction_summary"]
    assert not any("铜加工" in r for r in rj_pick["risk_counterpoints"])
    assert "铜加工" not in rj_pick["quant_facts"]["four_elements"]["core_catalyst"]
    assert "铜加工" not in res["brief_title"]
    assert "铜加工" not in (res["report"].get("market_thesis") or "")

    # Degraded brief renderer separates market background from stock-specific catalysts.
    md, _ = brief_synthesizer.render_brief(
        {"slot_kind": "POSTMARKET_1730"},
        {**res, "report": {}},
    )
    assert "个股直接催化" in md
