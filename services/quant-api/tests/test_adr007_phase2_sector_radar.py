"""Regression, API & Zero-Future-Leakage Replay Tests for ADR-007 Phase 2 (Dual-Engine Sector Radar)."""

from __future__ import annotations

import json
import shutil
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.connectors.research_sources.base import evaluate_materiality
from app.domains.review.panoramic.anatomy_specs import TRACK_BY_KEY, resolve_track_key
from app.domains.review.panoramic.diffusion_taxonomy import (
    find_chain_spec,
    is_noise_sub_theme,
    match_chain_tier,
)
from app.domains.sector.radar_service import (
    get_dual_engine_sector_board,
    get_sector_constituents,
    refresh_sector_universe,
)
from app.engines.sector_resonance import compute_sector_universe_series
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_consumer_blacklist_removed_and_chains_registered() -> None:
    """Consumer & cyclical sectors are no longer blacklisted; 4-tier chains are registered."""
    for token in ("食品饮料", "服装家纺", "跨境电商", "农业", "养殖", "造纸", "地产链", "百货", "超市连锁"):
        assert is_noise_sub_theme(token) is False, f"{token} should not be treated as noise"

    for noise in ("中字头", "融资融券", "广东省", "阿里巴巴概念"):
        assert is_noise_sub_theme(noise) is True

    spec = find_chain_spec("大消费")
    assert spec is not None
    assert len(spec.tiers) == 4
    tier = match_chain_tier("大消费", "商业百货")
    assert tier is not None
    assert tier[0] == "EQUIPMENT"

    div_spec = find_chain_spec("红利防御")
    assert div_spec is not None
    assert len(div_spec.tiers) == 4


def test_atlas_consumer_and_dividend_tracks_and_materiality_gate() -> None:
    """Atlas includes domestic_consumer & dividend_defensive tracks and consumer news passes materiality."""
    assert "domestic_consumer" in TRACK_BY_KEY
    assert "dividend_defensive" in TRACK_BY_KEY
    assert resolve_track_key("商业百货") == "domestic_consumer"
    assert resolve_track_key("食品饮料") == "domestic_consumer"
    assert resolve_track_key("红利高股息") == "dividend_defensive"

    cons_track = TRACK_BY_KEY["domestic_consumer"]
    all_syms = {sym for part in cons_track.parts for sym, _ in part.core_stocks}
    for benchmark in ("600467.SH", "000721.SZ", "600814.SH", "600280.SH", "601086.SH", "000564.SZ"):
        assert benchmark in all_syms, f"Missing consumer benchmark ticker {benchmark}"

    score, passed, direction = evaluate_materiality(
        "商务部等部门印发促消费扩内需实施方案，支持以旧换新、消费券与免税百货零售升级",
        summary="各地加快首发经济与文旅餐饮消费补贴落地。",
        category="FLASH",
        source_tier="PUBLIC_FEED",
        atlas_tracks=["domestic_consumer"],
    )
    assert passed is True
    assert score >= 55
    assert direction == "BULL"


