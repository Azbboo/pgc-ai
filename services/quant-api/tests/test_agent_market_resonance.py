"""Regression coverage for evidence, historical market leadership and per-symbol picks."""

import json
from types import SimpleNamespace

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.research_sources.base import RawIntelRecord
from app.domains.market.sessions import recent_sessions
from app.domains.trading_agent import candidate_review, funnel_engine, service
from app.domains.trading_agent.catalyst_matching import match_candidates
from app.domains.trading_agent.mapper_service import enrich_item_mappings
from app.domains.trading_agent.market_candidates import build_market_candidates
from app.domains.trading_agent.personas_loader import evaluate_hard_risk_gate
from app.domains.trading_agent.pick_ranking import DIP, RELAY, TREND, infer_setup_type, select_balanced_picks
from app.domains.trading_agent.response_schemas import ReviewPicks
from app.storage.duckdb_client import DuckDBClient

DAY, NEXT = "2026-12-04", "2026-12-07"
LEADER, SLOW, RADAR, LHB = "600123.SH", "600456.SH", "600124.SH", "600125.SH"
GATE = evaluate_hard_risk_gate(emotion_stage="主升", index_regime="双指数多头")


@pytest.fixture()
def db():
    data = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    data.executemany(
        """INSERT INTO stock_directory(symbol,code,name,industry,updated_at)
        VALUES (?,?,?,?,'2026-11-30')""",
        [
            (LEADER, "600123", "样本龙头", "机械设备"),
            (SLOW, "600456", "样本电力", "电力"),
            (RADAR, "600124", "样本雷达", "制造"),
            (LHB, "600125", "样本席位", "材料"),
        ],
    )
    yield data
    data.close()


def item(i=1, *, symbols=None, title="机器人中标重大合同，算力液冷订单放量", source="公告", **kw):
    return RawIntelRecord(
        item_id=str(i),
        trade_date=kw.get("day", DAY),
        source_tier="INTERNAL",
        source_name=source,
        category=kw.get("category", "ANNOUNCEMENT"),
        title=title,
        symbols=symbols or [],
        themes=kw.get("themes", []),
    )


def test_no_atlas_constituents_and_no_saturation(db):
    syms, themes, atlas = enrich_item_mappings(db, "Nvidia Blackwell GB200 rack demand")
    assert themes and atlas[0]["core_stocks"] and not syms
    syms, _, _ = enrich_item_mappings(db, "样本龙头发布机器人公告", existing_symbols=[SLOW, SLOW.lower()])
    assert syms == [SLOW, LEADER]

    def score(records):
        return funnel_engine.build_structured_catalysts(db, "r", DAY, records)[0]["score"]

    explicit = [LEADER, SLOW, RADAR]
    articles = [
        item(i, symbols=explicit, title=f"机器人中标重大合同，算力液冷订单放量{i}") for i in range(12)
    ]
    single = score(articles[:1])
    assert 48 <= score([item(title="常规进展", category="FLASH")]) < single < 85
    assert score(articles) == single
    assert score([articles[0], item(20, symbols=explicit, title=articles[0].title, source="转载")]) == single
    articles[1].source_name, articles[2].source_name = "新闻甲", "新闻乙"
    assert 85 <= score(articles) <= 88
    assert score([item(category="OVERSEAS")]) < single


def prices(db, sym, *, active=True):
    rows = []
    prev = 10
    for i, day in enumerate(recent_sessions(DAY, 65)):
        px = round(10 + i * (0.03 if active else 0.002), 2)
        if day == DAY and active:
            px = round(prev * 1.10, 2)
        volume = 160 if day == DAY and active else 100
        rows.append((day, sym, prev, px, prev, px, prev, round((px / prev - 1) * 100, 2), volume))
        prev = px
    rows.append((NEXT, sym, 99, 99, 99, 99, 99, 0, 99))
    db.executemany(
        """INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        VALUES (?,?,'样本',?,?,?,?,?,?,?,12)""",
        rows,
    )
    return prev


