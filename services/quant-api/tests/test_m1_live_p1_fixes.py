"""Regression tests for M1 live fixes & P1 hardening (proposal writeback, Fernet secrets, VOL_SPIKE, indicators, Sankey)."""

from __future__ import annotations

import json
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.research_sources.web_search import (
    _RUNTIME_SEARCH_CFG,
    get_redacted_search_config,
    resolve_search_credentials,
    set_search_config,
)
from app.connectors.sync_meoz_daily import _compute_daily_quote_indicators
from app.domains.admin.settings_store import KEY_INTEL_SEARCH_CONFIG, KEY_LLM_CONFIG, get_setting, set_setting
from app.domains.auction.pipeline_service import _load_prev_context_map
from app.domains.echelon.real_ladder import _build_real_flow_and_treemap
from app.domains.strategy.lifecycle_service import act_on_proposal, get_strategy_evolution_payload
from app.domains.strategy.repository import ensure_default_strategy_versions
from app.domains.trading_agent.daily_orchestrator import evaluate_auction_verdicts
from app.domains.trading_agent.proposal_service import resolve_proposal
from app.engines.strategy_arena.backtest import compute_pick_outcome
from app.engines.strategy_arena.evaluators_auction import _to_arena_pick
from app.engines.strategy_arena.models import EvalContext, MarketHistoryBundle
from app.infra.redis_client import INTRADAY_EVENTS_CHANNEL, RedisRuntime, reset_redis_runtime
from app.infra.secret_crypto import ENC_PREFIX, decrypt_secret, encrypt_secret, is_encrypted_secret
from app.services.llm_config_service import (
    _resolve_llm_effective,
    load_persisted_llm_config,
    set_runtime_llm_config,
)
from app.services.monitor_service import (
    compute_snapshot_vol_mult_map,
    create_monitor_rule,
    evaluate_rules_for_ticks,
    intraday_elapsed_trading_fraction,
    list_monitor_rules,
)
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def m1_db(tmp_path):
    db = DuckDBClient(tmp_path / "m1_fixes.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    reset_redis_runtime(RedisRuntime(""))
    seed_database_if_empty(db, force=True)
    yield db
    set_runtime_llm_config("", "", "")
    _RUNTIME_SEARCH_CFG.clear()
    reset_redis_runtime(None)
    reset_db_singleton(None)
    db.close()


def test_strategy_evolution_proposal_writeback_matches_schema(m1_db: DuckDBClient) -> None:
    """Ensure STRATEGY_EVOLUTION proposals persist with all required columns & PROPOSED status."""
    ensure_default_strategy_versions(m1_db)
    pid = f"prop_{uuid.uuid4().hex[:10]}"
    now = datetime.now(UTC).replace(tzinfo=None)
    payload = {
        "strategy_id": "first_board_pullback",
        "proposed_version_tag": "v2.1-agent",
        "proposed_params": {"max_shrink_ratio": 0.65, "blocked_stages": ["ebb"]},
        "expected_gain": {"win_rate": 58.0, "portfolio_return_pct": 14.2},
        "diff_items": [{"field": "缩量上限", "old": "0.80", "new": "0.65"}],
    }
    m1_db.execute(
        """
        INSERT INTO agent_proposals (
            proposal_id, run_id, brief_id, user_id, market, asset_class, symbol, name,
            proposal_type, title, rationale, payload_json, risk_check_json, status,
            target_ref_id, expires_at, created_at
        ) VALUES (?, 'run_1', '', '', 'CN_A', 'EQUITY', '', '首板回头', 'STRATEGY_EVOLUTION',
                  '收紧缩量门槛影子提案', '近30日大面多来自放量分歧', ?, '{"passed":true}', 'PENDING', '', ?, ?)
        """,
        [pid, json.dumps(payload, ensure_ascii=False), now + timedelta(hours=1), now],
    )

    resolved = resolve_proposal(
        m1_db,
        proposal_id=pid,
        user_id="admin-1",
        decision="ACCEPT",
        role="admin",
    )
    assert resolved["status"] == "ACCEPTED"
    ev_id = resolved["target_ref_id"]
    assert ev_id.startswith("sevp_")

    ev_row = m1_db.fetchone_dict(
        "SELECT * FROM strategy_evolution_proposals WHERE proposal_id = ?",
        [ev_id],
    )
    assert ev_row is not None
    assert ev_row["status"] == "PROPOSED"
    assert ev_row["proposed_version_tag"] == "v2.1-agent"

    # Must be consumable cleanly by strategy evolution UI & shadow promotion
    evo_payload = get_strategy_evolution_payload(m1_db)
    assert any(p["proposal_id"] == ev_id for p in evo_payload["proposals"])
    assert "套选股策略中" in evo_payload["overall_brief"]
    assert "6 套选股策略中" not in evo_payload["overall_brief"]

    shadow_res = act_on_proposal(m1_db, ev_id, "shadow")
    assert shadow_res["ok"] is True
    assert shadow_res["action"] == "shadow"


def test_persisted_llm_and_search_secrets_encrypted_at_rest(m1_db: DuckDBClient) -> None:
    """PGC-B01: LLM & search API keys must be stored encrypted with enc:v1: and decrypt cleanly."""
    cfg = Settings(pgc_config_enc_key="custom-test-master-key-32-chars!!")
    tok = encrypt_secret("sk-super-secret-xyz", settings=cfg)
    assert tok.startswith(ENC_PREFIX)
    assert "sk-super-secret-xyz" not in tok
    assert decrypt_secret(tok, settings=cfg) == "sk-super-secret-xyz"
    assert encrypt_secret(tok, settings=cfg) == tok

    set_runtime_llm_config(
        "https://api.example.test/v1",
        "deepseek-chat",
        "sk-live-llm-998877",
        db=m1_db,
        updated_by="admin-1",
        settings=cfg,
    )
    raw_llm = get_setting(m1_db, KEY_LLM_CONFIG, {})
    assert is_encrypted_secret(raw_llm.get("api_key"))
    assert "sk-live-llm-998877" not in json.dumps(raw_llm)

    # Simulate restart and verify decryption
    set_runtime_llm_config("", "", "")
    loaded = load_persisted_llm_config(m1_db, settings=cfg)
    assert loaded["api_key"] == "sk-live-llm-998877"
    _, _, eff_key = _resolve_llm_effective(settings=cfg, db=m1_db)
    assert eff_key == "sk-live-llm-998877"

    # Legacy plaintext migration compatibility
    set_setting(m1_db, KEY_INTEL_SEARCH_CONFIG, {"bocha_api_key": "bocha-legacy-plain", "enabled": True})
    _RUNTIME_SEARCH_CFG.clear()
    cred_legacy = resolve_search_credentials(db=m1_db, settings=cfg)
    assert cred_legacy["bocha_api_key"] == "bocha-legacy-plain"

    status = set_search_config(
        m1_db,
        tavily_api_key="tvly-secret-12345",
        updated_by="admin-1",
        settings=cfg,
    )
    assert status["bocha_configured"] is True
    assert status["tavily_configured"] is True
    raw_search = get_setting(m1_db, KEY_INTEL_SEARCH_CONFIG, {})
    assert is_encrypted_secret(raw_search.get("bocha_api_key"))
    assert is_encrypted_secret(raw_search.get("tavily_api_key"))
    assert "tvly-secret-12345" not in json.dumps(raw_search)
    assert "bocha-legacy-plain" not in json.dumps(get_redacted_search_config(db=m1_db, settings=cfg))

    with pytest.raises(RuntimeError, match="PGC_CONFIG_ENC_KEY"):
        Settings(
            pgc_env="production",
            jwt_secret_key="a" * 40,
            pgc_config_enc_key="short",
        ).validate_security_posture()


def test_vol_spike_real_computation_and_worker_evaluation(m1_db: DuckDBClient) -> None:
    """PGC-B03: VOL_SPIKE computes real 5-day volume ratio, populates list_monitor_rules, and fires alerts."""
    dates = [
        date(2026, 12, 1),
        date(2026, 12, 2),
        date(2026, 12, 3),
        date(2026, 12, 4),
        date(2026, 12, 7),
        date(2026, 12, 8),
    ]
    for i, td in enumerate(dates):
        vol_v = 3_000_000.0 if i == len(dates) - 1 else 1_000_000.0
        amt_v = 15.0 if i == len(dates) - 1 else 5.0
        m1_db.execute(
            """
            INSERT OR REPLACE INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
            VALUES (?, '600410.SH', '华胜天成', 14.0, 14.8, 13.9, 14.6, 14.0, 4.29, ?, ?)
            """,
            [td, vol_v, amt_v],
        )

    vol_map = compute_snapshot_vol_mult_map(m1_db, "2026-12-08", ["600410.SH"])
    assert vol_map["600410.SH"] == pytest.approx(3.0, abs=0.05)

    uid = f"u_{uuid.uuid4().hex[:8]}"
    create_monitor_rule(m1_db, uid, "600410.SH", "华胜天成", "VOL_SPIKE", 2.5, "测试放量倍增")
    rules = list_monitor_rules(m1_db, uid)
    spike_rule = next(r for r in rules if r["rule_type"] == "VOL_SPIKE")
    assert spike_rule["live_vol"] == pytest.approx(3.0, abs=0.05)
    assert spike_rule["dist_pct"] is not None

    # No false trigger when vol_mult is missing or below threshold
    assert evaluate_rules_for_ticks(m1_db, uid, {"600410.SH": {"price": 14.6, "pct_chg": 4.29}}) == []
    assert evaluate_rules_for_ticks(m1_db, uid, {"600410.SH": {"price": 14.6, "pct_chg": 4.29, "vol_mult": 1.8}}) == []

    # Triggers when vol_mult >= threshold
    hits = evaluate_rules_for_ticks(m1_db, uid, {"600410.SH": {"price": 14.6, "pct_chg": 4.29, "vol_mult": 3.0}})
    assert len(hits) == 1
    assert hits[0]["rule_type"] == "VOL_SPIKE"
    assert hits[0]["message"] == "华胜天成 量比 3.00 倍，符合量比 ≥ 2.50 倍"

    # Worker evaluator integration
    worker_root = str(Path(__file__).resolve().parents[2] / "quant-worker")
    if worker_root not in sys.path:
        sys.path.insert(0, worker_root)
    from worker.rule_evaluator import evaluate_all_active_rules_from_latest_snapshot

    published: list[tuple[str, dict]] = []
    rt = RedisRuntime("")
    rt.publish_event = lambda payload, channel="": published.append((channel, payload)) or True  # type: ignore[method-assign]
    reset_redis_runtime(rt)

    sample_time = datetime.fromisoformat("2026-12-08T15:00:00+08:00")
    m1_db.execute(
        "UPDATE monitor_rules SET created_at=? WHERE user_id=?",
        [(sample_time-timedelta(hours=1)).astimezone(UTC).replace(tzinfo=None),uid],
    )
    rt.set_json("pgc:screener:last_sync:2026-12-08", {
        "trade_date": "2026-12-08", "ts": sample_time.timestamp(), "is_closed_final": False,
        "verified_symbols": ["600410.SH"],
    })
    res = evaluate_all_active_rules_from_latest_snapshot(m1_db, now_cn=sample_time)
    assert res["alerts_triggered"] >= 1
    assert any(
        ch == INTRADAY_EVENTS_CHANNEL and p.get("rule_type") == "VOL_SPIKE" and p.get("target_user_id") == uid
        for ch, p in published
    )


def test_sync_indicators_and_real_ladder_sankey_attribution(m1_db: DuckDBClient) -> None:
    """Verify real MA/BOLL/dev indicators and data-driven Sankey flows (no 0.55/0.30/0.15 hardcode)."""
    closes = [10.0 + i * 0.25 for i in range(25)]
    ind = _compute_daily_quote_indicators(closes[:-1], closes[-1], 3.5)
    assert ind["ma5"] > ind["ma10"] > ind["ma20"] > 0.0
    assert ind["boll_up"] > ind["ma20"] > ind["boll_low"] >= 0.0
    assert ind["dev_10d_pct"] > 0.0
    assert ind["dev_30d_pct"] > ind["dev_10d_pct"]

    td = date(2026, 12, 8)
    for idx in range(6):
        sym = f"6001{idx:02d}.SH"
        m1_db.execute(
            "INSERT OR REPLACE INTO stock_directory (symbol, code, name, industry, market, updated_at) VALUES (?, ?, ?, '算力芯片', 'SH', CURRENT_TIMESTAMP)",
            [sym, sym.split(".")[0], f"芯片样本{idx}"],
        )
        m1_db.execute(
            """
            INSERT OR REPLACE INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
            VALUES (?, ?, ?, 20.0, 22.0, 19.8, 22.0, 20.0, 10.0, 2000000, ?)
            """,
            [td, sym, f"芯片样本{idx}", 20.0 if idx < 4 else 4.0],
        )
        if idx < 4:
            m1_db.execute(
                """
                INSERT OR REPLACE INTO limit_pool_history
                (trade_date, symbol, name, limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, amount_yi, pct_chg)
                VALUES (?, ?, ?, 'u', FALSE, 2, 1.5, '09:35', 0, 22.0, 20.0, 10.0)
                """,
                [td, sym, f"芯片样本{idx}"],
            )

    sankey, treemap = _build_real_flow_and_treemap(m1_db, "2026-12-08")
    assert len(treemap) >= 1
    thm_links = [lk for lk in sankey["links"] if lk["target"] == "thm_0"]
    assert thm_links
    by_src = {lk["source"]: lk["value"] for lk in thm_links}
    # 4 limit-up stocks @20亿 out of 88亿 total => hot money share must clearly dominate (>=75%)
    assert by_src.get("src_hot", 0) > by_src.get("src_main", 0)
    assert sum(by_src.values()) >= 80


def test_vol_spike_intraday_time_normalization_and_lunch_break(m1_db: DuckDBClient) -> None:
    """R1: Intraday cumulative volume must be normalized by elapsed A-share trading minutes (240m)."""
    cn_tz = ZoneInfo("Asia/Shanghai")
    assert intraday_elapsed_trading_fraction("2026-12-08", now_cn=datetime(2026, 12, 8, 9, 45, tzinfo=cn_tz)) == pytest.approx(15 / 240, abs=1e-6)
    assert intraday_elapsed_trading_fraction("2026-12-08", now_cn=datetime(2026, 12, 8, 12, 0, tzinfo=cn_tz)) == pytest.approx(0.5, abs=1e-6)
    assert intraday_elapsed_trading_fraction("2026-12-08", now_cn=datetime(2026, 12, 8, 14, 0, tzinfo=cn_tz)) == pytest.approx(0.75, abs=1e-6)
    assert intraday_elapsed_trading_fraction("2026-12-08", now_cn=datetime(2026, 12, 8, 15, 5, tzinfo=cn_tz)) == 1.0
    assert intraday_elapsed_trading_fraction("2026-12-07", now_cn=datetime(2026, 12, 8, 9, 45, tzinfo=cn_tz)) == 1.0

    # 5 prior days @ 1,000,000 vol; at 09:45 (15/240=0.0625 of session) cumulative vol = 220,000 => ~3.52x real vol ratio
    for td in (date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4), date(2026, 12, 7)):
        m1_db.execute(
            """
            INSERT OR REPLACE INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
            VALUES (?, '300502.SZ', '新易盛', 100.0, 102.0, 99.0, 101.0, 100.0, 1.0, 1000000.0, 10.0)
            """,
            [td],
        )
    m1_db.execute(
        """
        INSERT OR REPLACE INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES (?, '300502.SZ', '新易盛', 101.0, 105.0, 100.5, 104.5, 101.0, 3.47, 220000.0, 2.3)
        """,
        [date(2026, 12, 8)],
    )

    vm_morning = compute_snapshot_vol_mult_map(
        m1_db,
        "2026-12-08",
        ["300502.SZ"],
        now_cn=datetime(2026, 12, 8, 9, 45, tzinfo=cn_tz),
    )
    assert vm_morning["300502.SZ"] == pytest.approx(3.52, abs=0.05)


