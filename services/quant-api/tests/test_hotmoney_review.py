"""Unit & API contract tests for the Hot-Money Veteran Post-Market Review Engine."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.engines.seat_authenticity import classify_theme_multiday, verify_seat_authenticity
from app.main import create_app
from app.services.hotmoney_review_service import (
    _build_dragon_tiger_section,
    _compute_day_temp_and_stage,
    _compute_ladder_gaps,
    get_hotmoney_panoramic_review,
)
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.seed_loader import seed_database_if_empty


def test_emotion_cycle_6_stage_classification() -> None:
    # 1. Textbook climax day (broad rally, huge limit-ups, low break rate)
    t_c, k_c, l_c, _, _ = _compute_day_temp_and_stage(
        up_cnt=5200,
        down_cnt=200,
        zt_cnt=280,
        dt_cnt=0,
        break_rate=10.0,
        max_board=6,
        l2_up_rate=55.0,
        deep_retrace=3,
        prev_temp=45,
    )
    assert k_c == "climax" and l_c == "高潮" and t_c >= 80

    # 2. High-break-rate divergence day after climax (NOT ice!)
    t_d, k_d, l_d, _, _ = _compute_day_temp_and_stage(
        up_cnt=1950,
        down_cnt=3500,
        zt_cnt=54,
        dt_cnt=2,
        break_rate=55.7,
        max_board=4,
        l2_up_rate=31.0,
        deep_retrace=51,
        prev_temp=94,
    )
    assert k_d == "diverge" and l_d == "分歧"
    assert t_d < t_c

    # 3. Freezing panic ice day
    _, k_i, l_i, _, _ = _compute_day_temp_and_stage(
        up_cnt=580,
        down_cnt=4900,
        zt_cnt=50,
        dt_cnt=43,
        break_rate=37.0,
        max_board=5,
        l2_up_rate=30.0,
        deep_retrace=20,
        prev_temp=28,
    )
    assert k_i == "ice" and l_i == "冰点"


def test_dragon_tiger_hotmoney_quant_lasa_attribution_and_dedup() -> None:
    hm_entries = [
        ("国泰海通上海长宁区江苏路", "章盟主", "一线顶级游资"),
        ("国盛宁波桑田路", "宁波桑田路", "一线短线游资"),
        ("中国国际金融上海分公司", "量化基金", "量化高频"),
    ]
    lhb_stocks = [
        {
            "symbol": "002579",
            "name": "中京电子",
            "close": 12.5,
            "pct_chg": 10.0,
            "turnover_rate": 24.5,
            "amount": 22e8,
            "lhb_buy": 4e8,
            "lhb_sell": 1.5e8,
            "lhb_amount": 5.5e8,
            "net_amount": 2.5e8,
            "amount_rate": 25.0,
            "reason": "涨幅偏离值达7%",
        },
        {
            "symbol": "002685",
            "name": "华东重机",
            "close": 8.9,
            "pct_chg": -6.2,
            "turnover_rate": 32.0,
            "amount": 18e8,
            "lhb_buy": 1.2e8,
            "lhb_sell": 2.8e8,
            "lhb_amount": 4.0e8,
            "net_amount": -1.6e8,
            "amount_rate": 22.0,
            "reason": "换手率达20%",
        },
        {
            "symbol": "002999",
            "name": "量化测试股",
            "close": 19.0,
            "pct_chg": 10.0,
            "turnover_rate": 18.0,
            "amount": 10e8,
            "lhb_buy": 2.0e8,
            "lhb_sell": 0.5e8,
            "lhb_amount": 2.5e8,
            "net_amount": 1.5e8,
            "amount_rate": 25.0,
            "reason": "涨幅偏离值达7%",
        },
    ]
    lhb_seats = [
        # 中京电子: 章盟主 + 宁波桑田路合力主封 (章盟主 appears on both sides -> must dedup!)
        {"symbol": "002579", "name": "中京电子", "side": 0, "seat_name": "国泰海通证券股份有限公司上海长宁区江苏路证券营业部", "buy": 130000000, "sell": 1000000, "net_buy": 129000000},
        {"symbol": "002579", "name": "中京电子", "side": 1, "seat_name": "国泰海通证券股份有限公司上海长宁区江苏路证券营业部", "buy": 130000000, "sell": 1000000, "net_buy": 129000000},
        {"symbol": "002579", "name": "中京电子", "side": 0, "seat_name": "国盛证券股份有限公司宁波桑田路证券营业部", "buy": 45000000, "sell": 0, "net_buy": 45000000},
        # 华东重机: 2 Lasa seats buying while 章盟主 sells -> 拉萨天团接盘警惕
        {"symbol": "002685", "name": "华东重机", "side": 0, "seat_name": "东方财富证券股份有限公司拉萨团结路第一证券营业部", "buy": 28000000, "sell": 5000000, "net_buy": 23000000},
        {"symbol": "002685", "name": "华东重机", "side": 0, "seat_name": "东方财富证券股份有限公司拉萨东环路第二证券营业部", "buy": 22000000, "sell": 4000000, "net_buy": 18000000},
        {"symbol": "002685", "name": "华东重机", "side": 1, "seat_name": "国泰海通证券股份有限公司上海长宁区江苏路证券营业部", "buy": 0, "sell": 140000000, "net_buy": -140000000},
        # 量化测试股: 2 quant seats -> MUST classify as 量化主导防砸 (not 游资合力)
        {"symbol": "002999", "name": "量化测试股", "side": 0, "seat_name": "中国国际金融股份有限公司上海分公司", "buy": 60000000, "sell": 0, "net_buy": 60000000},
        {"symbol": "002999", "name": "量化测试股", "side": 0, "seat_name": "中国国际金融股份有限公司上海分公司", "buy": 40000000, "sell": 0, "net_buy": 40000000},
    ]
    res = _build_dragon_tiger_section("2026-11-26", lhb_stocks, lhb_seats, hm_entries, {})
    by_code = {x["code"]: x for x in res["listed_stocks"]}
    assert by_code["002579"]["structure_tag"] == "真游资合力主封"
    assert by_code["002685"]["structure_tag"] == "拉萨天团接盘警惕"
    assert by_code["002685"]["category"] == "lasa"
    assert by_code["002999"]["structure_tag"] == "量化/混居主导防砸"

    # Dedup check: 章盟主 net = +12900w (中京) - 14000w (华东) = -1100w (NOT doubled to +11800w)
    zmz = next(t for t in res["active_traders"] if t["name"] == "章盟主")
    assert abs(zmz["net_buy_wan"] - (-1100.0)) < 1.0


def test_multiday_mainline_rejects_oversold_rebound_trap() -> None:
    # 1. CPO / 光通信 fell -13.9% over prior 9 days -> 1-day +11.5% bounce MUST be 超跌反抽 (NOT 持续主线!)
    cpo = classify_theme_multiday(
        theme_name="光通信",
        pct_today=11.56,
        main_net_today_yi=180.0,
        zt_count=10,
        has_multi_board=True,
        prior_4d_pct=0.14,
        prior_9d_pct=-13.90,
        cum_5d_pct=11.69,
        cum_10d_pct=-2.34,
        net_5d_yi=454.1,
        top_days_5d=3,
        has_history=True,
    )
    assert cpo["tier_tag"] == "超跌反抽"
    assert cpo["trend_pos"] == "下降通道"

    # 2. True sustained mainline: positive 10D & 5D uptrend, 4/5 top days, net inflow + multi-board
    real_ml = classify_theme_multiday(
        theme_name="人工智能",
        pct_today=4.8,
        main_net_today_yi=120.0,
        zt_count=9,
        has_multi_board=True,
        prior_4d_pct=6.5,
        prior_9d_pct=9.2,
        cum_5d_pct=11.3,
        cum_10d_pct=14.0,
        net_5d_yi=260.0,
        top_days_5d=4,
        has_history=True,
    )
    assert real_ml["tier_tag"] == "持续主线"
    assert real_ml["trend_pos"] == "上升趋势"


def test_seat_authenticity_four_dimensions() -> None:
    # 1. High-confidence genuine big ticket for 章盟主 (1.3亿)
    r_high = verify_seat_authenticity(
        role_type="HOT",
        trader_name="章盟主",
        norm_seat_name="国泰海通上海长宁区江苏路",
        buy_wan=13000.0,
        sell_wan=100.0,
        net_wan=12900.0,
        is_buy_side=True,
        is_buy1_solo=False,
        buy1_ratio=0.35,
        lasa_buy_seat_count=0,
        stock_amount_yi=22.0,
        stock_pct_chg=10.0,
        stock_turnover_rate=18.0,
    )
    assert r_high["auth_grade"] == "HIGH"

    # 2. Tiny 350w ticket on 呼家楼 branch -> 疑似蹭席
    r_susp = verify_seat_authenticity(
        role_type="HOT",
        trader_name="呼家楼",
        norm_seat_name="中信建投北京朝外大街",
        buy_wan=350.0,
        sell_wan=0.0,
        net_wan=350.0,
        is_buy_side=True,
        is_buy1_solo=False,
        buy1_ratio=0.2,
        lasa_buy_seat_count=0,
        stock_amount_yi=6.0,
        stock_pct_chg=9.9,
        stock_turnover_rate=15.0,
    )
    assert r_susp["auth_grade"] == "SUSPECT"

    # 3. Same-day symmetric wash T-trading -> MIXED_QUANT
    r_wash = verify_seat_authenticity(
        role_type="HOT",
        trader_name="章盟主",
        norm_seat_name="国泰海通上海长宁区江苏路",
        buy_wan=4200.0,
        sell_wan=3900.0,
        net_wan=300.0,
        is_buy_side=True,
        is_buy1_solo=False,
        buy1_ratio=0.3,
        lasa_buy_seat_count=0,
        stock_amount_yi=12.0,
        stock_pct_chg=2.5,
        stock_turnover_rate=25.0,
    )
    assert r_wash["auth_grade"] == "MIXED_QUANT"

    # 4. Famous branch buy-1 solo + 2 Lasa seats -> SPOOF_RISK (警惕套壳)
    r_spoof = verify_seat_authenticity(
        role_type="HOT",
        trader_name="湖州劳动路",
        norm_seat_name="华鑫湖州劳动路",
        buy_wan=2800.0,
        sell_wan=0.0,
        net_wan=2800.0,
        is_buy_side=True,
        is_buy1_solo=True,
        buy1_ratio=0.52,
        lasa_buy_seat_count=2,
        stock_amount_yi=4.2,
        stock_pct_chg=10.0,
        stock_turnover_rate=28.0,
    )
    assert r_spoof["auth_grade"] == "SPOOF_RISK"


def test_ladder_gap_detection() -> None:
    rows = [
        {"name": "空间龙A", "limit_times": 6},
        {"name": "中位B", "limit_times": 4},
        {"name": "首板C", "limit_times": 1},
    ]
    gaps, alert = _compute_ladder_gaps(rows)
    assert len(gaps) == 6
    assert "5板" in alert and "3板" in alert


@pytest.fixture()
def offline_review_client(public_workspace, tmp_path):
    db = DuckDBClient(tmp_path / "hm_rev.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    seed_database_if_empty(db, force=True)

    td = date(2026, 11, 25)
    db.executemany(
        """
        INSERT OR REPLACE INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (td, "603960.SH", "克来机电", 25.0, 27.5, 24.8, 27.5, 25.0, 10.0, 200000.0, 14.5),
            (td, "300502.SZ", "新易盛", 100.0, 118.0, 99.0, 116.0, 100.0, 16.0, 300000.0, 48.0),
            (td, "002579.SZ", "中京电子", 10.5, 11.0, 9.8, 10.0, 10.0, 0.0, 250000.0, 11.2),
            (td - timedelta(days=1), "603960.SH", "克来机电", 22.8, 25.0, 22.5, 25.0, 22.73, 10.0, 180000.0, 12.0),
        ],
    )
    db.executemany(
        """
        INSERT OR REPLACE INTO limit_pool_history
        (trade_date, symbol, name, limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, pct_chg, amount_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (td, "603960.SH", "克来机电", "u", False, 5, 3.2, "09:35", 0, 27.5, 10.0, 14.5),
            (td, "002579.SZ", "中京电子", "u", True, 2, 0.0, "13:20", 2, 10.0, 0.0, 11.2),
        ],
    )

    app = create_app()
    with TestClient(app) as c:
        yield c, db
    reset_db_singleton(None)


def test_offline_panoramic_contract_and_zero_jargon(offline_review_client, monkeypatch) -> None:
    _client, db = offline_review_client
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _self: False)
    offline_settings = Settings(meoz_api_key=None, llm_api_key=None)

    # An unrecorded relationship is never populated using unrelated movers.
    bare = get_hotmoney_panoramic_review(db, trade_date="2026-11-25", settings=offline_settings)
    assert bare["diffusion_map"]["branch_nodes"] == []
    assert all(not m["roles"] for m in bare["mainline_and_height"]["mainlines"])
    assert bare["emotion_header"]["pulse_metrics"]["main_net_yi"] is None
    # Supply an explicit overlap and a full five-day volume baseline, then verify the original graph contract.
    td = date(2026, 11, 25)
    symbols = ["603960.SH", "300502.SZ", "002579.SZ", "000001.SZ", "600000.SH", "600001.SH"]
    db.executemany(
        """INSERT OR REPLACE INTO screener_daily_snapshot
        (trade_date, symbol, name, open, high, low, close, prev_close, pct_chg, vol, amount_yi)
        VALUES (?, ?, ?, 10, 10.3, 9.9, 10.2, 10, 2, 3000, 3)""",
        [(td - timedelta(days=d), s, "样本股") for d in range(6) for s in symbols if d > 0 or s in symbols[3:]],
    )
    parent = "HUAWEI"
    sessions = db.fetchall_dicts("SELECT trade_date FROM theme_rotation_daily WHERE theme_id='HUAWEI' AND trade_date<=? ORDER BY trade_date DESC LIMIT 5", [td])
    db.executemany(
        """INSERT INTO theme_rotation_daily (trade_date, theme_id, theme_name, heat_score, sector_gain_pct, net_inflow_yi)
           VALUES (?, 'SUB', '液冷散热', -1, 1.2, 3)""", [(r["trade_date"],) for r in sessions],
    )
    db.executemany("INSERT INTO theme_members_cache VALUES (?, ?, ?)", [(td, code, json.dumps(symbols)) for code in (parent, "SUB")])
    data = get_hotmoney_panoramic_review(db, trade_date="2026-11-25", settings=offline_settings)
    assert data["trade_date"] == "2026-11-25"
    assert len(data["emotion_header"]["stages"]) == 6
    assert data["emotion_header"]["one_liner"]
    assert len(data["mainline_and_height"]["height_battle"]["space_dragons"]) >= 1
    assert len(data["noodle_warnings"]["broken_boards"]) >= 1
    assert len(data["noodle_warnings"]["deep_retrace_traps"]) >= 1
    assert data["play_script"]["full_review_text"]
    focus = data["focus_watchlist"]
    selected = {s["symbol"] for tier in ("tier_a","tier_b","tier_c") for s in focus[tier]}
    assert {s["symbol"] for s in data["play_script"]["anchors"]} <= selected
    assert not selected and not data["play_script"]["anchors"]
    assert "diffusion_map" in data and not data["diffusion_map"]["branch_nodes"]  # Missing history.
    assert "broken_board_watch" in data and len(data["broken_board_watch"]) >= 1

    # Strict AGENTS.md zero-tech-jargon check
    serialized = json.dumps(data, ensure_ascii=False)
    for forbidden in ("VWAP", "VBP", "SOP", "DuckDB", "MeoZ", "JWT", "JSON", "Treemap", "NaN", "Infinity"):
        assert forbidden not in serialized


def test_diffusion_map_noise_filtering_and_hybrid_chain_ranking() -> None:
    from app.domains.review.panoramic.diffusion_map import build_diffusion_map

    mainlines = [
        {
            "theme_symbol": "801843k",
            "theme_name": "商业航天",
            "rank": 1,
            "tier_tag": "持续主线",
            "trend_pos": "上升趋势",
            "pct_chg": 4.2,
            "main_net_yi": 28.5,
            "zt_count": 6,
            "trend_evidence": {"cum_5d_pct": 11.4, "cum_10d_pct": 18.2, "net_5d_yi": 65.0},
            "catalyst_reason": "商业火箭密集发射催化",
            "roles": [],
        }
    ]
    all_themes = [
        {"theme_symbol": "801843k", "theme_name": "商业航天", "pct_chg": 4.2, "main_net_amount": 28.5e8},
        {"theme_symbol": "NOISE1", "theme_name": "国有企业", "pct_chg": 1.1, "main_net_amount": 5e8},
        {"theme_symbol": "NOISE2", "theme_name": "广东省", "pct_chg": 0.9, "main_net_amount": 3e8},
        {"theme_symbol": "NOISE3", "theme_name": "中字头", "pct_chg": 1.5, "main_net_amount": 8e8},
        {"theme_symbol": "NOISE4", "theme_name": "生物质能", "pct_chg": 1.2, "main_net_amount": 4e8},
        {"theme_symbol": "NOISE5", "theme_name": "乡村振兴", "pct_chg": 1.4, "main_net_amount": 6e8},
        {"theme_symbol": "NOISE6", "theme_name": "武汉", "pct_chg": 1.3, "main_net_amount": 4e8},
        {"theme_symbol": "SUB_SAT", "theme_name": "卫星导航", "pct_chg": 2.4, "main_net_amount": 6.2e8},
        {"theme_symbol": "SUB_LASER", "theme_name": "激光", "pct_chg": 0.6, "main_net_amount": 1.1e8},
    ]
    shared = ["600118.SH", "002465.SZ", "300045.SZ", "300101.SZ", "600879.SH"]
    mem_map = {
        "801843k": shared,
        "NOISE1": shared,
        "NOISE2": shared,
        "NOISE3": shared,
        "NOISE4": shared,
        "NOISE5": shared,
        "NOISE6": shared,
        "SUB_SAT": shared[:4] + ["002151.SZ"],
        "SUB_LASER": shared[:3] + ["300747.SZ", "688550.SH"],
    }
    snap_by_sym = {
        "600118.SH": {"symbol": "600118.SH", "name": "中国卫星", "close": 31.2, "pct_chg": 10.0, "amount_yi": 24.5},
        "002465.SZ": {"symbol": "002465.SZ", "name": "海格通信", "close": 12.8, "pct_chg": 3.4, "amount_yi": 11.2},
        "300045.SZ": {"symbol": "300045.SZ", "name": "华力创通", "close": 21.5, "pct_chg": 2.1, "amount_yi": 8.4},
        "300101.SZ": {"symbol": "300101.SZ", "name": "振芯科技", "close": 19.6, "pct_chg": 1.2, "amount_yi": 4.8},
        "600879.SH": {"symbol": "600879.SH", "name": "航天电子", "close": 9.8, "pct_chg": 0.8, "amount_yi": 9.1},
        "002151.SZ": {"symbol": "002151.SZ", "name": "北斗星通", "close": 28.4, "pct_chg": 1.6, "amount_yi": 5.2},
        "300747.SZ": {"symbol": "300747.SZ", "name": "锐科激光", "close": 22.1, "pct_chg": 0.9, "amount_yi": 3.6},
        "688550.SH": {"symbol": "688550.SH", "name": "瑞联新材", "close": 35.0, "pct_chg": 0.4, "amount_yi": 2.2},
    }
    zt_by_sym = {"600118.SH": {"symbol": "600118.SH", "limit_times": 2}}
    # 002465.SZ already surged +28.5% in 5 days -> MUST be rejected from low-position picks!
    stock_5d_map = {
        "600118.SH": {"cum_5d_pct": 21.5, "vol_mult_5d": 2.1, "ma5_dev_pct": 9.2},
        "002465.SZ": {"cum_5d_pct": 28.5, "vol_mult_5d": 2.4, "ma5_dev_pct": 14.0},
        "300045.SZ": {"cum_5d_pct": 3.2, "vol_mult_5d": 1.6, "ma5_dev_pct": 1.2},
        "300101.SZ": {"cum_5d_pct": 1.4, "vol_mult_5d": 1.2, "ma5_dev_pct": 0.5},
        "002151.SZ": {"cum_5d_pct": 2.5, "vol_mult_5d": 1.4, "ma5_dev_pct": 0.9},
        "300747.SZ": {"cum_5d_pct": 0.8, "vol_mult_5d": 1.1, "ma5_dev_pct": 0.2},
        "688550.SH": {"cum_5d_pct": -0.5, "vol_mult_5d": 1.0, "ma5_dev_pct": -0.6},
    }

    diff = build_diffusion_map(
        target_td="2026-11-25",
        mainlines=mainlines,
        all_themes_today=all_themes,
        theme_10d_stats={"SUB_SAT": {"cum_5d_pct": 3.2}, "SUB_LASER": {"cum_5d_pct": 0.5}},
        mem_map=mem_map,
        snap_by_sym=snap_by_sym,
        zt_by_sym=zt_by_sym,
        stock_5d_map=stock_5d_map,
    )
    assert diff["default_lens"] == "relative_lag"
    assert set(diff["lenses"].keys()) == {"relative_lag", "leader_spillover", "industry_chain"}

    # Strict noise elimination across ALL 3 lenses
    for lens_key, lens_payload in diff["lenses"].items():
        labels = [b["label"] for b in lens_payload["branch_nodes"]]
        for banned in ("国有企业", "广东省", "中字头", "生物质能", "乡村振兴", "武汉"):
            assert banned not in labels, f"{banned} leaked into {lens_key}"

    branch_labels = [b["label"] for b in diff["branch_nodes"]]
    assert "卫星导航" in branch_labels
    assert "激光" in branch_labels
    stages = {b["label"]: b["stage_key"] for b in diff["branch_nodes"]}
    assert stages["卫星导航"] == "IGNITING"
    assert stages["激光"] == "LURKING"

    # Real 5-day high-chasing guard: 002465.SZ (+28.5% in 5D) must NOT appear as low-position pick
    low_pos_syms = {s["symbol"] for s in diff["stock_nodes"] if s["role_type"] in ("LURK", "CATCHUP")}
    assert "002465.SZ" not in low_pos_syms
    assert "300045.SZ" in low_pos_syms
    # Click-to-expand stock_pool populated on every branch with real 5D gain
    assert all(len(b.get("stock_pool") or []) >= 2 for b in diff["branch_nodes"])
    assert any(s["role_type"] == "ANCHOR" for s in diff["stock_nodes"])
    assert any(s["role_type"] in ("LURK", "CATCHUP") for s in diff["stock_nodes"])
    # Industry chain lens maps structured tiers (核心部件 + 下游应用)
    chain_tiers = {b["chain_tier_label"] for b in diff["lenses"]["industry_chain"]["branch_nodes"]}
    assert "下游应用" in chain_tiers and "核心部件" in chain_tiers


def test_broken_board_auction_live_factors_and_ai_deepdive_endpoints(offline_review_client, monkeypatch) -> None:
    client, db = offline_review_client
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _self: False)

    # 1. Broken-board next-day red-open scanner (selected vs all)
    r_sel = client.get("/api/v1/market/broken-board-auction", params={"mode": "selected"})
    assert r_sel.status_code == 200
    assert r_sel.json()["mode"] == "selected"
    r_all = client.get("/api/v1/market/broken-board-auction", params={"mode": "all"})
    assert r_all.status_code == 200
    assert r_all.json()["mode"] == "all"

    # 2. No auction evidence must not produce a scenario.
    db.execute("DELETE FROM daily_auction")
    lf = client.get(
        "/api/v1/deduction/auction-live-factors",
        params={"dragon_symbol": "600410.SH", "core_symbol": "300502.SZ"},
    )
    assert lf.status_code == 200
    lf_body = lf.json()
    assert not lf_body["auto_detected"]
    assert lf_body["high_leader_open"] is lf_body["core_undertake"] is None
    assert lf_body["est_turnover"] is lf_body["est_turnover_wan_yi"] is None
    assert lf_body["scenario"] is None

    # 3. Authenticated AI diffusion deep-dive endpoint (quant fallback when LLM key unset)
    reg = client.post("/api/v1/auth/register", json={"username": "diff_tester", "password": "password123"})
    assert reg.status_code == 200
    tok = reg.json()["access_token"]
    dd = client.post(
        "/api/v1/review/diffusion-ai-deepdive",
        headers={"Authorization": f"Bearer {tok}"},
        json={"theme_name": "华为智算", "trade_date": "2026-11-25", "lens": "industry_chain"},
    )
    assert dd.status_code == 200
    assert dd.json()["content"]
    assert "DuckDB" not in dd.json()["content"]


def test_review_dated_observations_and_missing_history(offline_review_client) -> None:
    from app.domains.review.panoramic.evidence import classify_days, connected_day
    from app.domains.review.panoramic.offline_fallback import _build_offline_panoramic

    _, db = offline_review_client
    early = _build_offline_panoramic(db, "2000-01-01")
    em = early["emotion_header"]
    assert not em["cycle_15d"] and em["temperature"] is None and em["position_cap_pct"] is None
    assert em["pulse_metrics"]["up_count"] is None and em["pulse_metrics"]["break_rate_pct"] is None
    assert not early["play_script"]["anchors"] and not early["mainline_and_height"]["mainlines"]
    assert "None" not in early["play_script"]["full_review_text"]
    same = _build_offline_panoramic(db, "2026-11-25")["emotion_header"]
    pm = same["pulse_metrics"]
    assert (pm["up_count"], pm["down_count"], pm["flat_count"]) == (2, 0, 1)
    assert pm["big_noodle_count"] == 1 and pm["break_count"] == 1
    assert pm["main_net_yi"] is None and pm["yes_zt_avg_pct"] is None and pm["one_word_count"] is None
    days = [connected_day("2026-11-24", {"s2": 5000, "s6": 200, "u5": 300, "d3": 1}),
            connected_day("2026-11-25", {"s2": 1800, "s6": 3800, "u5": 40, "d3": 5, "u12": 0}),
            connected_day("2026-11-26", {"s2": 5})]
    header = classify_days(days, "2026-11-25", [], local=False)
    assert header["pulse_metrics"]["break_rate_pct"] == 0
    assert "涨停由 300 家变为 40 家" == header["inflection_tag"]
    assert len(header["cycle_15d"]) == 2 and header["cycle_15d"][0]["break_rate"] is None