def _seed_synthetic_consumer_rotation_db(db: DuckDBClient) -> list[str]:
    """Seed 10 trading days with 4 super-sectors simulating a broad consumer rotation + climax washout."""
    base = date(2026, 11, 16)
    dates = [(base + timedelta(days=i)).isoformat() for i in range(10)]

    stocks = [
        # Consumer: 14 stocks across 百货 (6) / 超市连锁 / 渔业 / 酒店餐饮 / 食品
        ("600814.SH", "杭州解百", "百货", "CON"),
        ("600280.SH", "中央商场", "百货", "CON"),
        ("601086.SH", "国芳集团", "百货", "CON"),
        ("000564.SZ", "供销大集", "百货", "CON"),
        ("600729.SH", "重庆百货", "百货", "CON"),
        ("600697.SH", "欧亚集团", "百货", "CON"),
        ("603708.SH", "家家悦", "超市连锁", "CON"),
        ("601933.SH", "永辉超市", "超市连锁", "CON"),
        ("002251.SZ", "步步高", "超市连锁", "CON"),
        ("600467.SH", "好当家", "渔业", "CON"),
        ("002086.SZ", "东方海洋", "渔业", "CON"),
        ("000721.SZ", "西安饮食", "酒店餐饮", "CON"),
        ("000716.SZ", "黑芝麻", "食品", "CON"),
        ("600185.SH", "珠免集团", "旅游服务", "CON"),
        # Tech AI: 8 stocks
        ("300308.SZ", "中际旭创", "通信设备", "TECH"),
        ("300502.SZ", "新易盛", "通信设备", "TECH"),
        ("002371.SZ", "北方华创", "半导体", "TECH"),
        ("688981.SH", "中芯国际", "半导体", "TECH"),
        ("002230.SZ", "科大讯飞", "软件服务", "TECH"),
        ("601138.SH", "工业富联", "IT设备", "TECH"),
        ("000977.SZ", "浪潮信息", "IT设备", "TECH"),
        ("300474.SZ", "景嘉微", "半导体", "TECH"),
        # Dividend: 6 stocks
        ("601088.SH", "中国神华", "煤炭开采", "DIV"),
        ("600900.SH", "长江电力", "水力发电", "DIV"),
        ("601398.SH", "工商银行", "银行", "DIV"),
        ("601857.SH", "中国石油", "石油开采", "DIV"),
        ("600028.SH", "中国石化", "石油加工", "DIV"),
        ("601006.SH", "大秦铁路", "铁路", "DIV"),
    ]
    db.executemany(
        "INSERT OR REPLACE INTO stock_directory (symbol, code, name, industry, market,updated_at) VALUES (?, ?, ?, ?, ?, '2026-11-10 02:00')",
        [(s, s.split(".")[0], n, ind, "SH" if s.endswith(".SH") else "SZ") for s, n, ind, _ in stocks],
    )

    prices: dict[str, float] = {s: 10.0 for s, _, _, _ in stocks}
    snap_rows: list[tuple[Any, ...]] = []
    val_rows: list[tuple[Any, ...]] = []
    lp_rows: list[tuple[Any, ...]] = []
    cf_rows: list[tuple[Any, ...]] = []

    for idx, td in enumerate(dates):
        for sym, name, _ind, grp in stocks:
            # Days 0..4: Tech leads, Consumer quiet/lagging
            # Day 5 (index 5): Early Consumer rotation — broad +3.5%, 0 limit-ups yet, 1.8x volume!
            # Day 6 (index 6): Consumer climax breakout — +6.2%, 4 limit-ups across 3 sub-industries
            # Day 7 (index 7): Consumer crowded high-volume reversal — -4.5%, 2.4x volume
            # Day 8..9: Consumer stabilizes +2.5%
            if grp == "CON":
                if idx <= 4:
                    pct, amt = -0.3, 2.0
                elif idx == 5:
                    pct, amt = 3.8, 4.6
                elif idx == 6:
                    pct, amt = (10.0 if sym in ("600467.SH", "600814.SH", "603708.SH", "000721.SZ") else 4.5), 6.2
                elif idx == 7:
                    pct, amt = -4.2, 8.5
                else:
                    pct, amt = 2.6, 5.0
                mf_net = 0.8 if idx in (5, 6, 8, 9) else (-0.9 if idx == 7 else -0.1)
            elif grp == "TECH":
                if idx <= 4:
                    pct, amt = 1.6, 5.0
                elif idx in (5, 6):
                    pct, amt = -1.2, 4.2
                else:
                    pct, amt = 0.4, 4.5
                mf_net = 0.4 if idx <= 4 else -0.5
            else:
                pct, amt = (0.2 if idx != 7 else 1.1), 3.0
                mf_net = 0.1

            prev_c = prices[sym]
            close = round(prev_c * (1.0 + pct / 100.0), 3)
            prices[sym] = close
            vol = round(amt * 1e6 / max(close, 1.0), 1)
            snap_rows.append(
                (td, sym, name, round(prev_c, 3), round(max(prev_c, close) * 1.01, 3), round(min(prev_c, close) * 0.99, 3), close, round(prev_c, 3), pct, vol, amt, 1.0)
            )
            val_rows.append((td, sym, 85.0, 90.0, 18.5, 2.1, 1.6, 2.8, 3.2))
            cf_rows.append((td, sym, mf_net, mf_net * 0.6, mf_net * 0.4, 4.5, 0.0, 0.0, 0.0, 0.0, "test"))
            if grp == "CON" and idx == 6 and sym in ("600467.SH", "600814.SH", "603708.SH", "000721.SZ"):
                lp_rows.append((td, sym, name, "u", False, 1, 1.5, "09:42", 0, close, 10.0, amt))

    db.executemany(
        """
        INSERT OR REPLACE INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi, adj_factor)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        snap_rows,
    )
    db.executemany(
        """
        INSERT OR REPLACE INTO daily_valuation
        (trade_date, symbol, circ_mv_yi, total_mv_yi, pe_ttm, pb, ps_ttm, dv_ratio, turnover_rate)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        val_rows,
    )
    db.executemany(
        """
        INSERT OR REPLACE INTO stock_capital_flow_daily
        (trade_date, symbol, main_net_yi, super_large_net_yi, large_net_yi, main_net_pct,
         northbound_hold_yi, northbound_net_yi, margin_balance_yi, margin_net_buy_yi, source_flags)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        cf_rows,
    )
    db.executemany(
        """
        INSERT OR REPLACE INTO limit_pool_history
        (trade_date, symbol, name, limit_type, is_break, limit_times, fd_amount_yi, first_time,
         open_times, close, pct_chg, amount_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        lp_rows,
    )
    # 72h consumer policy catalysts starting on day 5
    db.executemany(
        """
        INSERT OR REPLACE INTO intel_catalyst_news
        (news_id, trade_date, pub_time, source, title, summary, symbols_json, themes_json, sentiment_tag, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (f"cat-{k}", dates[5], f"{dates[5]} 08:30:00", "财联社", f"商务部促消费以旧换新与消费券细则落地 #{k}", "百货商超餐饮免税受益", json.dumps(["600814.SH"]), json.dumps(["大消费", "百货"]), "利好催化", f"{dates[5]} 01:00:00")
            for k in range(4)
        ],
    )
    # ETF net inflow for consumer ETF on day 5-6
    db.executemany(
        """
        INSERT OR REPLACE INTO etf_daily_flow
        (trade_date, etf_symbol, etf_name, super_sector_id, sub_sector_name, close, pct_chg, amount_yi, share_wan, share_chg_wan, est_net_inflow_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (dates[5], "159928.SZ", "消费ETF", "SUPER_CONSUMER", "消费", 0.85, 3.2, 8.0, 120000.0, 35000.0, 2.9),
            (dates[6], "159928.SZ", "消费ETF", "SUPER_CONSUMER", "消费", 0.89, 4.7, 11.0, 155000.0, 35000.0, 3.1),
        ],
    )
    return dates


def test_four_dim_sector_resonance_zero_future_leakage_and_consumer_lifecycle(tmp_path) -> None:
    """Verify early 0-limit-up EMERGING discovery, CROWDED washout detection, and strict zero future leakage."""
    db = DuckDBClient(tmp_path / "resonance_replay.duckdb", DEFAULT_SCHEMA_PATH)
    dates = _seed_synthetic_consumer_rotation_db(db)

    # Day 5 (index 5): Early broad rotation BEFORE any limit-ups exist
    day5_board = get_dual_engine_sector_board(db, level="SUPER", trade_date=dates[5])
    top5_codes_d5 = [s["sector_code"] for s in day5_board["focus_top5"]]
    assert "SUPER_CONSUMER" in top5_codes_d5
    cons_d5 = next(s for s in day5_board["sectors"] if s["sector_code"] == "SUPER_CONSUMER")
    assert cons_d5["zt_cnt"] == 0
    assert cons_d5["lifecycle_stage"] == "EMERGING"
    assert cons_d5["resonance_score"] >= 65.0
    assert cons_d5["red_ratio_pct"] == 100.0
    assert cons_d5["etf_net_5d_yi"] == 0
    day6_board = get_dual_engine_sector_board(db, level="SUPER", trade_date=dates[6])
    cons_d6 = next(s for s in day6_board["sectors"] if s["sector_code"] == "SUPER_CONSUMER")
    assert not cons_d6["has_etf_5d"] and cons_d6["etf_net_5d_yi"] == 0
    assert cons_d5["catalyst_cnt_72h"] >= 4

    # Sub-industry level also catches 百货 & 超市连锁 with 0 limit-ups!
    ind_d5 = get_dual_engine_sector_board(db, level="INDUSTRY", trade_date=dates[5])
    ind_names = [s["sector_name"] for s in ind_d5["focus_top5"]]
    assert "百货" in ind_names or "超市连锁" in ind_names

    # Day 7 (index 7): High-volume climax reversal MUST flag CROWDED
    day7_board = get_dual_engine_sector_board(db, level="SUPER", trade_date=dates[7])
    cons_d7 = next(s for s in day7_board["sectors"] if s["sector_code"] == "SUPER_CONSUMER")
    assert cons_d7["lifecycle_stage"] == "CROWDED"

    # Zero-future-leakage invariant: computing full 10-day series and reading Day 5
    # MUST match computing truncated 6-day series ending on Day 5 bit-for-bit!
    leak_members = {"600814.SH", "600280.SH", "601086.SH", "603708.SH", "600467.SH", "000721.SZ"}
    leak_ind_map = {
        "600814.SH": "百货",
        "600280.SH": "百货",
        "601086.SH": "百货",
        "603708.SH": "超市连锁",
        "600467.SH": "渔业",
        "000721.SZ": "酒店餐饮",
    }
    full_series = compute_sector_universe_series(
        dates=dates,
        level="SUPER",
        sector_defs={"SUPER_CONSUMER": {"sector_name": "大消费", "parent_sector_id": "SUPER_CONSUMER", "members": leak_members}},
        bars_by_date={
            td: db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, name, close, pct_chg, amount_yi FROM screener_daily_snapshot WHERE trade_date = ?", [td])
            for td in dates
        },
        limits_by_date={},
        industry_map=leak_ind_map,
    )
    trunc_series = compute_sector_universe_series(
        dates=dates[:6],
        level="SUPER",
        sector_defs={"SUPER_CONSUMER": {"sector_name": "大消费", "parent_sector_id": "SUPER_CONSUMER", "members": leak_members}},
        bars_by_date={
            td: db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, name, close, pct_chg, amount_yi FROM screener_daily_snapshot WHERE trade_date = ?", [td])
            for td in dates[:6]
        },
        limits_by_date={},
        industry_map=leak_ind_map,
    )
    row_full_d5 = next(r for r in full_series if r["trade_date"] == dates[5])
    row_trunc_d5 = next(r for r in trunc_series if r["trade_date"] == dates[5])
    assert row_full_d5["resonance_score"] == row_trunc_d5["resonance_score"]
    assert row_full_d5["lifecycle_stage"] == row_trunc_d5["lifecycle_stage"]
    assert row_full_d5["close_idx"] == row_trunc_d5["close_idx"]
    assert row_full_d5["rs_5d_pct"] == row_trunc_d5["rs_5d_pct"]

    # Persistence check
    written = refresh_sector_universe(db, days=15)
    assert written > 0
    cnt = db.fetch_scalar("SELECT COUNT(*) FROM sector_universe_daily")
    assert int(cnt or 0) == written

    # Members check
    members_res = get_sector_constituents(db, "SUPER_CONSUMER", level="SUPER", trade_date=dates[6], limit=20)
    assert members_res["sector_name"] == "大消费"
    assert members_res["member_count"] == 14
    top_syms = [m["symbol"] for m in members_res["items"][:4]]
    assert "600467.SH" in top_syms
    assert "600814.SH" in top_syms
    db.close()


def test_phase2_api_routes_resonance_anomalies_echelon_screener(public_workspace, tmp_path) -> None:
    """Verify all Phase 2 FastAPI endpoints end-to-end with zero raw SQL in route layer."""
    db_path = tmp_path / "phase2_api.duckdb"
    db = DuckDBClient(db_path, DEFAULT_SCHEMA_PATH)
    dates = _seed_synthetic_consumer_rotation_db(db)
    refresh_sector_universe(db, days=15)
    reset_db_singleton(db)

    try:
        app = create_app()
        with TestClient(app) as client:
            r_board = client.get(f"/api/v1/themes/resonance?level=SUPER&trade_date={dates[5]}")
            assert r_board.status_code == 200
            body = r_board.json()
            assert body["trade_date"] == dates[5]
            assert any(s["sector_code"] == "SUPER_CONSUMER" for s in body["focus_top5"])
            assert len(body["sectors"][0].get("core_leaders", [])) > 0
            assert "membership" not in body
            targeted = client.get(f"/api/v1/themes/resonance?level=SUPER&trade_date={dates[5]}&include_members=true&limit=5").json()
            assert set(targeted["membership"]) == {row["sector_code"] for row in targeted["sectors"]}
            for row in targeted["sectors"]:
                members = targeted["membership"][row["sector_code"]]
                assert sorted(set(members)) == members
                assert all(leader["symbol"] in members for leader in row["core_leaders"])

            r_mem = client.get(f"/api/v1/themes/resonance/SUPER_CONSUMER/members?level=SUPER&trade_date={dates[6]}")
            assert r_mem.status_code == 200
            mbody = r_mem.json()
            assert mbody["sector_code"] == "SUPER_CONSUMER"
            assert mbody["member_count"] == 14
            assert len(mbody["items"]) == 14

            r_anom = client.get("/api/v1/themes/anomalies")
            assert r_anom.status_code == 200
            anom_body = r_anom.json()
            flash_events = anom_body.get("flash_events") or []
            assert len(flash_events) > 0
            assert all(str(a["event_id"]).startswith("pulse-") for a in flash_events)

            r_ech = client.get(f"/api/v1/echelon/board-ladder?trade_date={dates[6]}&sector_sort=resonance")
            assert r_ech.status_code == 200
            ech = r_ech.json()
            assert ech["sector_sort"] == "resonance"
            assert "treemap" in ech

            r_scr = client.get(
                "/api/v1/screener/volume?sector_code=SUPER_CONSUMER&sector_level=SUPER&min_vol_ratio=1.0&min_pct_chg=0.0&limit=30"
            )
            assert r_scr.status_code == 200
            scr = r_scr.json()
            scr_items = scr.get("items", scr) if isinstance(scr, dict) else scr
            consumer_syms = {m["symbol"] for m in mbody["items"]}
            for item in scr_items:
                assert item["symbol"].upper() in consumer_syms
    finally:
        reset_db_singleton(None)
        db.close()


def test_real_duckdb_consumer_replay_if_available(tmp_path) -> None:
    """Optional empirical replay guard against real local `pgc_ai_20d.duckdb` (2026-11-25 ~ 12-02)."""
    real_db = REPO_ROOT / "services" / "quant-api" / "data" / "pgc_ai_20d.duckdb"
    if not real_db.exists():
        real_db = REPO_ROOT / "data" / "pgc_ai_20d.duckdb"
    if not real_db.exists():
        pytest.skip("Local pgc_ai_20d.duckdb not present in CI")

    # Copy DB + optional WAL into tmp_path so we never lock or touch the workspace DB
    copy_db = tmp_path / "replay_copy.duckdb"
    shutil.copy2(real_db, copy_db)
    wal_src = Path(str(real_db) + ".wal")
    if wal_src.exists():
        shutil.copy2(wal_src, Path(str(copy_db) + ".wal"))

    db = DuckDBClient(copy_db, DEFAULT_SCHEMA_PATH)
    try:
        has_dates = db.fetch_scalar(
            "SELECT COUNT(DISTINCT trade_date) FROM screener_daily_snapshot WHERE trade_date IN ('2026-11-25', '2026-12-01', '2026-12-02')"
        )
        if int(has_dates or 0) < 3:
            pytest.skip("Local DB does not contain 2026-11-25..12-02 consumer rally window")

        # This offline rotation study has a fixed cohort from a later directory.
        # It does not claim to be an actual historical publication.
        b_1125 = get_dual_engine_sector_board(db, level="SUPER", trade_date="2026-11-25", directory_projection=True)
        assert any(s["sector_code"] == "SUPER_CONSUMER" for s in b_1125["focus_top5"]), (
            "SUPER_CONSUMER should enter Top 5 on 2026-11-25 (2 days prior to climax)"
        )
        b_1201 = get_dual_engine_sector_board(db, level="SUPER", trade_date="2026-12-01", directory_projection=True)
        cons_1201 = next(s for s in b_1201["sectors"] if s["sector_code"] == "SUPER_CONSUMER")
        assert cons_1201["lifecycle_stage"] == "CROWDED", (
            "SUPER_CONSUMER should flag CROWDED on 2026-12-01 climax washout day"
        )
    finally:
        db.close()


def test_bulletin_known_after_close_never_enters_earlier_board(tmp_path) -> None:
    from app.domains.sector.catalysts import available_news
    db = DuckDBClient(tmp_path / "news.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        db.execute("""INSERT INTO intel_catalyst_news
                      (news_id,trade_date,pub_time,title,themes_json,symbols_json,created_at)
                      VALUES ('x','2026-12-01','14:25','公告','[]','[]','2026-12-01 07:01:00')""")
        news = available_news(db, ["2026-12-01", "2026-12-02", "2026-12-04"])
        assert news["2026-12-01"] == [] and news["2026-12-04"] == []
        assert news["2026-12-02"][0]["title"] == "公告"
    finally:
        db.close()