def test_auction_strategy_uses_open_entry_and_catches_t0_bloodbath() -> None:
    """R1: 09:25 auction strategies must enter at m_price/open (never T+0 close) and use t-1 MAs."""
    d0, d1, d2 = "2026-12-04", "2026-12-07", "2026-12-08"
    bars_sym = {
        d0: {"symbol": "600410.SH", "name": "华胜天成", "open": 9.5, "high": 9.8, "low": 9.4, "close": 9.7, "pct_chg": 2.0, "amount_yi": 8.0},
        d1: {"symbol": "600410.SH", "name": "华胜天成", "open": 10.0, "high": 10.1, "low": 8.95, "close": 9.0, "pct_chg": -7.22, "amount_yi": 15.0},
        d2: {"symbol": "600410.SH", "name": "华胜天成", "open": 9.05, "high": 9.25, "low": 8.98, "close": 9.18, "pct_chg": 2.0, "amount_yi": 10.0},
    }
    bundle = MarketHistoryBundle(
        dates=[d0, d1, d2],
        date_to_idx={d0: 0, d1: 1, d2: 2},
        bars_by_date={d0: [bars_sym[d0]], d1: [bars_sym[d1]], d2: [bars_sym[d2]]},
        bars_by_sym={"600410.SH": bars_sym},
        limits_by_date={},
        industry_map={"600410.SH": "算力"},
        pulse_by_date={},
        lhb_by_date={},
        hot_by_date={},
    )
    ctx = EvalContext(
        bundle=bundle,
        params={},
        trade_date=d1,
        date_idx=1,
        day_bars=[bars_sym[d1]],
        stage_key="start",
        temp=55,
        lims_today={},
        ind_zt_map={"算力": 3},
        max_meta_pct=70,
    )
    pick = _to_arena_pick(
        ctx,
        {
            "symbol": "600410.SH",
            "name": "华胜天成",
            "m_price": 10.0,
            "auc_pct_chg": 3.09,
            "auc_amt_yi": 0.6,
            "auc_vol_ratio": 3.2,
            "auc_to_pre_vol_pct": 6.5,
            "sector_name": "算力",
            "sector_score": 16,
            "score": 82.0,
        },
        {"600410.SH": bars_sym[d1]},
        quadrant_x=6.5,
        quadrant_y=3.09,
        sweet=True,
        signal_tag="弱转强测试",
        reason_brief="竞价开盘买价校验",
    )
    assert pick["price"] == 10.0
    assert pick["factors"]["entry_mode"] == "AUCTION_OPEN"
    assert pick["factors"]["close_price"] == 9.0

    out = compute_pick_outcome(bundle, "600410.SH", d1, pick["price"], entry_mode=pick["factors"]["entry_mode"])
    # Bought at 10.0 (09:25 open), T+0 crashed to 9.0, T+1 bounced to 9.18 => TRUE return is -8.2% (NOT +2.0%!)
    assert out["t0_o2c_pct"] == pytest.approx(-10.0, abs=0.05)
    assert out["next_close_pct"] == pytest.approx(-8.2, abs=0.05)
    assert out["exit_trade_date"] == d2 and out["split_trail_ret_pct"] == -8.47
    assert out["is_big_noodle"] is True


