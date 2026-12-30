"""Regression tests for 09:25 Call-Auction v2: Sector Strength, Dual History & Live Post-Auction Gain."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.auction.history_query_service import (
    get_auction_dates_payload,
    get_sector_auction_history_payload,
    get_stock_auction_history_payload,
)
from app.domains.auction.live_overlay_service import enrich_live_intraday_overlay
from app.domains.auction.sector_members_helper import (
    analyze_auction_tick_pattern,
    backfill_theme_auction_daily,
    extract_fd_minute_timeline,
    parse_fd_seal_amounts,
)
from app.engines.call_auction import (
    classify_sector_strength_grade,
    compute_sector_strength_v3,
    enrich_sector_strength_100,
)
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def test_parse_fd_seal_amounts_timeline_and_tick_patterns() -> None:
    assert parse_fd_seal_amounts({"fa_0920f": 2.5e7, "fa_0925l": 4.0e7}) == (2.5e7, 4.0e7)
    assert parse_fd_seal_amounts({"ztwme20": 1.2e7, "ztwme": 3.0e7}) == (1.2e7, 3.0e7)

    tl = extract_fd_minute_timeline({"fa_0919": 1e7, "fa_0920": 2e7, "fa_0925": 3.5e7})
    assert [x["time"] for x in tl] == ["09:19", "09:20", "09:25"]
    assert tl[-1]["seal_wan"] == 3500.0

    # Pattern 1: 09:19 fake lure cancelled right after 09:20
    lbl_fake, tone_fake = analyze_auction_tick_pattern(
        [
            {"time": "09:18:00", "auc_pct_chg": 8.5, "um_side": "b"},
            {"time": "09:20:03", "auc_pct_chg": 4.2, "um_side": "s"},
            {"time": "09:25:00", "auc_pct_chg": 3.8, "um_side": "s"},
        ]
    )
    assert "诱多" in lbl_fake and tone_fake == "down"

    # Pattern 2: post-09:20 real money surge
    lbl_surge, tone_surge = analyze_auction_tick_pattern(
        [
            {"time": "09:19:00", "auc_pct_chg": 2.0, "um_side": "b"},
            {"time": "09:20:03", "auc_pct_chg": 2.2, "um_side": "b"},
            {"time": "09:25:00", "auc_pct_chg": 5.4, "um_side": "b"},
        ]
    )
    assert "抢筹" in lbl_surge and tone_surge == "up"


def test_sector_strength_without_net_data_and_burst_anomaly_boost() -> None:
    rows: list[dict[str, Any]] = []
    members: list[dict[str, str]] = []
    # 6 large sectors (n=15) without auc_net so strict cross-sectional percentile spans 10..20
    for s_idx, (tcode, tname, strong_k, vr, chg_hi) in enumerate(
        [
            ("T_HOT", "商业航天", 8, 3.2, 6.2),
            ("T_MID1", "题材一", 4, 2.2, 5.5),
            ("T_MID2", "题材二", 3, 1.8, 5.2),
            ("T_MID3", "题材三", 2, 1.5, 5.1),
            ("T_MID4", "题材四", 1, 1.2, 5.0),
            ("T_COLD", "弱势题材", 1, 0.9, 5.0),
        ]
    ):
        for idx in range(15):
            sym = f"60{s_idx:02d}{idx:02d}.SH"
            rows.append(
                {
                    "symbol": sym,
                    "auc_pct_chg": chg_hi if idx < strong_k else (-0.8 if tcode == "T_COLD" else 1.2),
                    "auc_vol_ratio": vr,
                    "auc_net": 0.0,
                }
            )
            members.append({"theme_code": tcode, "theme_name": tname, "symbol": sym})

    res = compute_sector_strength_v3(
        rows,
        members,
        is_live_today=True,
        burst_themes=[{"theme_symbol": "T_HOT", "theme_name": "商业航天", "bid_volume_burst": 4.2, "main_net_amount": 1.8e7}],
    )
    hot = res["theme_scores"]["T_HOT"]
    cold = res["theme_scores"]["T_COLD"]
    assert hot["sector_score"] > cold["sector_score"]
    assert hot["sector_score"] >= 18
    assert hot["is_burst_anomaly"] is True
    assert hot["burst_ratio"] == 4.2
    assert hot["strength_score"] > cold["strength_score"]
    assert hot["strength_score"] >= 80 and hot["strength_grade"] == "S"
    assert hot["strength_breakdown"]["has_net_data"] is False
    assert hot["strength_breakdown"]["breadth_max"] == 50
    assert hot["strength_breakdown"]["momentum_max"] == 40


def test_sector_strength_100_grades_guardrails_and_zero_lookahead() -> None:
    sample_themes = [
        {
            "theme_code": "T_MAIN",
            "theme_name": "商业航天",
            "stock_count": 26,
            "strong_cnt": 9,
            "strong_ratio": 9 / 26,
            "auc_net": 2.1e8,
            "auc_buy": 2.8e8,
            "auc_sell": 7.0e7,
            "bs_ratio": 4.0,
            "out_ratio": 0.18,
            "avg_vr": 3.4,
            "avg_chg": 3.4,
            "has_net_data": True,
            "sector_score": 20,
            "is_emerging_small": False,
            "is_fake_strong": False,
            "is_burst_anomaly": True,
            "burst_ratio": 4.1,
            "avg_live_chg": 6.5,
            "after_auc_premium": 3.1,
        },
        {
            "theme_code": "T_FERMENT",
            "theme_name": "算力应用",
            "stock_count": 38,
            "strong_cnt": 5,
            "strong_ratio": 5 / 38,
            "auc_net": 9.5e7,
            "auc_buy": 1.6e8,
            "auc_sell": 6.5e7,
            "bs_ratio": 1.75,
            "out_ratio": 0.34,
            "avg_vr": 2.2,
            "avg_chg": 1.85,
            "has_net_data": True,
            "sector_score": 18,
            "is_emerging_small": False,
            "is_fake_strong": False,
            "is_burst_anomaly": False,
            "burst_ratio": 0.0,
        },
        {
            "theme_code": "T_ROTATE",
            "theme_name": "消费电子",
            "stock_count": 40,
            "strong_cnt": 3,
            "strong_ratio": 3 / 40,
            "auc_net": 3.2e7,
            "auc_buy": 8.0e7,
            "auc_sell": 4.8e7,
            "bs_ratio": 1.35,
            "out_ratio": 0.42,
            "avg_vr": 1.6,
            "avg_chg": 0.95,
            "has_net_data": True,
            "sector_score": 16,
            "is_emerging_small": False,
            "is_fake_strong": False,
            "is_burst_anomaly": False,
            "burst_ratio": 0.0,
        },
        {
            "theme_code": "T_SMALL",
            "theme_name": "微型题材",
            "stock_count": 7,
            "strong_cnt": 3,
            "strong_ratio": 3 / 7,
            "auc_net": 6.5e7,
            "auc_buy": 8.5e7,
            "auc_sell": 2.0e7,
            "bs_ratio": 2.4,
            "out_ratio": 0.25,
            "avg_vr": 2.8,
            "avg_chg": 3.1,
            "has_net_data": True,
            "sector_score": 17,
            "is_emerging_small": True,
            "is_fake_strong": False,
            "is_burst_anomaly": False,
            "burst_ratio": 0.0,
        },
        {
            "theme_code": "T_FAKE",
            "theme_name": "分歧虚强",
            "stock_count": 30,
            "strong_cnt": 4,
            "strong_ratio": 4 / 30,
            "auc_net": 5.5e7,
            "auc_buy": 1.2e8,
            "auc_sell": 6.5e7,
            "bs_ratio": 1.85,
            "out_ratio": 0.62,
            "avg_vr": 2.5,
            "avg_chg": 1.9,
            "has_net_data": True,
            "sector_score": 14,
            "is_emerging_small": False,
            "is_fake_strong": True,
            "is_burst_anomaly": False,
            "burst_ratio": 0.0,
        },
        {
            "theme_code": "T_WEAK",
            "theme_name": "弱势回落",
            "stock_count": 32,
            "strong_cnt": 0,
            "strong_ratio": 0.0,
            "auc_net": -3.0e7,
            "auc_buy": 2.0e7,
            "auc_sell": 5.0e7,
            "bs_ratio": 0.4,
            "out_ratio": 0.68,
            "avg_vr": 0.9,
            "avg_chg": -0.7,
            "has_net_data": True,
            "sector_score": 10,
            "is_emerging_small": False,
            "is_fake_strong": False,
            "is_burst_anomaly": False,
            "burst_ratio": 0.0,
        },
    ]

    out = enrich_sector_strength_100(sample_themes, bellwether_counts={"T_MAIN": 2}, sort_output=True)
    by_code = {x["theme_code"]: x for x in out}

    # Mainline S-grade with 2 bellwethers & burst ranks #1
    assert out[0]["theme_code"] == "T_MAIN"
    assert by_code["T_MAIN"]["strength_score"] >= 85
    assert by_code["T_MAIN"]["strength_grade"] == "S"
    assert by_code["T_MAIN"]["strength_label"] == "绝对主线"
    assert by_code["T_MAIN"]["strength_breakdown"]["bellwether_cnt"] == 2
    assert by_code["T_MAIN"]["sector_score"] == 20  # legacy 10~20 untouched

    # Fermenting theme lands in A/S band cleanly separated from mainline & rotation
    assert by_code["T_MAIN"]["strength_score"] > by_code["T_FERMENT"]["strength_score"] > by_code["T_ROTATE"]["strength_score"]
    assert 65 <= by_code["T_FERMENT"]["strength_score"] < 85

    # Emerging small-sample capped at <= 86 so micro theme does not outscore monster mainline
    assert by_code["T_SMALL"]["strength_score"] <= 86

    # Fake-strong guardrail caps at <= 58 (cannot enter A/S) with explicit note
    assert by_code["T_FAKE"]["strength_score"] <= 58
    assert by_code["T_FAKE"]["strength_grade"] in {"B", "C"}
    assert by_code["T_FAKE"]["strength_breakdown"]["risk_cap_note"] == "谨防虚强出货封顶"

    # Zero strong stocks / net outflow capped strictly in C grade <= 42
    assert by_code["T_WEAK"]["strength_score"] <= 42
    assert by_code["T_WEAK"]["strength_grade"] == "C"

    # Zero lookahead invariant: altering post-09:30 live change/premium must not change 09:25 score
    altered = [dict(t) for t in sample_themes]
    altered[0]["avg_live_chg"] = -8.0
    altered[0]["after_auc_premium"] = -11.4
    out_altered = enrich_sector_strength_100(altered, bellwether_counts={"T_MAIN": 2}, sort_output=True)
    assert out_altered[0]["strength_score"] == out[0]["strength_score"]
    assert out_altered[0]["strength_breakdown"] == out[0]["strength_breakdown"]
    assert classify_sector_strength_grade(80) == ("S", "绝对主线")
    assert classify_sector_strength_grade(49) == ("C", "偏弱观察")


def _seed_5d_auction_fixture(db: DuckDBClient) -> tuple[list[str], list[str]]:
    dates = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"]
    syms = [f"6005{i:02d}.SH" for i in range(16)]
    codes = [s.split(".")[0] for s in syms]
    member_date = date(2026, 12, 4)  # Friday close, available before the first Monday auction.

    db.executemany(
        "INSERT OR REPLACE INTO stock_directory (symbol, code, name, industry) VALUES (?, ?, ?, ?)",
        [(s, s.split(".")[0], f"航天股{i}", "航天") for i, s in enumerate(syms)],
    )
    db.execute(
        "INSERT OR REPLACE INTO theme_daily_flow (trade_date, theme_code, theme_name) VALUES (?, ?, ?)",
        [member_date, "801999k", "商业航天"],
    )
    db.execute(
        "INSERT OR REPLACE INTO theme_members_cache (trade_date, theme_symbol, symbols_json) VALUES (?, ?, ?)",
        [member_date, "801999k", json.dumps(codes)],
    )

    auc_batch = []
    snap_batch = []
    for d_idx, td in enumerate(dates):
        d_obj = date.fromisoformat(td)
        for i, s in enumerate(syms):
            mp = 10.0 + i * 0.1
            auc_pct = 5.8 - i * 0.25 + d_idx * 0.2
            # Intraday surge above auction for top stocks
            cp = round(mp * (1.0 + (0.04 if i < 6 else -0.015)), 2)
            hp = round(cp * 1.02, 2)
            lp = round(mp * 0.99, 2)
            day_pct = round(auc_pct + (4.0 if i < 6 else -1.5), 2)
            auc_batch.append(
                (d_obj, s, f"航天股{i}", mp, auc_pct, 5e7 - i * 1e6, 50000.0, 2.8, 5.2, 1.8, 1.1, 0.0, 1.5e7, 2e7, 5e6, False)
            )
            snap_batch.append((d_obj, s, f"航天股{i}", mp, hp, lp, cp, 10.0, day_pct, 8.5))
    db.executemany(
        """
        INSERT OR REPLACE INTO daily_auction
        (trade_date, symbol, name, m_price, auc_pct_chg, auc_amt, auc_vol,
         auc_vol_ratio, auc_to_pre_vol_pct, auc_to_pre_auc_vol_ratio,
         auc_turnover_rate, open_bid_pct, auc_net, auc_buy, auc_sell, kp_nuke_flag)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        auc_batch,
    )
    db.executemany(
        """
        INSERT OR REPLACE INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, amount_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        snap_batch,
    )
    return dates, syms


def test_backfill_live_overlay_and_sector_supplement(tmp_path: Path) -> None:
    db = DuckDBClient(tmp_path / "auc_v2.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        reset_redis_runtime(RedisRuntime(""))
        dates, syms = _seed_5d_auction_fixture(db)

        bf = backfill_theme_auction_daily(db, max_days=10)
        assert bf["backfilled_days"] == 5

        cfg = Settings(meoz_api_key="")  # type: ignore[arg-type]
        base_cand = {
            "symbol": syms[0],
            "code": syms[0].split(".")[0],
            "name": "航天股0",
            "strategy_tags": ["r08_weak_to_strong"],
            "strategy_labels": ["主线分歧弱转强"],
            "hunter_score": 82.0,
            "hunter_grade": "A",
            "sector_name": "商业航天",
            "sector_score": 18,
            "peer_rank": 1,
            "seal_state": "none",
            "chg_risk_flag": False,
            "gate_passed": True,
            "veto_reasons": [],
            "dual_ai_prob": 78.0,
            "dual_ai_raw": 78.0,
            "pro_score": 80.0,
            "k3_risk": 15.0,
            "dual_veto": False,
            "verdict_tier": "CORE_MEAT",
            "engine_mode": "量化规则视图",
            "m_price": 10.0,
            "auc_pct_chg": 6.6,
            "auc_amt_yi": 0.5,
            "auc_vol_ratio": 2.8,
            "auc_to_pre_vol_pct": 5.2,
            "auc_net_wan": 1500.0,
            "brief": {},
        }
        sec_row = {"theme_code": "801999k", "theme_name": "商业航天", "sector_score": 18, "avg_chg": 4.2, "stock_count": 16, "strong_cnt": 8}

        # 1. Live intraday overlay + sector reverse-filter Top-10 supplement
        c_out, s_out, _ = enrich_live_intraday_overlay(
            db,
            cfg,
            dates[-1],
            candidates=[base_cand],
            sectors=[sec_row],
            bellwethers=[],
            is_live_today=True,
            phase="FROZEN_0925",
            sector_filter="801999k",
        )
        assert c_out[0]["symbol"] == syms[0]
        assert c_out[0]["is_sector_supplement"] is False
        assert c_out[0]["cur_price"] == 10.4
        assert c_out[0]["after_auc_pct"] == 4.0
        assert c_out[0]["high_from_auc_pct"] is not None and c_out[0]["high_from_auc_pct"] > 4.0
        assert len(c_out[0]["spark_5d"]) == 5
        # Automatically supplemented up to 10 extra constituent leads
        supplements = [x for x in c_out if x["is_sector_supplement"]]
        assert len(supplements) == 10
        assert s_out[0]["avg_live_chg"] is not None
        assert s_out[0]["after_auc_premium"] is not None
        assert 0 <= s_out[0]["strength_score"] <= 100
        assert s_out[0]["strength_grade"] in {"S", "A", "B", "C"}
        assert s_out[0]["candidate_cnt"] == 1
        assert c_out[0]["sector_strength_score"] == s_out[0]["strength_score"]
        assert c_out[0]["sector_strength_grade"] == s_out[0]["strength_grade"]

        # 2. Pre-open honesty check: never fabricate live prices before 09:25 open
        c_pre, s_pre, _ = enrich_live_intraday_overlay(
            db,
            cfg,
            dates[-1],
            candidates=[base_cand],
            sectors=[sec_row],
            bellwethers=[],
            is_live_today=True,
            phase="PREVIEW_0920_0925",
        )
        assert c_pre[0]["quote_status"] == "PRE_OPEN"
        assert c_pre[0]["cur_price"] is None
        assert c_pre[0]["after_auc_pct"] is None
        assert s_pre[0]["avg_live_chg"] is None

        # 3. Calendar, stock N-day history & sector N-day history
        cal = get_auction_dates_payload(db, limit=10)
        assert len(cal["dates"]) == 5 and cal["latest_date"] == "2026-12-11"
        assert cal["dates"][0]["top_sector_name"] == "商业航天"

        st_hist = get_stock_auction_history_payload(db, syms[0], trade_date="2026-12-11", days=10, settings=cfg)
        assert len(st_hist["daily_series"]) == 5
        assert st_hist["daily_series"][0]["t1_close_pct"] is not None

        sec_hist = get_sector_auction_history_payload(db, "801999k", trade_date="2026-12-11", days=10)
        assert sec_hist["theme_name"] == "商业航天"
        assert len(sec_hist["series"]) == 5
        assert all(p["after_auc_premium"] is not None for p in sec_hist["series"])
        assert all(0 <= p["strength_score"] <= 100 for p in sec_hist["series"])
        assert all(p["strength_grade"] in {"S", "A", "B", "C"} for p in sec_hist["series"])
    finally:
        reset_redis_runtime(None)
        db.close()


def test_auction_v2_routes_and_readonly_worker_handoff(legacy_auction, public_workspace, tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("AUCTION_SCORER_VERSION", "v5")
    db = DuckDBClient(tmp_path / "auc_v2_routes.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        reset_db_singleton(db)
        rt = RedisRuntime("")
        reset_redis_runtime(rt)
        seed_database_if_empty(db, force=True)
        _dates, syms = _seed_5d_auction_fixture(db)
        backfill_theme_auction_daily(db, max_days=10)

        app = create_app()
        with TestClient(app) as client:
            r_dates = client.get("/api/v1/auction/dates")
            assert r_dates.status_code == 200
            assert len(r_dates.json()["dates"]) >= 5

            r_sh = client.get(f"/api/v1/auction/stock-history/{syms[0]}", params={"trade_date": "2026-12-11", "days": 10})
            assert r_sh.status_code == 200
            assert len(r_sh.json()["daily_series"]) == 5

            r_sech = client.get("/api/v1/auction/sector-history/801999k", params={"trade_date": "2026-12-11", "days": 10})
            assert r_sech.status_code == 200
            assert len(r_sech.json()["series"]) == 5

            r_mtx = client.get("/api/v1/auction/matrix", params={"trade_date": "2026-12-11", "sector": "801999k"})
            assert r_mtx.status_code == 200
            body = r_mtx.json()
            assert body["active_sector_filter"] == "801999k"
            assert len(body["sector_board"]) >= 1
            assert len(body["candidates"]) >= 1

            # Verify read-only container POST /auction/run offloads to Redis worker queue
            reg = client.post("/api/v1/auth/register", json={"username": "auc_ro_admin", "password": "password123"})
            assert reg.status_code == 200
            db.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", [reg.json()["user"]["user_id"]])
            hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            enqueued: list[tuple[str, dict[str, Any]]] = []
            monkeypatch.setattr(rt, "enqueue_worker_command", lambda act, p=None: enqueued.append((act, dict(p or {}))) or True)
            db.read_only = True
            try:
                r_run = client.post("/api/v1/auction/run", headers=hdr, json={"trade_date": "2026-12-11", "is_frozen": True, "run_dual_ai": False})
                assert r_run.status_code == 200
                assert r_run.json()["ok"] is True and r_run.json()["queued"] is True
                assert enqueued and enqueued[0][0] == "auction_run"
                assert enqueued[0][1]["trade_date"] == "2026-12-11"
            finally:
                db.read_only = False
    finally:
        reset_redis_runtime(None)
        reset_db_singleton(None)
        db.close()
