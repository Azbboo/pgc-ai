"""Regression tests for Stock Selection Self-Evolution Loop Hardening.

Covers:
1. Strict 70/30 IS/OOS dual-positive anti-overfitting gate & <=2 blocked emotion stages cap.
2. Bounded relative-step (±1) mutation space (tighten, loosen, and over-blocked healing).
3. Zero fake/0-sample fallback & auto-dismissal of stale unqualified PROPOSED rows.
4. SHADOW 5-trading-day forward graduation evaluation & admin retire endpoint RBAC.
5. Read-only Docker API -> Redis `rescan_strategy_version` handoff on adopt/shadow/rollback.
6. 09:25 live call-auction ACTIVE parameter loader & candidate filter.
7. Batch LLM overfitting review (top 3 pending proposals).
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.auction.active_params import (
    filter_auction_candidates_by_params,
    load_active_auction_params,
)
from app.domains.strategy import lifecycle_service
from app.domains.strategy import service as strategy_llm_service
from app.domains.strategy.repository import ensure_default_strategy_versions, list_strategy_versions
from app.domains.strategy.verification_service import (
    compute_shadow_forward_eval,
    sync_and_verify_strategy_arena,
)
from app.engines.strategy_arena import (
    MAX_BLOCKED_STAGES,
    STRATEGY_BY_ID,
    MarketHistoryBundle,
    build_attribution_and_proposal,
    cap_blocked_stages,
    evaluate_is_oos_gate,
    generate_bounded_mutations,
)
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def _make_metrics(
    *,
    verified_picks: int = 20,
    win_rate: float = 55.0,
    avg_close_pct: float = 1.2,
    big_noodle_rate: float = 12.0,
    portfolio_return_pct: float = 8.0,
    portfolio_max_dd_pct: float = 4.0,
) -> dict[str, Any]:
    return {
        "verified_picks": verified_picks,
        "win_rate": win_rate,
        "avg_close_pct": avg_close_pct,
        "big_noodle_rate": big_noodle_rate,
        "portfolio_return_pct": portfolio_return_pct,
        "portfolio_max_dd_pct": portfolio_max_dd_pct,
    }


def _make_synthetic_bundle(dates: list[str]) -> MarketHistoryBundle:
    emotion_by_date = {
        d: {"stage_key": "ferment", "stage_label": "发酵", "temp": 62.0, "pos_cap_pct": 60}
        for d in dates
    }
    return MarketHistoryBundle(
        dates=dates,
        date_to_idx={d: i for i, d in enumerate(dates)},
        bars_by_date={d: [] for d in dates},
        bars_by_sym={},
        limits_by_date={d: {} for d in dates},
        industry_map={},
        pulse_by_date={d: {"sh_pct": 0.2, "cy_pct": 0.4, "sentiment_temp": 62.0} for d in dates},
        lhb_by_date={d: {} for d in dates},
        hot_by_date={d: {} for d in dates},
        emotion_by_date=emotion_by_date,
    )


def test_evaluate_is_oos_gate_rejects_overfit_and_accepts_dual_positive() -> None:
    base_full = _make_metrics(verified_picks=24, win_rate=52.0, avg_close_pct=0.8, big_noodle_rate=16.0, portfolio_return_pct=5.0)
    base_is = _make_metrics(verified_picks=16, win_rate=52.0, avg_close_pct=0.8, big_noodle_rate=16.0, portfolio_return_pct=3.5)
    base_oos = _make_metrics(verified_picks=8, win_rate=52.0, avg_close_pct=0.8, big_noodle_rate=16.0, portfolio_return_pct=1.5)

    good_full = _make_metrics(verified_picks=20, win_rate=62.0, avg_close_pct=1.9, big_noodle_rate=10.0, portfolio_return_pct=12.0)
    good_is = _make_metrics(verified_picks=14, win_rate=61.0, avg_close_pct=1.8, big_noodle_rate=10.0, portfolio_return_pct=8.5)
    good_oos = _make_metrics(verified_picks=6, win_rate=64.0, avg_close_pct=2.1, big_noodle_rate=10.0, portfolio_return_pct=3.5)

    # 1. Dual-positive IS + OOS improvement passes
    ok, score, deltas = evaluate_is_oos_gate(
        base_full=base_full,
        base_is=base_is,
        base_oos=base_oos,
        cand_full=good_full,
        cand_is=good_is,
        cand_oos=good_oos,
        cand_params={"blocked_stages": ["ebb", "ice"]},
    )
    assert ok is True
    assert score > 0
    assert deltas["is_delta"] > 0 and deltas["oos_delta"] > 0

    # 2. Pure IS overfitting with negative OOS MUST be rejected
    bad_oos = _make_metrics(verified_picks=6, win_rate=40.0, avg_close_pct=-0.6, big_noodle_rate=25.0, portfolio_return_pct=-2.0)
    ok_overfit, _, _ = evaluate_is_oos_gate(
        base_full=base_full,
        base_is=base_is,
        base_oos=base_oos,
        cand_full=good_full,
        cand_is=good_is,
        cand_oos=bad_oos,
        cand_params={"blocked_stages": ["ebb"]},
    )
    assert ok_overfit is False

    # 3. Insufficient total or OOS samples MUST be rejected
    low_oos = _make_metrics(verified_picks=3, win_rate=75.0, avg_close_pct=3.0, big_noodle_rate=0.0, portfolio_return_pct=5.0)
    ok_low_oos, _, _ = evaluate_is_oos_gate(
        base_full=base_full,
        base_is=base_is,
        base_oos=base_oos,
        cand_full=good_full,
        cand_is=good_is,
        cand_oos=low_oos,
        cand_params={"blocked_stages": []},
    )
    assert ok_low_oos is False

    low_total = _make_metrics(verified_picks=10, win_rate=70.0, avg_close_pct=2.5, big_noodle_rate=5.0, portfolio_return_pct=10.0)
    ok_low_tot, _, _ = evaluate_is_oos_gate(
        base_full=base_full,
        base_is=base_is,
        base_oos=base_oos,
        cand_full=low_total,
        cand_is=good_is,
        cand_oos=good_oos,
        cand_params={"blocked_stages": []},
    )
    assert ok_low_tot is False

    # 4. >2 blocked emotion stages MUST be rejected
    ok_too_many_blk, _, _ = evaluate_is_oos_gate(
        base_full=base_full,
        base_is=base_is,
        base_oos=base_oos,
        cand_full=good_full,
        cand_is=good_is,
        cand_oos=good_oos,
        cand_params={"blocked_stages": ["ebb", "ice", "diverge"]},
    )
    assert ok_too_many_blk is False

    # 5. Weak IS noise with zero OOS improvement MUST be rejected
    weak_is = _make_metrics(verified_picks=14, win_rate=52.5, avg_close_pct=0.85, big_noodle_rate=16.0, portfolio_return_pct=3.6)
    weak_full = _make_metrics(verified_picks=22, win_rate=52.3, avg_close_pct=0.83, big_noodle_rate=16.0, portfolio_return_pct=5.1)
    ok_noise, _, _ = evaluate_is_oos_gate(
        base_full=base_full,
        base_is=base_is,
        base_oos=base_oos,
        cand_full=weak_full,
        cand_is=weak_is,
        cand_oos=base_oos,
        cand_params={"blocked_stages": []},
    )
    assert ok_noise is False

    # 6. Substantial tail-risk guard with zero OOS harm passes, but ranks below strict OOS positive
    ok_tail, tail_score, _ = evaluate_is_oos_gate(
        base_full=base_full,
        base_is=base_is,
        base_oos=base_oos,
        cand_full=good_full,
        cand_is=good_is,
        cand_oos=base_oos,
        cand_params={"blocked_stages": ["ebb"]},
    )
    assert ok_tail is True
    assert score > tail_score


def test_bounded_mutation_space_tighten_loosen_and_heal_overblocked() -> None:
    assert len(cap_blocked_stages(["ebb", "ice", "diverge", "climax", "start"])) == MAX_BLOCKED_STAGES

    for sid, meta in STRATEGY_BY_ID.items():
        muts = generate_bounded_mutations(sid, dict(meta["default_params"]), {"stage_stats": []})
        assert len(muts) >= 2, f"{sid} should produce bounded tighten/loosen mutations"
        for _title, params, diffs in muts:
            assert len(diffs) >= 1
            baseline = set(meta["default_params"].get("blocked_stages") or [])
            assert len(set(params.get("blocked_stages") or []) - baseline) <= MAX_BLOCKED_STAGES

    # Healing an already over-blocked strategy (>2 blocked stages)
    overblocked_params = dict(STRATEGY_BY_ID["r08_weak_to_strong"]["default_params"])
    overblocked_params["blocked_stages"] = ["ebb", "ice", "diverge", "climax", "start"]
    healed = generate_bounded_mutations("r08_weak_to_strong", overblocked_params, {"stage_stats": []})
    assert any(len(set(p.get("blocked_stages") or [])) <= MAX_BLOCKED_STAGES for _, p, _ in healed)


def test_build_attribution_and_proposal_returns_none_without_fake_fallback() -> None:
    dates = [f"2026-11-{i:02d}" for i in range(1, 21)]
    empty_bundle = _make_synthetic_bundle(dates)
    res = build_attribution_and_proposal(
        empty_bundle,
        strategy_id="vol_breakout",
        base_version_id="vol_breakout@v1",
        base_version_tag="v1.0",
        base_params=dict(STRATEGY_BY_ID["vol_breakout"]["default_params"]),
        base_picks=[],
        base_metrics=_make_metrics(verified_picks=0, win_rate=0.0, avg_close_pct=0.0, big_noodle_rate=0.0, portfolio_return_pct=0.0),
    )
    assert res is None


def _make_pick(trade_date: str, next_trade_date: str, close_pct: float) -> dict[str, Any]:
    return {
        "trade_date": trade_date,
        "next_trade_date": next_trade_date,
        "symbol": "600001.SH",
        "next_open_pct": round(close_pct * 0.4, 2),
        "next_high_pct": round(max(close_pct + 1.2, 0.5), 2),
        "next_close_pct": close_pct,
        "is_big_noodle": close_pct <= -4.5,
        "emotion_stage": "ferment",
    }


def test_shadow_forward_eval_collecting_promote_and_retire_verdicts() -> None:
    dates = [f"2026-11-{i:02d}" for i in range(1, 13)]
    bundle = _make_synthetic_bundle(dates)

    # 1. Fewer than 5 settled forward days -> COLLECTING
    collecting = compute_shadow_forward_eval(
        bundle,
        {"strategy_id": "vol_breakout", "created_at": "2026-11-10 15:25:00", "params": {"max_daily_picks": 3}},
        shadow_picks=[_make_pick(dates[9], dates[10], 3.5)],
        active_picks=[_make_pick(dates[9], dates[10], 1.0)],
    )
    assert collecting["verdict"] == "COLLECTING"
    assert collecting["forward_days"] == 2

    # 2. >= 5 forward days and >= 3 forward picks outperforming -> READY_TO_PROMOTE
    sh_win_picks = [_make_pick(dates[i], dates[i + 1], 4.2) for i in range(2, 8)]
    act_base_picks = [_make_pick(dates[i], dates[i + 1], 1.0) for i in range(2, 8)]
    promote = compute_shadow_forward_eval(
        bundle,
        {"strategy_id": "vol_breakout", "created_at": "2026-11-02 15:25:00", "params": {"max_daily_picks": 3}},
        shadow_picks=sh_win_picks,
        active_picks=act_base_picks,
    )
    assert promote["verdict"] == "READY_TO_PROMOTE"
    assert promote["forward_days"] >= 5
    assert promote["excess_avg_close_pct"] > 0

    # 3. >= 5 forward days underperforming -> RECOMMEND_RETIRE
    sh_lose_picks = [_make_pick(dates[i], dates[i + 1], -3.2) for i in range(2, 8)]
    retire = compute_shadow_forward_eval(
        bundle,
        {"strategy_id": "vol_breakout", "created_at": "2026-11-02 15:25:00", "params": {"max_daily_picks": 3}},
        shadow_picks=sh_lose_picks,
        active_picks=act_base_picks,
    )
    assert retire["verdict"] == "RECOMMEND_RETIRE"
    assert retire["excess_avg_close_pct"] < 0


def test_sync_auto_dismisses_stale_unqualified_proposals(tmp_path: Path, monkeypatch: Any) -> None:
    db = DuckDBClient(tmp_path / "stale_dismiss.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        reset_db_singleton(db)
        reset_redis_runtime(RedisRuntime(""))
        seed_database_if_empty(db, force=True)
        ensure_default_strategy_versions(db)

        now = datetime.now(UTC).replace(tzinfo=None)
        db.execute(
            """
            INSERT INTO strategy_evolution_proposals
            (proposal_id, trade_date, strategy_id, strategy_name, base_version_id,
             proposed_version_tag, title, diagnosis_text, diff_items_json, proposed_params_json,
             baseline_metrics_json, proposed_metrics_json, attribution_json, status, engine_mode, created_at)
            VALUES ('prop_stale_zero', '2026-11-20', 'vol_breakout', '温和放量启动', 'vol_breakout@v1',
                    'v1.1', '过期零样本提案', '旧版负收益提案', '[]', '{}', '{}', '{}', '{}',
                    'PROPOSED', '量化归因引擎', ?)
            """,
            [now],
        )

        # Force build_attribution_and_proposal to return None -> stale PROPOSED row must be auto-dismissed
        from app.domains.strategy import verification_service

        monkeypatch.setattr(verification_service, "build_attribution_and_proposal", lambda *a, **k: None)
        res = sync_and_verify_strategy_arena(db, days=25, run_evolution=True, force_rescan=False, hydrate_remote=False)
        assert res["ok"] is True
        assert res["proposals_dismissed"] >= 1

        row = db.fetchone_dict(
            "SELECT status FROM strategy_evolution_proposals WHERE proposal_id = 'prop_stale_zero'"
        )
        assert row is not None and row["status"] == "DISMISSED"
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)
        db.close()


def test_retire_shadow_version_rbac_and_guards(public_workspace, tmp_path: Path) -> None:
    db = DuckDBClient(tmp_path / "retire_rbac.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        reset_db_singleton(db)
        reset_redis_runtime(RedisRuntime(""))
        seed_database_if_empty(db, force=True)
        ensure_default_strategy_versions(db)

        now = datetime.now(UTC).replace(tzinfo=None)
        db.execute(
            """
            INSERT INTO strategy_versions
            (version_id, strategy_id, strategy_name, version_tag, parent_version_id,
             status, params_json, summary_json, change_note, created_at, promoted_at)
            VALUES ('vol_breakout@shadow-abc', 'vol_breakout', '温和放量启动', 'v1.1-影', 'vol_breakout@v1',
                    'SHADOW', '{}', '{}', '影子测试', ?, NULL)
            """,
            [now],
        )
        db.execute(
            """
            INSERT INTO strategy_evolution_proposals
            (proposal_id, trade_date, strategy_id, strategy_name, base_version_id,
             proposed_version_tag, title, diagnosis_text, diff_items_json, proposed_params_json,
             baseline_metrics_json, proposed_metrics_json, attribution_json, status, shadow_version_id, engine_mode, created_at)
            VALUES ('prop_sh_1', '2026-12-01', 'vol_breakout', '温和放量启动', 'vol_breakout@v1',
                    'v1.1', '测试提案', '测试', '[]', '{}', '{}', '{}', '{}',
                    'SHADOW', 'vol_breakout@shadow-abc', '量化归因引擎', ?)
            """,
            [now],
        )

        app = create_app()
        with TestClient(app) as client:
            # 1. Anonymous rejected (401)
            r_anon = client.post("/api/v1/strategy/versions/vol_breakout@shadow-abc/retire")
            assert r_anon.status_code == 401

            # 2. Normal trader rejected (403)
            reg_t = client.post("/api/v1/auth/register", json={"username": "trader_ret", "password": "password123"})
            assert reg_t.status_code == 200
            hdr_t = {"Authorization": f"Bearer {reg_t.json()['access_token']}"}
            r_trader = client.post("/api/v1/strategy/versions/vol_breakout@shadow-abc/retire", headers=hdr_t)
            assert r_trader.status_code == 403

            # 3. Admin retiring ACTIVE version fails with 400
            reg_a = client.post("/api/v1/auth/register", json={"username": "admin_ret", "password": "password123"})
            assert reg_a.status_code == 200
            db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [reg_a.json()["user"]["user_id"]])
            hdr_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}
            active_vid = next(
                v["version_id"]
                for v in list_strategy_versions(db, status_filter="ACTIVE")
                if v["strategy_id"] == "vol_breakout"
            )
            r_active = client.post(f"/api/v1/strategy/versions/{active_vid}/retire", headers=hdr_a)
            assert r_active.status_code == 400

            # 4. Admin retiring SHADOW succeeds and dismisses linked proposal
            r_ok = client.post("/api/v1/strategy/versions/vol_breakout@shadow-abc/retire", headers=hdr_a)
            assert r_ok.status_code == 200
            assert r_ok.json()["ok"] is True

            ver = db.fetchone_dict("SELECT status FROM strategy_versions WHERE version_id = 'vol_breakout@shadow-abc'")
            prop = db.fetchone_dict("SELECT status FROM strategy_evolution_proposals WHERE proposal_id = 'prop_sh_1'")
            assert ver is not None and ver["status"] == "ARCHIVED"
            assert prop is not None and prop["status"] == "DISMISSED"
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)
        db.close()


def test_readonly_api_enqueues_rescan_instead_of_writing_duckdb(tmp_path: Path, monkeypatch: Any) -> None:
    db = DuckDBClient(tmp_path / "ro_handoff.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        rt = RedisRuntime("")
        reset_redis_runtime(rt)
        ensure_default_strategy_versions(db)

        queued_cmds: list[tuple[str, dict[str, Any]]] = []
        monkeypatch.setattr(
            rt,
            "enqueue_worker_command",
            lambda action, payload=None: queued_cmds.append((action, dict(payload or {}))) or True,
        )
        monkeypatch.setattr(lifecycle_service, "get_redis_runtime", lambda _s: rt)
        monkeypatch.setattr(
            lifecycle_service,
            "_persist_version_picks_and_outcomes",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError("Must NOT write DuckDB picks when read_only=True")),
        )

        # Flip read_only flag AFTER schema init to test RO API branch
        db.read_only = True
        cfg = Settings()
        vid = next(
            v["version_id"]
            for v in list_strategy_versions(db, status_filter="ACTIVE")
            if v["strategy_id"] == "vol_breakout"
        )
        queued = lifecycle_service._rescan_or_enqueue_version(db, vid, force_rescan=True, settings=cfg)
        assert queued is True
        assert len(queued_cmds) == 1
        assert queued_cmds[0][0] == "rescan_strategy_version"
        assert queued_cmds[0][1]["version_id"] == vid
    finally:
        reset_redis_runtime(None)
        db.close()


def test_auction_active_params_loader_and_candidate_filter(tmp_path: Path) -> None:
    db = DuckDBClient(tmp_path / "auc_params.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        ensure_default_strategy_versions(db)
        db.execute(
            """
            UPDATE strategy_versions
            SET params_json = ?
            WHERE strategy_id = 'r08_weak_to_strong' AND status = 'ACTIVE'
            """,
            [json.dumps({"min_sector_score": 22, "max_open_pct": 3.5, "blocked_stages": ["ebb"]})],
        )
        active_map = load_active_auction_params(db)
        assert active_map["r08_weak_to_strong"]["min_sector_score"] == 22
        assert active_map["r08_weak_to_strong"]["max_open_pct"] == 3.5

        cands = [
            {"symbol": "600001.SH", "sector_score": 25, "auc_pct_chg": 2.8, "auc_amt_yi": 0.8, "auc_to_pre_vol_pct": 8.0},
            {"symbol": "600002.SH", "sector_score": 15, "auc_pct_chg": 2.8, "auc_amt_yi": 0.8, "auc_to_pre_vol_pct": 8.0},
            {"symbol": "600003.SH", "sector_score": 25, "auc_pct_chg": 4.9, "auc_amt_yi": 0.8, "auc_to_pre_vol_pct": 8.0},
        ]
        passed = filter_auction_candidates_by_params(
            "r08_weak_to_strong", cands, active_map["r08_weak_to_strong"], emotion_stage="ferment"
        )
        assert [c["symbol"] for c in passed] == ["600001.SH"]

        blocked = filter_auction_candidates_by_params(
            "r08_weak_to_strong", cands, active_map["r08_weak_to_strong"], emotion_stage="ebb"
        )
        assert blocked == []
    finally:
        db.close()


def test_polish_top_pending_proposal_reviews_up_to_three(tmp_path: Path, monkeypatch: Any) -> None:
    db = DuckDBClient(tmp_path / "llm_top3.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        now = datetime.now(UTC).replace(tzinfo=None)
        for i in range(4):
            db.execute(
                """
                INSERT INTO strategy_evolution_proposals
                (proposal_id, trade_date, strategy_id, strategy_name, base_version_id,
                 proposed_version_tag, title, diagnosis_text, diff_items_json, proposed_params_json,
                 baseline_metrics_json, proposed_metrics_json, attribution_json, status, engine_mode, created_at)
                VALUES (?, '2026-12-09', ?, '测试策略', 's@v1', 'v1.1', '测试提案', '量化初诊',
                        '[]', '{}', '{}', '{}', '{}', 'PROPOSED', '量化归因引擎', ?)
                """,
                [f"prop_llm_{i}", f"strat_{i}", now],
            )

        async def _fake_llm(*_a: Any, **_k: Any) -> str:
            return "参数微调符合短线资金接力逻辑，样本外盲测稳健，建议先入影子观察池跟测 5 日。"

        monkeypatch.setattr(strategy_llm_service, "_call_openai_compat_llm", _fake_llm)
        monkeypatch.setattr(strategy_llm_service, "should_degrade_llm_for_budget", lambda *_a, **_k: (False, ""))
        monkeypatch.setattr(strategy_llm_service, "record_background_llm_usage", lambda *_a, **_k: None)

        reviewed = asyncio.run(strategy_llm_service.polish_top_pending_proposal_with_llm(db, max_proposals=3))
        assert reviewed == 3
        cnt = db.fetch_scalar(
            "SELECT COUNT(*) FROM strategy_evolution_proposals WHERE engine_mode = '大模型归因审查'"
        )
        assert int(cnt or 0) == 3
    finally:
        db.close()