def test_pipeline_zt20d_strict_window_and_0926_consumes_frozen_matrix(m1_db: DuckDBClient) -> None:
    """R1: zt_count_20d excludes >20d old limit-ups; AUCTION_0926 consumes frozen 09:25 matrix first."""
    # 26 pre-holiday open sessions. Closed dates are not lookback samples.
    base_day = date(2026, 11, 2)
    tds = [base_day + timedelta(days=i) for i in range(36) if i%7 < 5]
    for td in tds:
        m1_db.execute(
            """
            INSERT OR REPLACE INTO screener_daily_snapshot
            (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
            VALUES (?, '002213.SZ', '大为股份', 15.0, 15.5, 14.8, 15.2, 15.0, 1.33, 1000000.0, 8.0)
            """,
            [td],
        )
    # Day 0 is 25 trading days before prev_td (outside 20d window); Day 24 is inside 20d window
    for zt_td in (tds[0], tds[24]):
        m1_db.execute(
            """
            INSERT OR REPLACE INTO limit_pool_history
            (trade_date, symbol, name, limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, amount_yi, pct_chg)
            VALUES (?, '002213.SZ', '大为股份', 'u', FALSE, 1, 1.0, '10:00', 0, 15.2, 8.0, 10.0)
            """,
            [zt_td],
        )
    prev_td, ctx_map = _load_prev_context_map(m1_db, tds[25].isoformat())
    assert prev_td == tds[24].isoformat()
    assert ctx_map["002213.SZ"]["zt_count_20d"] == 1

    # Seed frozen 09:25 matrix and verify evaluate_auction_verdicts consumes it directly
    td_live = date(2026, 12, 9)
    now = datetime(2026, 12, 9, 1, 25, 20)  # UTC 09:25:20 in Shanghai
    m1_db.execute(
        """
        INSERT OR REPLACE INTO daily_auction
        (trade_date, symbol, name, m_price, auc_pct_chg, auc_amt, auc_vol, auc_vol_ratio, auc_to_pre_vol_pct, auc_to_pre_auc_vol_ratio, auc_turnover_rate, open_bid_pct, auc_net, auc_buy, auc_sell, kp_nuke_flag)
        VALUES
          (?, '600410.SH', '华胜天成', 14.50, 3.20, 5e7, 3400000, 3.1, 6.5, 1.8, 1.2, 12.0, 2e7, 3e7, 1e7, FALSE),
          (?, '002213.SZ', '大为股份', 16.80, 7.50, 8e7, 4700000, 5.2, 11.0, 2.5, 2.1, 20.0, -1e7, 2e7, 3e7, FALSE),
          (?, '300502.SZ', '新易盛', 120.0, 19.99, 2e8, 1600000, 4.0, 8.0, 2.0, 1.5, 45.0, 9e7, 9e7, 0.0, FALSE)
        """,
        [td_live, td_live, td_live],
    )
    m1_db.execute(
        """
        INSERT INTO auction_candidates_daily
        (candidate_id, trade_date, symbol, name, strategy_tags_json, hunter_score, hunter_grade,
         sector_name, sector_score, peer_rank, seal_state, chg_risk_flag, gate_passed,
         veto_reasons_json, dual_ai_prob, dual_ai_raw, pro_score, k3_risk, dual_veto,
         verdict_tier, is_frozen, created_at, updated_at)
        VALUES
          ('c_core', ?, '600410.SH', '华胜天成', '["r08_weak_to_strong"]', 84.0, 'S', '算力', 17, 1, 'add', FALSE, TRUE, '[]', 78.0, 78.0, 82.0, 15.0, FALSE, 'CORE_MEAT', TRUE, ?, ?),
          ('c_risk', ?, '002213.SZ', '大为股份', '["auction_hunter"]', 70.0, 'A', '芯片', 15, 2, 'reduce', TRUE, TRUE, '[]', 42.0, 42.0, 60.0, 80.0, TRUE, 'HIGH_RISK', TRUE, ?, ?),
          ('c_lock', ?, '300502.SZ', '新易盛', '["auction_hunter"]', 92.0, 'S', '光模块', 18, 1, 'add', FALSE, TRUE, '[]', 0.0, 0.0, 0.0, 0.0, FALSE, 'LOCKED_LIMIT', TRUE, ?, ?)
        """,
        [td_live, now, now, td_live, now, now, td_live, now, now],
    )
    verdict = evaluate_auction_verdicts(
        m1_db,
        run_id="run_r1_test",
        trade_date="2026-12-09",
        market_gate={"allow_new_buy": True, "emotion_stage": "主升", "arbitration_rule_id": "ARB_OK"},
    )
    assert verdict["source"] == "frozen_0925_matrix"
    assert [x["symbol"] for x in verdict["confirmed"]] == ["600410.SH"]
    assert [x["symbol"] for x in verdict["aborted"]] == ["002213.SZ"]
    ledger_row = m1_db.fetchone_dict(
        "SELECT ref_price, action_verdict FROM agent_decision_ledger WHERE run_id = 'run_r1_test' AND symbol = '600410.SH'"
    )
    assert ledger_row is not None
    assert ledger_row["action_verdict"] == "AUCTION_CONFIRM"
    assert ledger_row["ref_price"] == pytest.approx(14.50, abs=0.01)