def market(db):
    prices(db, LEADER)
    db.executemany(
        """INSERT INTO limit_pool_history(trade_date,symbol,name,limit_times,is_break)
        VALUES (?,?,?,3,?)""",
        [
            (DAY, LEADER, "样本龙头", False),
            (DAY, "600111.SH", "*ST样本", False),
            (DAY, "600112.SH", "退市样本", False),
            (DAY, "600113.SH", "打开", True),
            (NEXT, SLOW, "未来涨停", False),
        ],
    )
    db.execute(
        """INSERT INTO sector_universe_daily
        (trade_date,parent_sector_id,level,sector_code,sector_name,resonance_score,lifecycle_stage)
        VALUES (?,'lag1-v1:','CONCEPT','801519k','机器人',90,'EMERGING')""",
        [DAY],
    )
    db.executemany(
        """INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol)
        VALUES (?,'CONCEPT',?,?,?)""",
        [
            (DAY, "KPL:801519k", "机器人", LEADER),
            (DAY, "801519k", "机器人", LEADER),
            (DAY, "s", "精密制造", RADAR),
            (NEXT, "z", "新材料", RADAR),
        ],
    )
    db.executemany(
        """INSERT INTO strategy_daily_picks
        (trade_date,version_id,strategy_id,symbol,name,rank_idx,factors_json)
        VALUES (?,?,'s',?,'样本',1,'{}')""",
        [(DAY, "a", LEADER), (DAY, "b", LEADER.lower()), (DAY, "b", RADAR), (NEXT, "a", SLOW)],
    )
    db.executemany(
        """INSERT INTO intel_lhb_summary(trade_date,symbol,name,net_yi,seat_profile)
        VALUES (?,?,'样本',?,?)""",
        [
            (DAY, LEADER, 5, "机构共振"),
            (DAY, LHB, 1, "游资"),
            (DAY, "600115.SH", -1, "机构"),
            (DAY, "600116.SH", 5, "拉萨接盘"),
            (NEXT, SLOW, 20, "游资"),
        ],
    )


def test_market_sources_and_cross_verification(db):
    assert not build_market_candidates(db, DAY, [])
    market(db)
    for symbol in (SLOW, RADAR, LHB):
        prices(db, symbol, active=False)
    cats = funnel_engine.build_structured_catalysts(
        db,
        "run",
        DAY,
        [
            item(title="Optimus humanoid robot", category="OVERSEAS"),
            item(2, title="电力中标", symbols=[SLOW.lower()]),
            item(3, title="精密制造扩产", themes=["精密制造"]),
            item(4, title="未来消息", symbols=[LHB], day=NEXT),
        ],
    )
    candidates = build_market_candidates(db, DAY, cats)
    pairs = {
        ctx["symbol"]: (ctx, cat)
        for ctx, cat in match_candidates(candidates, cats, run_id="run", trade_date=DAY)
    }
    assert set(pairs) == {LEADER, SLOW, RADAR, LHB}
    assert len(candidates) == 4
    leader, story = pairs[LEADER]
    assert leader["market_sources"] == ["涨停梯队·3板", "主线共振·机器人", "策略雷达", "龙虎榜净买"]
    assert leader["has_catalyst_resonance"] and story["evidence_item_ids"] == ["1"]
    assert pairs[SLOW][0]["market_sources"] == [] and pairs[SLOW][0]["has_catalyst_resonance"]
    assert pairs[RADAR][0]["concepts"] == ["精密制造"]
    assert pairs[RADAR][1]["evidence_item_ids"] == ["3"]
    ctx, cat = pairs[LHB]
    assert ctx["is_market_strong"] and not ctx["has_catalyst_resonance"]
    assert cat["event_type"] == "盘面主线驱动" and cat["score"] == 56 and not cat["evidence_item_ids"]


@pytest.fixture
def open_gate(monkeypatch):
    verdict = SimpleNamespace(gate_passed=True, allow_new_buy=True, objective_score=100, veto_reasons=[])
    monkeypatch.setattr(candidate_review, "evaluate_unified_stock", lambda *a, **kw: verdict)
    monkeypatch.setattr(candidate_review, "get_stock_intel_dossier", lambda *a, **kw: {})
    monkeypatch.setattr(funnel_engine, "get_current_market_gate", lambda *a, **kw: GATE)

    async def offline(*args, **kwargs):
        return "量化规则视图", "ENGINE_B", None, None

    monkeypatch.setattr(funnel_engine, "_optional_llm_refine_picks", offline)
    return verdict


