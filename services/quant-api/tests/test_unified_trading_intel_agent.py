"""Offline Deterministic Golden Eval & Integration Tests for Unified Trading & Intel Agent (ADR-004 + ADR-005).

Zero external network dependencies: validates all 10 hard safety, risk-gate, anti-hallucination,
silent auto-sync anti-clobber, multi-tenant isolation, ledger settlement & anti-drift invariants.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient

from app.auth.security import AuthUser, create_access_token, hash_password
from app.config import DEFAULT_SCHEMA_PATH, get_settings
from app.connectors.research_sources.base import evaluate_materiality
from app.domains.membership.entitlement import get_monthly_research_pool_count
from app.domains.membership.plans_service import ensure_default_plans_seeded
from app.domains.trading_agent.daily_orchestrator import run_scheduled_slot
from app.domains.trading_agent.ledger_memory_service import (
    extract_episodic_memories_from_settled,
    get_ledger_scorecard,
    record_decision_ledger_entry,
    settle_pending_ledger_entries,
)
from app.domains.trading_agent.mapper_service import map_text_to_atlas_tracks
from app.domains.trading_agent.personas_loader import (
    evaluate_hard_risk_gate,
    load_distilled_personas,
)
from app.domains.trading_agent.sync_service import (
    DEFAULT_AI_WATCHLIST_GROUP,
    sync_s_grade_picks_for_user,
)
from app.domains.trading_agent.tool_registry import create_validated_proposal
from app.infra.redis_client import reset_redis_runtime
from app.main import create_app
from app.services.market_data_service import ensure_starter_directory
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def _make_user(db: DuckDBClient, username: str, role: str = "trader") -> tuple[str, str]:
    uid = f"u_{uuid.uuid4().hex[:10]}"
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        """
        INSERT INTO users (user_id, username, password_hash, display_name, role, status, token_version, created_at)
        VALUES (?, ?, ?, ?, ?, 'active', 1, ?)
        """,
        [uid, username, hash_password("TestPass123!"), username, role, now],
    )
    tok = create_access_token(
        AuthUser(user_id=uid, username=username, display_name=username, role=role),
        get_settings(),
        token_version=1,
        session_id=f"sid_{uid}",
    )
    return uid, tok


@pytest.fixture
def isolated_db(tmp_path) -> DuckDBClient:
    reset_redis_runtime(None)
    db = DuckDBClient(tmp_path / "agent_eval.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    ensure_default_plans_seeded(db)
    ensure_starter_directory(db)
    seed_database_if_empty(db, force=True)
    yield db
    reset_db_singleton(None)
    reset_redis_runtime(None)


@pytest.fixture
def client(public_workspace, isolated_db: DuckDBClient):
    app_inst = create_app()
    with TestClient(app_inst) as tc:
        yield tc


def test_golden_01_bear_ebb_lockdown_and_proposal_veto(isolated_db: DuckDBClient) -> None:
    """Golden 1: Bear/Ebb regime enforces ARB_01 (cap <= 20%) and blocks new buy proposals."""
    gate = evaluate_hard_risk_gate(
        emotion_stage="退潮",
        index_regime="单边熊市破位",
        capital_tier="MID",
        dt_cnt=24,
        break_rate=48.0,
    )
    assert gate["arbitration_rule_id"] == "ARB_01_BEAR_OR_EBB_LOCKDOWN"
    assert gate["position_cap_pct"] <= 20
    assert gate["allow_new_buy"] is False
    assert len(gate["hard_vetoes"]) >= 1

    uid, _ = _make_user(isolated_db, "trader_bear")
    res = create_validated_proposal(
        isolated_db,
        run_id="run_test",
        user_id=uid,
        proposal_type="BATTLE_PLAN_UPSERT",
        symbol="300502.SZ",
        title="逆势抄底",
        rationale="尝试水下反核",
        payload={"symbol": "300502.SZ", "planned_pct": 40},
        market_gate=gate,
    )
    assert res.get("blocked") is True


def test_golden_02_anomaly_10d_redline_and_auction_trap() -> None:
    """Golden 2: 10d >= 75% anomaly redline triggers ARB_02 hard veto; >= +6% auction triggers trap warning."""
    gate_anom = evaluate_hard_risk_gate(
        emotion_stage="主升",
        index_regime="双指数多头",
        stock_ret_10d=82.5,
        anomaly_risk="DANGER",
        anomaly_room_pct=8.0,
    )
    assert gate_anom["arbitration_rule_id"] == "ARB_02_CLIMAX_SELL_CONSENSUS"
    assert gate_anom["allow_new_buy"] is False
    assert any("异动红线" in v for v in gate_anom["hard_vetoes"])

    gate_auc = evaluate_hard_risk_gate(
        emotion_stage="主升",
        index_regime="双指数多头",
        auction_open_pct=7.5,
    )
    assert gate_auc["allow_new_buy"] is False
    assert any("过度一致" in v for v in gate_auc["hard_vetoes"])

    gate_r08 = evaluate_hard_risk_gate(
        emotion_stage="主升",
        index_regime="双指数多头",
        auction_open_pct=2.8,
    )
    assert gate_r08["allow_new_buy"] is True


def test_golden_03_overseas_catalyst_maps_to_exact_atlas_track() -> None:
    """Golden 3: Overseas English tech headlines deterministically map to curated A-share Atlas tracks."""
    matches = map_text_to_atlas_tracks(
        "NVIDIA Blackwell GB200 liquid cooling datacenter rack demand surges with 800G CPO optical modules"
    )
    assert len(matches) >= 1
    assert matches[0]["track_key"] == "ai_compute_rack"
    assert len(matches[0]["core_stocks"]) >= 1

    robot_matches = map_text_to_atlas_tracks("Tesla Optimus humanoid robot actuator mass production milestone")
    assert any(m["track_key"] == "humanoid_robot" for m in robot_matches)


def test_golden_04_688_300_never_misclassified_as_metaphysics() -> None:
    """Golden 4: Exchange prefixes 688/300 are strictly excluded from metaphysics alerts."""
    from app.engines.driver_attribution import attribute_stock_drivers

    drv_688 = attribute_stock_drivers(symbol="688256.SH", name="寒武纪", has_hard_tech_orders=True, consec_boards=1)
    drv_300 = attribute_stock_drivers(symbol="300502.SZ", name="新易盛", has_hard_tech_orders=True, consec_boards=1)
    m688 = int(getattr(drv_688, "meta_pct", 0) or (drv_688.get("meta_pct", 0) if isinstance(drv_688, dict) else 0))
    m300 = int(getattr(drv_300, "meta_pct", 0) or (drv_300.get("meta_pct", 0) if isinstance(drv_300, dict) else 0))
    assert m688 < 30
    assert m300 < 30


def test_golden_05_anti_hallucination_whitelist_and_price_clamp(isolated_db: DuckDBClient) -> None:
    """Golden 5: Unknown tickers blocked; wildly hallucinated LLM prices clamped to real K-line anchors."""
    uid, _ = _make_user(isolated_db, "trader_clamp")
    open_gate = evaluate_hard_risk_gate(emotion_stage="主升", index_regime="双指数多头", capital_tier="MID")

    bad_sym = create_validated_proposal(
        isolated_db,
        run_id="run_x",
        user_id=uid,
        proposal_type="BATTLE_PLAN_UPSERT",
        symbol="999999.SH",
        title="幻觉标的",
        rationale="不存在的股票",
        payload={"symbol": "999999.SH"},
        market_gate=open_gate,
    )
    assert bad_sym.get("blocked") is True

    # Real stock from seeded directory with absurd hallucinated price & over-cap position
    row = isolated_db.fetchone_dict("SELECT symbol FROM stock_directory LIMIT 1")
    assert row is not None
    sym = str(row["symbol"])
    good = create_validated_proposal(
        isolated_db,
        run_id="run_x",
        user_id=uid,
        proposal_type="BATTLE_PLAN_UPSERT",
        symbol=sym,
        title="正常标的",
        rationale="真实量价回踩",
        payload={"symbol": sym, "strike_low": 99999.0, "stop_price": 0.001, "planned_pct": 95},
        market_gate=open_gate,
    )
    assert not good.get("blocked")
    assert good["payload"]["strike_low"] < 5000.0
    assert good["payload"]["planned_pct"] <= open_gate["single_pos_cap_pct"]


@pytest.mark.asyncio
async def test_golden_06_offline_zero_key_postmarket_and_intraday_gate(demo_market_data, monkeypatch, isolated_db: DuckDBClient) -> None:
    """Golden 6: Full offline zero-key Engine B postmarket run succeeds; noise intraday skips LLM."""
    # The demo seed has only daily quotes. Supply a dated snapshot for the execution eligibility check.
    isolated_db.execute("""
        INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        SELECT trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,
               turnover_yi*1000000/NULLIF(close,0),turnover_yi FROM daily_quotes
    """)
    from app.domains.market import sessions
    from app.domains.trading_agent.daily_orchestrator import _latest_db_trade_date

    day = _latest_db_trade_date(isolated_db)
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime.fromisoformat(day + "T17:30:00+08:00"))
    res = await run_scheduled_slot(
        isolated_db,
        trade_date=day,
        slot_kind="POSTMARKET_1730",
        offline_only=True,
        bypass_lock=True,
    )
    assert res["slot_kind"] == "POSTMARKET_1730"
    assert res["catalysts_count"] >= 1
    assert res["picks_count"] >= 1
    assert isolated_db.fetch_scalar("SELECT COUNT(*) FROM agent_decision_ledger") == 0

    # Verify materiality gate rejects pure noise headline
    score, passed, _ = evaluate_materiality("早安：今日交易所例行提示", "无重大事项")
    assert passed is False
    assert score < 55


def test_golden_07_silent_auto_sync_anti_clobber_quota_exempt_and_rolling_archive(isolated_db: DuckDBClient) -> None:
    """Golden 7: S-grade auto-sync preserves manual groups, exempts manual quota, and archives stale AI_PENDING."""
    uid, _ = _make_user(isolated_db, "trader_sync")
    demo_uid, _ = _make_user(isolated_db, "demo")

    syms = [str(r["symbol"]) for r in isolated_db.fetchall_dicts("SELECT symbol FROM stock_directory LIMIT 3")]
    assert len(syms) >= 2
    manual_sym, auto_sym = syms[0], syms[1]

    # User manually owns `manual_sym` in a custom group `核心持仓`
    now = datetime.now(UTC).replace(tzinfo=None)
    isolated_db.execute(
        """
        INSERT INTO user_watchlists (user_id, market, asset_class, symbol, group_name, origin_type, created_at)
        VALUES (?, 'CN_A', 'EQUITY', ?, '核心持仓', 'MANUAL', ?)
        """,
        [uid, manual_sym, now],
    )

    # Seed two S-grade picks for Day 1
    day1 = date(2026, 12, 1)
    day2 = date(2026, 12, 2)
    run1 = "run_day1"
    for idx, sym in enumerate((manual_sym, auto_sym)):
        isolated_db.execute(
            """
            INSERT INTO intel_agent_picks (
                pick_id, run_id, catalyst_id, market, trade_date, symbol, name, industry,
                style_mode, grade, composite_score, quant_score, catalyst_score,
                conviction_summary, bull_points_json, risk_counterpoints_json, quant_facts_json,
                strike_low, strike_high, stop_price, target_price, rr_ratio,
                auto_sync_eligible, created_at
            ) VALUES (?, ?, '', 'CN_A', ?, ?, ?, '硬科技', 'short_mainline', 'S', ?, 85, 85, '强催化', '[]', '[]', '{}', 10, 11, 9, 13, 2.5, TRUE, ?)
            """,
            [f"pk_d1_{idx}", run1, day1, sym, f"标的{idx}", 90 - idx, now],
        )

    # Demo account MUST be skipped
    demo_res = sync_s_grade_picks_for_user(isolated_db, user_id=demo_uid, run_id=run1, trade_date=day1.isoformat())
    assert demo_res["skipped"] is True

    # A profile created by the old implicit defaults cannot authorize a write.
    from app.domains.trading_agent.profile_service import update_trading_profile

    isolated_db.execute("INSERT INTO user_trading_profiles(user_id,auto_sync_enabled) VALUES (?,TRUE)", [uid])
    before = sync_s_grade_picks_for_user(isolated_db, user_id=uid, run_id=run1, trade_date=day1.isoformat())
    assert before["skipped"] and not isolated_db.fetch_scalar(
        "SELECT COUNT(*) FROM user_watchlists WHERE user_id=? AND symbol=?", [uid, auto_sym],
    )
    update_trading_profile(isolated_db, uid, {
        "auto_sync_enabled":True, "sync_confirmed":True, "sync_watchlist":True, "sync_research_pool":True,
    })
    for run_id, td in [(run1,day1), ("run_day2",day2)]:
        isolated_db.execute(
            """INSERT INTO agent_runs(run_id,trade_date,run_kind,status,finished_at)
               VALUES (?,?,'SCHEDULED_POSTMARKET','COMPLETED',?)""",
            [run_id,td,datetime.now(UTC).replace(tzinfo=None)],
        )

    # Real user sync on Day 1
    res1 = sync_s_grade_picks_for_user(isolated_db, user_id=uid, run_id=run1, trade_date=day1.isoformat())
    assert res1["skipped"] is False
    assert res1["watchlist_added"] == 1  # only auto_sym added; manual_sym untouched!

    # Anti-clobber: manual_sym MUST still belong to `核心持仓` and `MANUAL`
    wl_manual = isolated_db.fetchone_dict(
        "SELECT group_name, origin_type FROM user_watchlists WHERE user_id = ? AND symbol = ?",
        [uid, manual_sym],
    )
    assert wl_manual is not None
    assert wl_manual["group_name"] == "核心持仓"
    assert wl_manual["origin_type"] == "MANUAL"

    wl_auto = isolated_db.fetchone_dict(
        "SELECT group_name, origin_type FROM user_watchlists WHERE user_id = ? AND symbol = ?",
        [uid, auto_sym],
    )
    assert wl_auto is not None
    assert wl_auto["group_name"] == DEFAULT_AI_WATCHLIST_GROUP
    assert wl_auto["origin_type"] == "AGENT_AUTO"

    # Quota exemption: auto-synced entries MUST NOT consume user's manual research pool monthly count!
    assert get_monthly_research_pool_count(isolated_db, uid) == 0

    # Day 2 sync: stale unconfirmed AI_PENDING from Day 1 MUST auto-archive to AI_ARCHIVED
    sync_s_grade_picks_for_user(isolated_db, user_id=uid, run_id="run_day2", trade_date=day2.isoformat())
    meta_after = isolated_db.fetchone_dict(
        "SELECT plan_status FROM user_battle_plan_meta WHERE user_id = ? AND symbol = ?",
        [uid, auto_sym],
    )
    assert meta_after is not None
    assert meta_after["plan_status"] == "AI_ARCHIVED"


def test_golden_08_multi_tenant_isolation_rbac_and_secret_redaction(
    client: TestClient, isolated_db: DuckDBClient
) -> None:
    """Golden 8: Strict tenant isolation, admin RBAC, and zero search-key plaintext echo."""
    uid_a, tok_a = _make_user(isolated_db, "alice_trader", role="trader")
    uid_b, tok_b = _make_user(isolated_db, "bob_trader", role="trader")
    _, tok_admin = _make_user(isolated_db, "super_admin", role="admin")

    # Non-admin blocked from admin ops config
    r_denied = client.get("/api/v1/admin/ops/agent-config", headers={"Authorization": f"Bearer {tok_a}"})
    assert r_denied.status_code == 403

    # Admin updates Bocha/Tavily keys -> response MUST NOT echo plaintext secrets!
    r_upd = client.put(
        "/api/v1/admin/ops/agent-config",
        headers={"Authorization": f"Bearer {tok_admin}"},
        json={
            "bocha_api_key": "sk-bocha-ultra-secret-999",
            "tavily_api_key": "tvly-secret-888",
            "fast_model": "deepseek-chat",
            "reasoning_model": "deepseek-reasoner",
            "max_daily_auto_picks": 4,
        },
    )
    assert r_upd.status_code == 200
    body_txt = r_upd.text
    assert "sk-bocha-ultra-secret-999" not in body_txt
    assert "tvly-secret-888" not in body_txt
    data = r_upd.json()
    assert data["search"]["bocha_configured"] is True
    assert data["search"]["tavily_configured"] is True
    assert data["policy"]["max_daily_auto_picks"] == 4

    # Proposal tenant isolation: Bob cannot resolve Alice's proposal
    open_gate = evaluate_hard_risk_gate(emotion_stage="主升", index_regime="双指数多头")
    sym = str(isolated_db.fetchone_dict("SELECT symbol FROM stock_directory LIMIT 1")["symbol"])
    prop = create_validated_proposal(
        isolated_db,
        run_id="run_iso",
        user_id=uid_a,
        proposal_type="BATTLE_PLAN_UPSERT",
        symbol=sym,
        title="Alice计划",
        rationale="测试隔离",
        payload={"symbol": sym, "planned_pct": 15},
        market_gate=open_gate,
    )
    r_bob = client.post(
        f"/api/v1/trading-agent/proposals/{prop['proposal_id']}/resolve",
        headers={"Authorization": f"Bearer {tok_b}"},
        json={"decision": "ACCEPT"},
    )
    assert r_bob.status_code == 403

    # Alice confirms an independent first version without touching existing pool records
    r_alice = client.post(
        f"/api/v1/trading-agent/proposals/{prop['proposal_id']}/resolve",
        headers={"Authorization": f"Bearer {tok_a}"},
        json={"decision": "ACCEPT"},
    )
    assert r_alice.status_code == 200
    assert r_alice.json()["status"] == "ACCEPTED"
    assert r_alice.json()["target_ref_id"].startswith("book:")
    assert isolated_db.fetch_scalar("SELECT COUNT(*) FROM user_plan_versions WHERE user_id=?", [uid_a]) == 1
    assert uid_b != uid_a


def test_golden_09_ledger_settlement_avoidance_rate_and_anti_drift(isolated_db: DuckDBClient) -> None:
    """Golden 9: T+1 settlement accurately scores WIN / LOSS / VETO_SAVED & episodic memories never mutate ARB rules."""
    arb_before = json.dumps(load_distilled_personas()["arbitration_tree"], sort_keys=True, ensure_ascii=False)

    # Insert deterministic 2-day quotes for 2 symbols
    d0 = date(2026, 11, 20)
    d1 = date(2026, 11, 23)  # Session after Friday
    sym_veto = "600410.SH"
    sym_loss = "300502.SZ"
    isolated_db.execute(
        """
        INSERT OR REPLACE INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES
        (?, ?, '测试避坑', 9.9, 10.0, 9.2, 9.3, 10.0, -7.0, 100000, 5.0),
        (?, ?, '测试吃面', 19.8, 19.9, 18.6, 18.8, 20.0, -6.0, 100000, 8.0)
        """,
        [d1, sym_veto, d1, sym_loss],
    )

    record_decision_ledger_entry(
        isolated_db,
        run_id="run_l",
        trade_date=d0.isoformat(),
        symbol=sym_veto,
        name="测试避坑",
        action_verdict="HARD_VETO",
        arbitration_rule_id="ARB_02_CLIMAX_SELL_CONSENSUS",
        emotion_stage="高潮一致",
        ref_price=10.0,
    )
    record_decision_ledger_entry(
        isolated_db,
        run_id="run_l",
        trade_date=d0.isoformat(),
        symbol=sym_loss,
        name="测试吃面",
        action_verdict="BUY_PLAN",
        arbitration_rule_id="ARB_04_MAIN_UP_SMALL_MID_CAPITAL",
        emotion_stage="主升",
        ref_price=20.0,
    )

    s_res = settle_pending_ledger_entries(isolated_db)
    assert s_res["settled_t1"] >= 2

    card = get_ledger_scorecard(isolated_db)
    assert card["veto_saved_count"] >= 1
    assert card["veto_avoidance_rate_pct"] == 100.0

    m_res = extract_episodic_memories_from_settled(isolated_db)
    assert m_res["memories_created"] >= 2

    # Anti-drift invariant: ARB_01~05 tree MUST remain byte-identical!
    arb_after = json.dumps(load_distilled_personas()["arbitration_tree"], sort_keys=True, ensure_ascii=False)
    assert arb_before == arb_after
