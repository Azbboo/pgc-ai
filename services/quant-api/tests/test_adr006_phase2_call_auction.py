"""ADR-006 Phase 2 Call-Auction Engine, Dual Scorer, Calibration & Routes Tests."""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.auction.calibration_service import (
    get_latest_calibration_map,
    recompute_calibration_bands,
    settle_auction_outcomes,
)
from app.engines.call_auction import (
    compute_sector_strength_v3,
    compute_stock_sector_score,
    eval_r03_leader_relay_auction,
    eval_r08_weak_to_strong_auction,
    eval_r09_anti_nuke_auction,
    evaluate_seal_state,
    is_20cm_symbol,
    is_locked_yizi,
    score_auction_hunter_candidates,
    score_candidates_dual_async,
)
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


@pytest.fixture()
def auction_client(public_workspace, tmp_path):
    db = DuckDBClient(tmp_path / "adr006_phase2.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)
    app = create_app()
    with TestClient(app) as client:
        yield client, db
    reset_db_singleton(None)


def test_sector_strength_v3_emerging_fake_strong_and_history_immutable() -> None:
    rows = []
    kpl = []
    # Emerging small theme (n=6, 3 strong >= 5%, positive net, low out_ratio)
    for idx in range(6):
        sym = f"60010{idx}.SH"
        rows.append(
            {
                "symbol": sym,
                "auc_pct_chg": 5.5 if idx < 3 else 1.2,
                "auc_vol_ratio": 2.4,
                "auc_net": 1.2e7,
                "auc_buy": 2.0e7,
                "auc_sell": 8.0e6,
            }
        )
        kpl.append({"theme_code": "T_SMALL", "theme_name": "小型算力突围", "symbol": sym})

    # Large fake-strong theme (n=15, net >= 0 but 9 of 15 stocks have net < 0 -> out_ratio = 0.6 > 0.55)
    for idx in range(15):
        sym = f"0022{idx:02d}.SZ"
        is_pos = idx < 6
        rows.append(
            {
                "symbol": sym,
                "auc_pct_chg": 6.0 if idx < 2 else 0.5,
                "auc_vol_ratio": 1.8,
                "auc_net": 5.0e7 if is_pos else -1.0e6,
                "auc_buy": 6.0e7 if is_pos else 1.0e6,
                "auc_sell": 1.0e7 if is_pos else 2.0e6,
            }
        )
        kpl.append({"theme_code": "T_FAKE", "theme_name": "分歧虚强板块", "symbol": sym})

    # Uncovered stock for live_fallback invariant
    rows.append({"symbol": "300750.SZ", "auc_pct_chg": 4.0, "auc_vol_ratio": 2.0, "auc_net": 5e6, "auc_buy": 1e7, "auc_sell": 5e6})
    live_fb = [{"theme_code": "T_FB", "theme_name": "盘中补充", "symbol": "300750.SZ"}]

    res_hist = compute_sector_strength_v3(rows, kpl, is_live_today=False, live_fallback_members=live_fb)
    assert "300750.SZ" not in res_hist["sym_themes"]
    assert res_hist["theme_scores"]["T_SMALL"]["is_emerging_small"] is True
    assert 12 <= res_hist["theme_scores"]["T_SMALL"]["sector_score"] <= 18
    assert res_hist["theme_scores"]["T_FAKE"]["is_fake_strong"] is True
    assert res_hist["theme_scores"]["T_FAKE"]["sector_score"] <= 14

    res_live = compute_sector_strength_v3(rows, kpl, is_live_today=True, live_fallback_members=live_fb)
    assert "300750.SZ" in res_live["sym_themes"]

    best_name, top_sc, rank1 = compute_stock_sector_score(
        "002200.SZ", res_hist["sym_themes"], res_hist["theme_scores"], res_hist["theme_peer_ranks"]
    )
    assert best_name == "分歧虚强板块"
    assert rank1 == 1
    _nm2, tail_sc, rank15 = compute_stock_sector_score(
        "002214.SZ", res_hist["sym_themes"], res_hist["theme_scores"], res_hist["theme_peer_ranks"]
    )
    assert rank15 == 15
    assert tail_sc <= min(12, top_sc)


def test_seal_state_machine_and_20cm_normalization() -> None:
    assert is_20cm_symbol("300750.SZ") is True
    assert is_20cm_symbol("688111.SH") is True
    assert is_20cm_symbol("600519.SH") is False

    assert is_locked_yizi("600519.SH", 9.9, 1e8) is True
    assert is_locked_yizi("300750.SZ", 11.0, 1e8) is False
    assert is_locked_yizi("300750.SZ", 19.8, 1e8) is True

    assert evaluate_seal_state(0.0, 3e7, prev_amount_yi=5.0)[0] == "new_seal"
    assert evaluate_seal_state(3e7, 0.0, prev_amount_yi=5.0)[0] == "gone"
    assert evaluate_seal_state(2e7, 3e7, prev_amount_yi=5.0)[0] == "add"
    assert evaluate_seal_state(2e7, 2e7, prev_amount_yi=5.0)[0] == "stable"
    assert evaluate_seal_state(3e7, 2e7, prev_amount_yi=5.0)[0] == "reduce"
    # Micro seal noise (< 1000万 AND fd_ratio < 2%) filtered out
    assert evaluate_seal_state(5e6, 6e6, prev_amount_yi=10.0)[0] == "none"


def test_four_call_auction_strategies_filters() -> None:
    rows = [
        {
            "symbol": "600001.SH",
            "name": "主线弱转强",
            "m_price": 12.4,
            "auc_pct_chg": 3.2,
            "auc_amt": 4.5e7,
            "auc_vol_ratio": 3.2,
            "auc_to_pre_vol_pct": 5.5,
            "auc_to_pre_auc_vol_ratio": 2.1,
            "auc_net": 2.0e7,
            "kp_nuke_flag": False,
        },
        {
            "symbol": "300002.SZ",
            "name": "创业板一字",
            "m_price": 24.0,
            "auc_pct_chg": 20.0,
            "auc_amt": 9.0e7,
            "auc_vol_ratio": 4.0,
            "auc_to_pre_vol_pct": 6.0,
            "auc_to_pre_auc_vol_ratio": 2.0,
            "auc_net": 5.0e7,
            "kp_nuke_flag": False,
        },
        {
            "symbol": "002003.SZ",
            "name": "龙头接力标",
            "m_price": 18.5,
            "auc_pct_chg": 2.8,
            "auc_amt": 5.0e7,
            "auc_vol_ratio": 2.6,
            "auc_to_pre_vol_pct": 4.2,
            "auc_to_pre_auc_vol_ratio": 1.8,
            "auc_net": 1.5e7,
            "kp_nuke_flag": False,
        },
        {
            "symbol": "002004.SZ",
            "name": "断板反抽标",
            "m_price": 10.2,
            "auc_pct_chg": -3.4,
            "auc_amt": 3.2e7,
            "auc_vol_ratio": 1.9,
            "auc_to_pre_vol_pct": 2.6,
            "auc_to_pre_auc_vol_ratio": 1.1,
            "auc_net": -2.0e6,
            "kp_nuke_flag": False,
        },
        {
            "symbol": "600009.SH",
            "name": "高开追高警示",
            "m_price": 15.0,
            "auc_pct_chg": 8.6,
            "auc_amt": 6.0e7,
            "auc_vol_ratio": 3.4,
            "auc_to_pre_vol_pct": 5.2,
            "auc_to_pre_auc_vol_ratio": 2.0,
            "auc_net": 2.5e7,
            "kp_nuke_flag": False,
        },
    ]
    sector_result = {
        "theme_scores": {"T1": {"theme_code": "T1", "theme_name": "人形机器人", "stock_count": 20, "sector_score": 18}},
        "sym_themes": {r["symbol"]: [("T1", "人形机器人")] for r in rows},
        "theme_peer_ranks": {"T1": {r["symbol"]: 1 for r in rows}},
    }
    prev_ctx = {
        "600001.SH": {"prev_amount_yi": 8.0, "prev_is_broken": True, "prev_open_times": 2, "prev_boards": 0, "prev_sector_zt": 4, "ret_10d": 18.0},
        "300002.SZ": {"prev_amount_yi": 6.0, "prev_is_broken": False, "prev_boards": 1, "prev_sector_zt": 4, "ret_10d": 32.0},
        "002003.SZ": {"prev_amount_yi": 10.0, "prev_is_broken": False, "prev_boards": 3, "prev_sector_zt": 4, "ret_10d": 38.0},
        "002004.SZ": {"prev_amount_yi": 7.0, "prev_is_broken": True, "prev_boards": 0, "prev_sector_zt": 3, "ret_10d": 22.0},
        "600009.SH": {"prev_amount_yi": 8.0, "prev_is_broken": False, "prev_boards": 1, "prev_sector_zt": 4, "ret_10d": 25.0},
    }
    fd_map = {"300002.SZ": {"ztwme_0920": 5e7, "ztwme_0925": 9e7}}
    val_map = {r["symbol"]: {"circ_mv_yi": 80.0} for r in rows}

    buyable, bellwethers = score_auction_hunter_candidates(
        rows, sector_result=sector_result, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map
    )
    assert any(b["symbol"] == "300002.SZ" for b in bellwethers)
    assert not any(c["symbol"] == "300002.SZ" for c in buyable)
    flagged = [c for c in buyable if c["symbol"] == "600009.SH"]
    if flagged:
        assert flagged[0]["chg_risk_flag"] is True

    r08_ok = eval_r08_weak_to_strong_auction(
        rows, sector_result=sector_result, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map, emotion_stage="ferment"
    )
    assert any(x["symbol"] == "600001.SH" for x in r08_ok)
    assert (
        eval_r08_weak_to_strong_auction(
            rows, sector_result=sector_result, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map, emotion_stage="ebb"
        )
        == []
    )

    r03_ok = eval_r03_leader_relay_auction(
        rows, sector_result=sector_result, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map, emotion_stage="ferment"
    )
    assert [x["symbol"] for x in r03_ok] == ["002003.SZ"]
    assert (
        eval_r03_leader_relay_auction(
            rows, sector_result=sector_result, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map, emotion_stage="climax"
        )
        == []
    )

    r09_ok = eval_r09_anti_nuke_auction(
        rows, sector_result=sector_result, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map, emotion_stage="ferment", index_regime="NEUTRAL"
    )
    assert [x["symbol"] for x in r09_ok] == ["002004.SZ"]
    assert (
        eval_r09_anti_nuke_auction(
            rows, sector_result=sector_result, fd_map=fd_map, prev_ctx=prev_ctx, valuation_map=val_map, emotion_stage="ferment", index_regime="BEAR"
        )
        == []
    )


def test_dual_scorer_offline_and_mocked_conservative_veto(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "dual.duckdb", DEFAULT_SCHEMA_PATH)
    cfg = Settings(llm_api_key="", llm_pro_model="pro-test", llm_risk_model="risk-test")
    cand = {
        "symbol": "600001.SH",
        "name": "测试股",
        "hunter_score": 76.0,
        "sector_score": 16,
        "auc_pct_chg": 3.5,
        "seal_state": "none",
        "gate_passed": True,
        "is_locked_yizi": False,
        "brief": {"ret_10d": 18.0, "anomaly_safety_distance": {"risk_level": "SAFE"}},
    }
    offline_res = asyncio.run(
        score_candidates_dual_async(
            db,
            [cand],
            trade_date="2026-12-08",
            market_ctx={"emotion_stage": "ferment"},
            samples=1,
            settings=cfg,
        )
    )
    assert len(offline_res) == 1
    assert offline_res[0]["engine_mode"] == "量化规则视图"

    # Mock LLM caller with 3 samples where 1 risk sample vetoes -> conservative OR veto applies
    call_idx = {"n": 0}

    async def _fake_llm(_url, _key, model, _sys, _usr, _temp):
        call_idx["n"] += 1
        if model == "pro-test":
            return {"pro_score": 82, "thesis": "承接强"}
        # 3 samples: risk scores [30, 88, 35] -> median 35, veto True once
        hit = call_idx["n"] % 2 == 0
        return {"k3_risk": 88 if hit else 35, "veto": hit, "risk_reason": "测试否决" if hit else "可控"}

    cfg_online = Settings(llm_api_key="sk-test", llm_pro_model="pro-test", llm_risk_model="risk-test")
    online_res = asyncio.run(
        score_candidates_dual_async(
            db,
            [cand],
            trade_date="2026-12-08",
            market_ctx={"emotion_stage": "ferment"},
            samples=3,
            settings=cfg_online,
            llm_caller=_fake_llm,
        )
    )
    assert online_res[0]["dual_veto"] is True
    assert online_res[0]["dual_ai_prob"] <= 15.0
    assert online_res[0]["verdict_tier"] == "HIGH_RISK"


def test_calibration_settle_and_band_adjust_threshold(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "calib.duckdb", DEFAULT_SCHEMA_PATH)
    d0 = date(2026, 12, 7)
    d1 = date(2026, 12, 8)
    now = datetime(2026, 12, 8, 15, 35, 0)
    db.executemany(
        "INSERT INTO screener_daily_snapshot (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, amount_yi) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (d0, "600001.SH", "样本股", 10.0, 11.0, 9.9, 10.6, 10.0, 6.0, 5.0),
            (d1, "600001.SH", "样本股", 10.7, 11.2, 10.5, 11.1, 10.6, 4.7, 6.0),
        ],
    )
    db.execute(
        """
        INSERT INTO auction_candidates_daily
        (candidate_id, trade_date, symbol, name, strategy_tags_json, hunter_score, hunter_grade,
         sector_name, sector_score, peer_rank, seal_state, dual_ai_prob, is_frozen, created_at,updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ["c1", d0, "600001.SH", "样本股", '["r08_weak_to_strong"]', 78.0, "A", "算力", 16, 1, "none", 74.0, True, datetime(2026,12,7,1,25), datetime(2026,12,7,1,26)],
    )
    settled = settle_auction_outcomes(db, trade_date="2026-12-08")
    assert settled["settled"] == 1

    # Add 22 synthetic outcomes into 70_80 band so sample_count >= 20 activates band_adjust
    for idx in range(22):
        db.execute(
            """INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,name,is_frozen,created_at,updated_at)
            VALUES (?,?,?,'样本',TRUE,?,?)""",
            [f"c_{idx}", d0, f"6001{idx:02d}.SH", datetime(2026, 12, 7, 1, 25), datetime(2026, 12, 7, 1, 26)],
        )
        db.execute(
            """
            INSERT INTO auction_ai_outcomes
            (outcome_id, trade_date, symbol, entry_strategy, ai_prob, hunter_score, sector_score,
             t0_o2c_pct, t1_open_pct, t1_high_pct, t1_close_pct, is_t0_zt, is_big_meat, audited_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [f"o_{idx}", d0, f"6001{idx:02d}.SH", "r08_weak_to_strong", 75.0, 75.0, 15, 1.0, 0.5, 1.0, -2.0, False, False, now],
        )
    bands = recompute_calibration_bands(db, as_of_date="2026-12-08")
    b70 = next(b for b in bands if b["band_key"] == "70_80")
    assert b70["sample_count"] >= 20
    assert b70["band_adjust"] < 0.0
    cal_map = get_latest_calibration_map(db)
    assert "70_80" in cal_map


