"""Regression tests for R3: 3-island feedback evolution bridge & 3 new Trading Agent tools."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.strategy.repository import ensure_default_strategy_versions, list_strategy_versions
from app.domains.strategy.verification_service import sync_and_verify_strategy_arena
from app.domains.trading_agent.proposal_service import resolve_proposal
from app.domains.trading_agent.tool_registry import (
    TOOL_DISPLAY_LABELS,
    execute_tool_call,
    get_openai_tool_schemas,
)
from app.engines.strategy_arena.feedback_bridge import (
    AUCTION_STRATEGY_IDS,
    build_feedback_driven_mutations,
    load_evolution_feedback_context,
    summarize_feedback_attribution,
)
from app.engines.strategy_arena.models import STRATEGY_BY_ID
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.services.market_data_service import ensure_starter_directory
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty
from tests.strategy_evolution_samples import seed_breakout_samples

QUANT_API_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def r3_db(tmp_path):
    db = DuckDBClient(tmp_path / "r3_evo_loop.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    reset_redis_runtime(RedisRuntime(""))
    seed_database_if_empty(db, force=True)
    # Mirror application startup. Reading arena signals no longer populates the ticker whitelist.
    ensure_starter_directory(db)
    ensure_default_strategy_versions(db)
    yield db
    reset_redis_runtime(None)
    reset_db_singleton(None)
    db.close()


def _seed_three_island_feedback(db: DuckDBClient) -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    td = date(2026, 12, 9)
    # Island B: auction_calibration_bands with negative adjustment on 70_80 & positive sector edge
    db.execute(
        """
        INSERT INTO auction_calibration_bands
        (calib_id, as_of_date, band_key, sample_count, empirical_win_rate, band_adjust, dynamic_factor_weights_json, updated_at)
        VALUES ('cal_test_70_80', ?, '70_80', 35, 66.5, -8.5, '{"sector_edge_pct": 9.5, "sample_total": 90}', ?)
        """,
        [td, now],
    )
    # Island B: auction_ai_outcomes with T+0 big-loss samples
    for i, (t0, t1, meat) in enumerate([(-5.2, -3.1, False), (-4.6, -2.0, False), (3.2, 4.5, True)]):
        db.execute(
            """
            INSERT INTO auction_ai_outcomes
            (outcome_id, trade_date, symbol, entry_strategy, ai_prob, hunter_score, sector_score,
             t0_o2c_pct, t1_open_pct, t1_high_pct, t1_close_pct, is_t0_zt, is_big_meat, feature_vector_json, audited_at)
            VALUES (?, ?, ?, 'r08_weak_to_strong', 74.0, 72.0, 15, ?, 0.0, 1.0, ?, FALSE, ?, '{}', ?)
            """,
            [f"out_r3_{i}", td, f"60000{i}.SH", t0, t1, meat, now],
        )
    # Island C: agent_decision_ledger with 2 LOSS rows in 分歧 + 1 VETO_SAVED
    for i, (verdict, stage, outcome, t1c) in enumerate(
        [
            ("AUCTION_CONFIRM", "分歧", "LOSS", -5.8),
            ("BUY_PLAN", "分歧", "LOSS", -4.6),
            ("HARD_VETO", "退潮", "VETO_SAVED", -6.2),
        ]
    ):
        db.execute(
            """
            INSERT INTO agent_decision_ledger
            (decision_id, run_id, proposal_id, pick_id, user_id, market, trade_date,
             symbol, name, action_verdict, primary_persona, arbitration_rule_id, emotion_stage,
             ref_price, stop_price, audit_status, t1_close_pct, verdict_outcome, audit_note, created_at)
            VALUES (?, 'run_r3', '', '', '', 'CN_A', ?, ?, '测试股', ?, 'emotion_cycle', 'ARB_01', ?,
                    10.0, 9.2, 'T1_DONE', ?, ?, '实盘核验', ?)
            """,
            [f"dec_r3_{i}", td, f"00000{i}.SZ", verdict, stage, t1c, outcome, now],
        )
    # Island C: 2 active MISTAKE memories in 高潮
    for i in range(2):
        db.execute(
            """
            INSERT INTO agent_episodic_memories
            (memory_id, scope, user_id, market, source_decision_id, lesson_type,
             emotion_stage, index_regime, persona_id, pattern_tag, title, lesson_text,
             weight, is_active, trade_date, created_at)
            VALUES (?, 'PLATFORM', '', 'CN_A', ?, 'MISTAKE', '高潮', 'BULL', 'emotion_cycle', 'BUY_PLAN',
                    '高潮一致性追高吃面', '高潮一致加速禁止盲目接力', 1.3, TRUE, ?, ?)
            """,
            [f"mem_r3_{i}", f"dec_m_{i}", td, now],
        )


def test_feedback_bridge_loads_three_islands_and_drives_auction_and_ledger_mutations(r3_db: DuckDBClient) -> None:
    """Verify OLTP 3-island context loading, 4 auction strategy mutations & Chinese attribution."""
    _seed_three_island_feedback(r3_db)
    ctx = load_evolution_feedback_context(r3_db)

    assert len(ctx["negative_high_bands"]) == 1
    assert ctx["sector_edge_pct"] == 9.5
    assert ctx["auction_outcomes_total"] == 3
    assert ctx["ledger_veto_saved"] == 1
    assert ctx["ledger_loss_stages"]["diverge"]["count"] == 2
    assert ctx["mistake_memories_by_stage"]["climax"] == 2

    # All 4 auction strategies get calibration-driven + ledger-driven mutations
    for sid in AUCTION_STRATEGY_IDS:
        base_params = dict(STRATEGY_BY_ID[sid]["default_params"])
        muts = build_feedback_driven_mutations(sid, base_params, ctx)
        assert len(muts) >= 2, f"Expected ledger + calibration mutations for {sid}"
        titles = " ".join(m[0] for m in muts)
        assert "错题账本" in titles
        assert "校准偏移收紧" in titles

    attr = summarize_feedback_attribution("r08_weak_to_strong", ctx)
    assert "高估偏移 -8.5%" in attr["auction_calibration_note"]
    assert "分歧" in attr["ledger_mistake_note"]
    assert attr["evidence_counts"]["calibration_bands"] == 1
    assert attr["evidence_counts"]["active_mistake_memories"] == 2


def test_sync_and_verify_strategy_arena_never_auto_mutates_active_versions(r3_db: DuckDBClient) -> None:
    """Strict human-in-the-loop: evolution run ONLY writes PROPOSED rows and preserves ACTIVE versions."""
    _seed_three_island_feedback(r3_db)
    seed_breakout_samples(r3_db)
    before_active = {v["strategy_id"]: v["version_id"] for v in list_strategy_versions(r3_db, status_filter="ACTIVE")}

    res = sync_and_verify_strategy_arena(r3_db, days=25, run_evolution=True, force_rescan=True, hydrate_remote=False)
    assert res["ok"] is True

    after_active = {v["strategy_id"]: v["version_id"] for v in list_strategy_versions(r3_db, status_filter="ACTIVE")}
    assert after_active == before_active

    proposals = r3_db.fetchall_dicts("SELECT status, attribution_json FROM strategy_evolution_proposals")
    assert len(proposals) > 0
    for p in proposals:
        assert p["status"] == "PROPOSED"
        attr = json.loads(p["attribution_json"])
        assert "feedback_signals" in attr
        assert "evidence_counts" in attr["feedback_signals"]


def test_r3_three_new_agent_tools_and_human_in_the_loop_guards(r3_db: DuckDBClient) -> None:
    """Verify get_strategy_arena_signals, propose_risk_book_slot & propose_strategy_evolution_shadow."""
    schemas = get_openai_tool_schemas("CN_A")
    tool_names = {s["function"]["name"] for s in schemas}
    for expected in (
        "get_strategy_arena_signals",
        "propose_risk_book_slot",
        "propose_strategy_evolution_shadow",
    ):
        assert expected in tool_names
        assert expected in TOOL_DISPLAY_LABELS

    sym = r3_db.fetch_scalar(
        "SELECT MIN(symbol) FROM daily_quotes WHERE close > 0 AND symbol IN (SELECT symbol FROM stock_directory)"
    )
    assert sym, "Expected a quoted symbol in the startup directory"
    user_id = f"usr_{uuid.uuid4().hex[:8]}"
    bull_gate = {
        "emotion_stage": "主升",
        "arbitration_rule_id": "ARB_04_MAIN_UP_SMALL_MID_CAPITAL",
        "position_cap_pct": 50,
        "single_pos_cap_pct": 20,
        "allow_new_buy": True,
    }
    bear_gate = {
        "emotion_stage": "退潮",
        "arbitration_rule_id": "ARB_01_BEAR_OR_EBB_LOCKDOWN",
        "position_cap_pct": 0,
        "single_pos_cap_pct": 0,
        "allow_new_buy": False,
    }

    # 1. Read-only get_strategy_arena_signals
    sig_res, sig_prop = execute_tool_call(
        r3_db,
        tool_name="get_strategy_arena_signals",
        arguments={"strategy_id": "resonance", "limit": 5},
        user_id=user_id,
        run_id="run_t1",
        market_gate=bull_gate,
    )
    assert sig_prop is None
    assert "strategies" in sig_res and len(sig_res["strategies"]) > 0
    assert all("exit_mode_label" in s for s in sig_res["strategies"])

    # 2. propose_risk_book_slot blocked by Layer-1 allow_new_buy=False
    blk_res, blk_prop = execute_tool_call(
        r3_db,
        tool_name="propose_risk_book_slot",
        arguments={"symbol": sym, "planned_pct": 15, "rationale": "试错槽位"},
        user_id=user_id,
        run_id="run_t2",
        market_gate=bear_gate,
    )
    assert blk_res.get("blocked") is True
    assert "风控红线" in blk_res["reason"]
    assert blk_prop is None

    # 3. propose_risk_book_slot anchors hallucinated price & writes to fresh user_risk_book via MODIFY_ACCEPT
    rb_res, rb_prop = execute_tool_call(
        r3_db,
        tool_name="propose_risk_book_slot",
        arguments={"symbol": sym, "theme": "算力主线", "strike_low": 9999.0, "planned_pct": 45, "rationale": "回踩低吸槽位"},
        user_id=user_id,
        run_id="run_t3",
        market_gate=bull_gate,
    )
    assert rb_prop is not None, rb_res.get("reason")
    assert rb_prop["proposal_type"] == "RISK_BOOK_PLAN"
    assert rb_prop["payload"]["planned_pct"] == 20  # clamped to single_pos_cap_pct
    assert rb_prop["payload"]["strike_low"] < 9999.0  # anchored against spot price

    resolved_rb = resolve_proposal(
        r3_db,
        proposal_id=rb_prop["proposal_id"],
        user_id=user_id,
        decision="MODIFY_ACCEPT",
        payload_override={"planned_pct": 12},
        role="trader",
    )
    assert resolved_rb["status"] == "MODIFIED_ACCEPTED"
    assert resolved_rb["target_ref_id"] == "slot_0"
    rb_row = r3_db.fetchone_dict("SELECT slots_json FROM user_risk_book WHERE user_id = ?", [user_id])
    assert rb_row is not None
    slots = json.loads(rb_row["slots_json"])
    assert slots[0]["symbol"] == sym.upper()
    assert slots[0]["planned_pct"] == 12.0

    # 4. propose_strategy_evolution_shadow: rejects unknown strategy, requires admin & stays PROPOSED
    bad_evo, bad_prop = execute_tool_call(
        r3_db,
        tool_name="propose_strategy_evolution_shadow",
        arguments={"strategy_id": "unknown_xyz", "title": "bad", "rationale": "bad", "proposed_params": {"a": 1}},
        user_id=user_id,
        run_id="run_t4",
        market_gate=bull_gate,
    )
    assert bad_evo.get("blocked") is True
    assert bad_prop is None

    blocked, proposal = execute_tool_call(
        r3_db, tool_name="propose_strategy_evolution_shadow", user_id="", run_id="run_public",
        arguments={"strategy_id": "r08_weak_to_strong", "proposed_params": {"min_sector_score": 16}},
        market_gate=bull_gate,
    )
    assert blocked["blocked"] and proposal is None
    before_active = {v["strategy_id"]: v["version_id"] for v in list_strategy_versions(r3_db, status_filter="ACTIVE")}
    evo_res, evo_prop = execute_tool_call(
        r3_db,
        tool_name="propose_strategy_evolution_shadow",
        arguments={
            "strategy_id": "r08_weak_to_strong",
            "title": "收严弱转强主线强度至16",
            "rationale": "竞价校准显示高开弱板块大面率偏高",
            "proposed_params": {"min_sector_score": 16, "max_open_pct": 4.2},
            "diff_items": [{"field": "主线题材强度", "old": "≥14", "new": "≥16"}],
        },
        user_id="",
        platform_admin=True,
        run_id="run_t5",
        market_gate=bull_gate,
    )
    assert evo_prop is not None
    assert evo_prop["proposal_type"] == "STRATEGY_EVOLUTION"

    with pytest.raises(HTTPException) as exc_info:
        resolve_proposal(r3_db, proposal_id=evo_prop["proposal_id"], user_id=user_id, decision="ACCEPT", role="trader")
    assert exc_info.value.status_code == 403

    admin_res = resolve_proposal(
        r3_db,
        proposal_id=evo_prop["proposal_id"],
        user_id="admin-r3",
        decision="ACCEPT",
        role="admin",
    )
    assert admin_res["status"] == "ACCEPTED"
    ev_row = r3_db.fetchone_dict(
        "SELECT status, strategy_id FROM strategy_evolution_proposals WHERE proposal_id = ?",
        [admin_res["target_ref_id"]],
    )
    assert ev_row == {"status": "PROPOSED", "strategy_id": "r08_weak_to_strong"}
    after_active = {v["strategy_id"]: v["version_id"] for v in list_strategy_versions(r3_db, status_filter="ACTIVE")}
    assert after_active == before_active


def test_r3_modified_modules_stay_under_500_lines() -> None:
    for rel in (
        "app/engines/strategy_arena/feedback_bridge.py",
        "app/engines/strategy_arena/evolution.py",
        "app/domains/trading_agent/tool_registry.py",
        "app/domains/trading_agent/tool_readers.py",
        "app/domains/trading_agent/tool_schemas.py",
    ):
        line_cnt = len((QUANT_API_ROOT / rel).read_text(encoding="utf-8").splitlines())
        assert line_cnt < 500, f"{rel} exceeds 500 lines ({line_cnt})"

def test_personal_examples_never_feed_shared_analytics_or_implicit_model_context(r3_db, monkeypatch):
    import asyncio

    from app.domains.trading_agent import copilot_bridge
    from app.domains.trading_agent import ledger_memory_service as ledger
    from app.engines.unified_selection import scorer
    from app.engines.unified_selection.scorer import build_layer3_overlay

    fixed = datetime(2026,12,10,10)
    monkeypatch.setattr(copilot_bridge, "now_cn", lambda: fixed)
    monkeypatch.setattr(scorer, "now_cn", lambda: fixed)
    db = r3_db
    _seed_three_island_feedback(db)
    db.execute("UPDATE agent_decision_ledger SET user_id='owner' WHERE decision_id IN ('dec_r3_0','dec_r3_2')")
    db.execute("UPDATE agent_episodic_memories SET scope='USER',user_id='owner',title='私人000000',source_decision_id='dec_r3_0' WHERE memory_id='mem_r3_0'")
    db.execute("UPDATE agent_episodic_memories SET title='公开000000',source_decision_id='dec_r3_1' WHERE memory_id='mem_r3_1'")
    feedback = load_evolution_feedback_context(db)
    assert feedback["ledger_veto_saved"] == 0
    assert feedback["ledger_loss_stages"]["diverge"]["count"] == 1
    assert feedback["mistake_memories_by_stage"]["climax"] == 1
    assert len(ledger.list_episodic_memories(db,user_id="owner")) == 2
    assert [r["title"] for r in ledger.list_episodic_memories(db,user_id="another")] == ["公开000000"]
    assert [r["title"] for r in copilot_bridge._load_top_memories(db,"高潮")] == ["公开000000"]
    today = fixed.date().isoformat()
    overlay = build_layer3_overlay(db,"000000.SZ",trade_date=today,user_id="owner")
    assert overlay.personal_memory_alerts == ["公开复盘 · 公开000000"]
    replay = build_layer3_overlay(db,"000000.SZ",trade_date="2026-12-09",user_id="owner")
    assert not replay.personal_memory_alerts
    # Even a legacy public row linked to a personal decision must not be enriched.
    db.execute("UPDATE agent_episodic_memories SET source_decision_id='dec_r3_2' WHERE memory_id='mem_r3_1'")
    monkeypatch.setattr(ledger,"resolve_llm_for_tier",lambda *a,**k: (None,None,True))
    monkeypatch.setattr(ledger,"should_degrade_llm_for_budget",lambda *a,**k:(False,{}))
    monkeypatch.setattr(ledger.httpx,"AsyncClient",lambda *a,**k:pytest.fail("Unexpected model request"))
    assert asyncio.run(ledger.enrich_postmarket_memories_with_llm(db))["enriched"] == 0