def test_style_penalty_overlay_and_s_requirements(db, open_gate):
    market(db)
    last = prices(db, SLOW, active=False)
    strong = next(c for c in build_market_candidates(db, DAY, []) if c["symbol"] == LEADER)

    def evaluate(sym, ctx, style="short_mainline", direction="BULL"):
        return candidate_review._evaluate_candidate_quant(
            db,
            sym,
            {
                "catalyst_id": "c",
                "direction": direction,
                "score": 88,
                "title": "合同",
                "evidence_item_ids": ["r"],
            },
            style_mode=style,
            market_gate=GATE,
            trade_date=DAY,
            market_ctx=ctx,
        )

    slow = evaluate(SLOW, None)
    trend = evaluate(SLOW, None, "trend_leader")
    assert slow["quant_facts"]["price"] == last
    assert slow["grade"] in ("AVOID", "B") and slow["composite_score"] < 60
    assert any("短线弹性" in r for r in slow["risk_counterpoints"])
    assert trend["grade"] == "A" and trend["quant_score"] >= 60
    defensive_core = evaluate(SLOW, {"resonance_sector": "电力", "pullback_candidate": True})
    assert defensive_core["grade"] == "AVOID" and not select_balanced_picks([defensive_core])
    assert any("短线弹性" in r for r in defensive_core["risk_counterpoints"])
    pure = evaluate(LEADER, {**strong, "has_catalyst_resonance": False})
    dual = evaluate(LEADER, {**strong, "has_catalyst_resonance": True})
    assert pure["grade"] == "A" and not pure["auto_sync_eligible"]
    assert dual["grade"] == "S" and dual["auto_sync_eligible"]
    assert 82 <= dual["composite_score"] <= 94
    assert evaluate(LEADER, strong, direction="BEAR")["grade"] == "AVOID"
    open_gate.allow_new_buy = False
    assert evaluate(LEADER, strong)["grade"] != "S"
    open_gate.gate_passed = False
    assert evaluate(LEADER, strong)["grade"] == "AVOID"


@pytest.mark.parametrize("owner", ["", "member"])
async def test_run_unique_on_write_and_retry(db, open_gate, owner):
    market(db)
    prices(db, RADAR)
    for _ in range(2):
        result = await funnel_engine.run_hybrid_funnel(
            db,
            trade_date=DAY,
            run_id="retry",
            owner_user_id=owner,
            max_picks=2,
            raw_items=[item(symbols=[LEADER, LEADER.lower()]), item(2, title="设备订单", symbols=[LEADER])],
        )
        assert [p["symbol"] for p in result["picks"]] == [LEADER, RADAR]
    stored = db.fetchall_dicts("""SELECT symbol, quant_facts_json FROM intel_agent_picks
        WHERE run_id='retry' ORDER BY symbol""")
    assert [p["symbol"] for p in stored] == [LEADER, RADAR]
    assert [json.loads(p["quant_facts_json"])["has_catalyst_resonance"] for p in stored] == [True, False]
    assert any(c["event_type"] == "盘面主线驱动" for c in result["catalysts"])


async def test_targeted_query_never_turns_unrelated_strength_into_evidence(db, open_gate):
    market(db)
    prices(db, RADAR)
    for query, expected in [("600124 选股", [RADAR]), ("人形机器人", [LEADER]), ("600456", [])]:
        result = await funnel_engine.run_hybrid_funnel(
            db, trade_date=DAY, run_id=query, query=query, owner_user_id="member", raw_items=[]
        )
        assert [p["symbol"] for p in result["picks"]] == expected
        assert not any(p["quant_facts"]["has_catalyst_resonance"] for p in result["picks"])