def test_auction_routes_and_admin_rbac(auction_client, monkeypatch) -> None:
    from zoneinfo import ZoneInfo

    from app.domains.auction import pipeline_service
    from app.routes import auction

    at = datetime(2026, 12, 4, 9, 24, 59, tzinfo=ZoneInfo("Asia/Shanghai"))
    monkeypatch.setattr(auction, "now_cn", lambda: at)
    monkeypatch.setattr(pipeline_service, "now_cn", lambda: at)
    client, db = auction_client

    # Public matrix read works and respects pure-Chinese redline
    res = client.get("/api/v1/auction/matrix", params={"strategy": "all"})
    assert res.status_code == 200
    body = res.json()
    assert "sector_board" in body and "candidates" in body
    raw_txt = json.dumps(body, ensure_ascii=False)
    for forbidden in ("VWAP", "VBP", "DuckDB", "MeoZ", "Stage 3", "O2C", "Prompt"):
        assert forbidden not in raw_txt

    # Unauthenticated requests rejected before any session cookie is set
    assert client.post("/api/v1/auction/run", json={"is_frozen": True}).status_code == 401
    assert client.get("/api/v1/auction/traces/600001.SH").status_code == 401

    # Non-admin authenticated request rejected with 403
    reg_u = client.post("/api/v1/auth/register", json={"username": "auc_user", "password": "password123"})
    user_hdr = {"Authorization": f"Bearer {reg_u.json()['access_token']}"}
    assert client.post("/api/v1/auction/run", headers=user_hdr, json={"is_frozen": True}).status_code == 403

    uid = reg_u.json()["user"]["user_id"]
    db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [uid])
    # An administrator may freeze today's result only after the auction closes.
    rejected = client.post("/api/v1/auction/run", headers=user_hdr, json={"is_frozen": True})
    assert rejected.status_code == 422
    assert "09:25" in rejected.text
    at = at.replace(minute=25, second=0)
    run_res = client.post(
        "/api/v1/auction/run",
        headers=user_hdr,
        json={"is_frozen": True, "run_dual_ai": False, "samples": 1},
    )
    assert run_res.status_code == 200
    assert run_res.json()["ok"] is True

    out_res = client.get("/api/v1/auction/outcomes", params={"days": 30})
    assert out_res.status_code == 200
    assert client.get("/api/v1/auction/traces/999999.SH", headers=user_hdr).status_code == 404