def test_historical_duplicates_read_best_eligible_symbol(db):
    for i, owner in ((1, ""), (2, ""), (3, "other")):
        run = f"run{i}"
        db.execute(
            """INSERT INTO agent_runs(run_id,owner_user_id,trade_date,run_kind,status,finished_at)
            VALUES (?,?,?,'SCHEDULED_POSTMARKET','COMPLETED',?)""",
            [run, owner, DAY, f"{DAY} 12:0{i}:00"],
        )
        db.execute(
            """INSERT INTO intel_agent_catalysts(catalyst_id,run_id,trade_date,title,atlas_track_key)
            VALUES (?,?,?,'催化','t')""",
            [run, run, DAY],
        )
    db.executemany(
        """INSERT INTO intel_agent_picks
        (pick_id,run_id,trade_date,symbol,grade,composite_score,atlas_track_key)
        VALUES (?,?,?, ?,?,?,'t')""",
        [
            ("older", "run1", DAY, LEADER, "S", 82),
            ("low", "run2", DAY, LEADER, "A", 93),
            ("mid", "run2", DAY, LEADER.lower(), "S", 84),
            ("high", "run2", DAY, LEADER, "S", 88),
            ("private", "run3", DAY, LEADER, "S", 94),
        ],
    )
    views = [
        service.get_latest_briefings_bundle(db)["picks"],
        service.get_agent_run_detail(db, "run2")["picks"],
        service.get_review_ai_picks(db, user_id="", trade_date=DAY)["items"],
        service.get_atlas_catalyst_overlays(db, trade_date=DAY)["tracks"]["t"]["top_picks"],
    ]
    assert all([p["pick_id"] for p in items] == ["high"] for items in views)
    assert service.get_stock_agent_verdict(db, LEADER)["pick"]["pick_id"] == "high"


def setup_bars(db, sym, *, dip=False):
    sessions = recent_sessions(DAY, 20)
    prev, rows = 10, []
    for td in sessions:
        change = 0
        if td == sessions[-4] and dip:
            change = 10
        if td == DAY:
            change = -1.5 if dip else 4.2
        close = prev * (1 + change / 100)
        volume = (90 if dip else 160) if td == DAY else 100
        rows.append((td, sym, prev, max(prev, close), min(prev, close), close, prev, change, volume))
        prev = close
    db.executemany(
        """INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        VALUES (?,?,'样本',?,?,?,?,?,?,?,12)""",
        rows,
    )
    db.execute(
        """INSERT INTO limit_pool_history(trade_date,symbol,name,limit_type,is_break,limit_times)
           VALUES (?,?,'样本','u',FALSE,1)""", [sessions[-4] if dip else NEXT, sym],
    )


async def test_real_bar_setup_grades_and_persisted_evidence(db, open_gate):
    setup_bars(db, LEADER)
    setup_bars(db, RADAR, dip=True)
    db.execute(
        """INSERT INTO sector_universe_daily
           (trade_date,parent_sector_id,level,sector_code,sector_name,resonance_score,lifecycle_stage)
           VALUES (?,'lag1-v1:','CONCEPT','robot','机器人',90,'FERMENTING')""", [DAY],
    )
    db.execute(
        """INSERT INTO sector_member_map(trade_date,level,sector_code,sector_name,symbol)
           VALUES (?,'CONCEPT','KPL:robot','机器人',?)""", [DAY, LEADER],
    )
    result = await funnel_engine.run_hybrid_funnel(db, run_id="balanced", trade_date=DAY, raw_items=[])
    picks = {p["symbol"]: p for p in result["picks"]}
    assert set(picks) == {LEADER, RADAR}
    for symbol, setup, pct in [(LEADER, TREND, 4.2), (RADAR, DIP, -1.5)]:
        pick = picks[symbol]
        assert pick["grade"] == "A" and pick["composite_score"] >= 70
        facts = json.loads(db.fetch_scalar(
            "SELECT quant_facts_json FROM intel_agent_picks WHERE symbol=?", [symbol],
        ))
        assert facts["boards"] == 0 and facts["pct_chg"] == pct
        assert facts["setup_type"] == pick["setup_type"] == setup
        assert facts["setup_label"] and facts["setup_reason"]
        assert facts["had_recent_zt_5d"] == (symbol == RADAR)
        assert facts["candidate_sources"] == pick["quant_facts"]["market_sources"]
        assert pick["stop_price"] < pick["strike_low"] <= pick["strike_high"] < pick["target_price"]
        assert pick["rr_ratio"] > 0
    assert "主线首动·机器人" in picks[LEADER]["quant_facts"]["candidate_sources"]
    assert "强势分歧低吸" in picks[RADAR]["quant_facts"]["candidate_sources"]


@pytest.mark.parametrize("stage,cap", [
    ("启动", 2), ("ferment", 2), ("修复", 2), ("分歧", 1), ("climax", 1), ("待核验", 1),
    ("退潮", 0), ("冰点", 0), ("freezing", 0),
])
def test_no_relay_backfill_or_duplicate_symbols(stage, cap):
    rows = [
        {"symbol": f"60{i:04}.SH", "grade": "S", "composite_score": 99 - i, "quant_facts": {"boards": 1}}
        for i in range(10)
    ]
    assert len(select_balanced_picks(rows, emotion_stage=stage)) == cap
    rows.extend([
        {"symbol": f"00{i:04}.SZ", "grade": "A", "setup_type": DIP if i % 2 else TREND,
         "composite_score": 85 - i} for i in range(10)
    ])
    rows.extend([
        {"symbol": "000000.sz", "grade": "B", "composite_score": 100},
        {"symbol": "600202.SH", "grade": "AVOID", "composite_score": 100},
    ])
    chosen = select_balanced_picks(rows, emotion_stage=stage)
    assert len({p["symbol"] for p in chosen}) == len(chosen) == 8
    assert chosen == select_balanced_picks(list(reversed(rows)), emotion_stage=stage)
    assert all(p["grade"] in ("S", "A") for p in chosen)
    setups = [infer_setup_type(p) for p in chosen]
    assert setups.count(RELAY) == cap and setups.count(TREND) >= 3 and setups.count(DIP) >= 3


def test_overextended_boards_and_legacy_classification(db, open_gate):
    prices(db, LEADER)

    def scored(n):
        return candidate_review._evaluate_candidate_quant(
            db, LEADER, {"catalyst_id": "c", "score": 82}, style_mode="short_mainline",
            market_gate=GATE, trade_date=DAY, market_ctx={"boards": n, "resonance_sector": "机械"},
        )

    third, fourth = scored(3), scored(4)
    assert fourth["quant_score"] == third["quant_score"] - 10
    assert any("连板高度偏高" in s for s in fourth["risk_counterpoints"])
    assert fourth["strike_high"] < fourth["quant_facts"]["price"]
    assert infer_setup_type({"symbol": LEADER, "quant_facts": {"pct_chg": 9.7}}) == RELAY
    assert infer_setup_type({"symbol": "688100.SH", "pct_chg": 11}) == TREND
    assert infer_setup_type({"symbol": "300123.SZ", "pct_chg": 19.5}) == RELAY


def test_review_only_latest_shared_run_with_picks_and_legacy_fallback(db, monkeypatch):
    monkeypatch.setattr(service, "get_current_market_gate", lambda *a, **kw: {"emotion_stage": "分歧"})
    for i, owner in enumerate(("", "", "private", "")):
        db.execute(
            """INSERT INTO agent_runs(run_id,owner_user_id,trade_date,run_kind,status,finished_at)
               VALUES (?,?,?,'SCHEDULED_POSTMARKET','COMPLETED',?)""",
            [f"r{i}", owner, DAY, f"{DAY} 12:0{i}:00"],
        )
    for i, (run, facts) in enumerate([
        ("r0", {}), ("r1", {"boards": 2}), ("r1", {"pct_chg": 10}),
        ("r1", {"setup_type": DIP, "market_sources": ["强势分歧低吸"]}),
        ("r1", {"pct_chg": 4.2}), ("r2", {}),
    ]):
        db.execute(
            """INSERT INTO intel_agent_picks(pick_id,run_id,trade_date,symbol,grade,composite_score,quant_facts_json)
               VALUES (?,?,?,?,'A',?,?)""",
            [f"p{i}", run, DAY, f"60010{i}.SH", 90 - i, json.dumps(facts)],
        )
    review = ReviewPicks.model_validate(service.get_review_ai_picks(db, user_id="", trade_date=DAY))
    assert [p.pick_id for p in review.items] == ["p1", "p3", "p4"]
    assert [p.setup_type for p in review.items] == [RELAY, DIP, TREND]
    assert all(p.setup_reason and p.setup_label == p.quant_facts.setup_label for p in review.items)
    assert review.items[1].quant_facts.candidate_sources == ["强势分歧低吸"]
