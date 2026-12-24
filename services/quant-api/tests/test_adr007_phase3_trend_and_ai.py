"""ADR-007 Phase 3 Regression, Dual-Track Gate, Trend Strategies, T+10/T+20 Evolution & AI Eval Tests."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.sector.radar_service import refresh_sector_universe
from app.domains.trading_agent.copilot_bridge import (
    build_unified_daily_review_prompt,
    build_unified_stock_diagnosis,
)
from app.domains.trading_agent.daily_orchestrator import _build_dual_engine_sector_spotlight
from app.domains.trading_agent.tool_registry import execute_tool_call
from app.domains.trading_agent.tool_schemas import TOOL_DISPLAY_LABELS
from app.engines.strategy_arena import (
    DEFENSIVE_ROTATION_PROFILE,
    STRATEGY_CATALOG,
    TREND_CORE_PROFILE,
    TREND_ROTATION_PROFILE,
    MarketHistoryBundle,
    compute_pick_outcome,
    evaluate_strategy_on_date,
    generate_bounded_mutations,
    get_exit_profile,
    get_strategy_track,
    simulate_dual_track_metrics,
)
from app.engines.strategy_arena.evolution import _objective_score
from app.engines.strategy_arena.guides import STRATEGY_GUIDES
from app.engines.unified_selection import evaluate_unified_stock
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton


def _seed_phase3_db(db: DuckDBClient) -> list[str]:
    """Seed 28 trading days with consumer rotation, VCP tightening, large-cap trend dip & fundamental mines."""
    base = date(2026, 11, 2)
    dates = [(base + timedelta(days=i)).isoformat() for i in range(28)]

    stocks = [
        # Consumer rotation & dividend
        ("600814.SH", "杭州解百", "百货", "CON"),
        ("600280.SH", "中央商场", "百货", "CON"),
        ("601086.SH", "国芳集团", "百货", "CON"),
        ("000564.SZ", "供销大集", "百货", "CON"),
        ("600729.SH", "重庆百货", "百货", "CON"),
        ("600697.SH", "欧亚集团", "百货", "CON"),
        ("600467.SH", "好当家", "渔业", "CON"),
        ("000721.SZ", "西安饮食", "酒店餐饮", "CON"),
        ("603708.SH", "家家悦", "超市连锁", "CON"),
        # Fundamental mine inside consumer (must be hard-vetoed in TREND_ROTATION!)
        ("000716.SZ", "黑芝麻", "食品", "MINE"),
        # Dividend & large-cap trend core
        ("601088.SH", "中国神华", "煤炭开采", "DIV_CORE"),
        ("600900.SH", "长江电力", "水力发电", "DIV_CORE"),
        ("601398.SH", "工商银行", "银行", "DIV_CORE"),
        # VCP breakout candidate
        ("000333.SZ", "美的集团", "家用电器", "VCP"),
        # Keep the benchmark cross-section in a weak session despite the consumer rally.
        *[(f"6009{i:02}.SH", f"弱势样本{i}", "通信设备", "TECH") for i in range(5)],
        # Tech weak/lagging
        ("300308.SZ", "中际旭创", "通信设备", "TECH"),
        ("300502.SZ", "新易盛", "通信设备", "TECH"),
        ("002371.SZ", "北方华创", "半导体", "TECH"),
        ("688981.SH", "中芯国际", "半导体", "TECH"),
        ("002230.SZ", "科大讯飞", "软件服务", "TECH"),
        ("601138.SH", "工业富联", "IT设备", "TECH"),
    ]
    db.executemany(
        # The classifications were known before the first simulated session.
        "INSERT OR REPLACE INTO stock_directory (symbol, code, name, industry, market, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [(s, s.split(".")[0], n, ind, "SH" if s.endswith(".SH") else "SZ", base) for s, n, ind, _ in stocks],
    )

    prices = {s: 12.0 for s, _, _, _ in stocks}
    snap_rows: list[tuple[Any, ...]] = []
    val_rows: list[tuple[Any, ...]] = []
    cf_rows: list[tuple[Any, ...]] = []
    bm_rows: list[tuple[Any, ...]] = []
    emo_rows: list[tuple[Any, ...]] = []

    hs300_px = 3900.0
    csi500_px = 5800.0
    for idx, td in enumerate(dates):
        # Day 15 = short-term `ebb` market sell-off where consumer rotates counter-trend!
        # Day 17 = consumer crowded climax reversal
        hs_chg = -1.6 if idx == 15 else 0.15
        hs300_px = round(hs300_px * (1.0 + hs_chg / 100.0), 2)
        csi500_px = round(csi500_px * (1.0 + hs_chg / 100.0), 2)
        bm_rows.append((td, "000300.SH", "沪深300", hs300_px, hs_chg, 3200.0, hs300_px * 0.99, hs300_px * 0.98, hs300_px * 0.96))
        bm_rows.append((td, "000905.SH", "中证500", csi500_px, hs_chg, 2400.0, csi500_px * 0.99, csi500_px * 0.98, csi500_px * 0.96))
        emo_stage = "ebb" if idx == 15 else "ferment"
        emo_rows.append((td, 32 if idx == 15 else 66, emo_stage, "NEUTRAL", 58.0 if idx == 15 else 82.0, 42.0 if idx == 15 else 18.0, 20.0, 3, 28, 18 if idx == 15 else 3, 12000.0))

        for sym, name, _ind, grp in stocks:
            prev_c = prices[sym]
            if grp in ("CON", "MINE"):
                if idx < 12:
                    pct, amt, rng = 0.25, 2.2, 0.025
                elif idx in (12, 13, 14):
                    pct, amt, rng = 1.4, 3.0, 0.025
                elif idx == 15:
                    pct, amt, rng = 4.2, 4.1, 0.045
                elif idx == 16:
                    pct, amt, rng = 5.5, 6.8, 0.055
                elif idx == 17:
                    pct, amt, rng = -4.8, 9.5, 0.075
                else:
                    pct, amt, rng = 1.2, 3.8, 0.025
                mf_net = 0.7 if idx in (14, 15, 16) else 0.1
                mv, pe, dv = 195.0, 18.0, 3.2
            elif grp == "DIV_CORE":
                # Smooth bull trend days 0..11, then shrinking pullback onto MA10/MA20 days 12..15
                if idx < 12:
                    pct, amt, rng = 0.9, 9.5, 0.02
                elif idx <= 15:
                    pct, amt, rng = -0.75, 6.2, 0.015
                else:
                    pct, amt, rng = 0.85, 8.8, 0.02
                mf_net = 0.6
                mv, pe, dv = 240.0, 11.5, 4.8
            elif grp == "VCP":
                # Wide bars idx 0..9, tight range idx 10..14 near high, breakout on idx 15!
                if idx < 10:
                    pct, amt, rng = 0.8, 4.5, 0.055
                elif idx < 15:
                    pct, amt, rng = 0.1, 3.2, 0.014
                elif idx == 15:
                    pct, amt, rng = 4.6, 7.8, 0.048
                else:
                    pct, amt, rng = 1.0, 5.0, 0.02
                mf_net = 0.9 if idx == 15 else 0.2
                mv, pe, dv = 310.0, 14.0, 4.1
            else:
                pct, amt, rng = (-3.2 if idx == 15 else 0.1), 4.0, 0.035
                mf_net = -0.5 if idx == 15 else 0.0
                mv, pe, dv = 150.0, 48.0, 0.4

            close = round(prev_c * (1.0 + pct / 100.0), 3)
            open_px = round(prev_c * (1.0 + (pct * 0.2) / 100.0), 3)
            high_px = round(max(open_px, close) * (1.0 + (0.004 if grp == "VCP" and idx == 15 else rng * 0.45)), 3)
            low_px = round(min(open_px, close) * (1.0 - rng * 0.55), 3)
            if idx == 15 and grp in {"CON", "MINE", "DIV_CORE"}:
                high_px = round(max(open_px, close) * 1.002, 3)
                low_px = round(min(open_px, close) * 0.98, 3)
            prices[sym] = close
            vol = round(amt * 1e6 / max(close, 1.0), 1)
            snap_rows.append((td, sym, name, open_px, high_px, low_px, close, prev_c, pct, vol, amt, 1.0))
            val_rows.append((td, sym, mv, mv * 1.05, pe, 2.0, 1.5, dv, 3.5))
            cf_rows.append((td, sym, mf_net, mf_net * 0.6, mf_net * 0.4, 3.2, 5.0, 0.35 if mf_net > 0 else -0.2, 2.0, 0.2, "test"))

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
        INSERT OR REPLACE INTO index_benchmark_daily
        (trade_date, symbol, name, close, pct_chg, amount_yi, ma10, ma20, ma60)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        bm_rows,
    )
    db.executemany(
        """
        INSERT OR REPLACE INTO market_emotion_daily
        (trade_date, emotion_score, emotion_stage, index_regime, seal_rate, break_rate,
         promotion_rate, max_board, zt_cnt, dt_cnt, market_amount_yi)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        emo_rows,
    )
    # Fundamental risk: 000716.SZ is a 首亏 + 减持 mine; 600814.SH / 000333.SZ / 601088.SH are clean
    db.executemany(
        """
        INSERT OR REPLACE INTO stock_fundamental_risk
        (as_of_date, symbol, report_period, roe_pct, rev_yoy_pct, net_profit_yoy_pct,
         forecast_type, forecast_profit_min_pct, forecast_profit_max_pct, next_disclosure_date,
         holder_num, holder_num_chg_pct, is_st_official, is_suspended, major_risk_flag, risk_tags_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (dates[15], "000716.SZ", "2026Q3", -4.2, -18.0, -120.0, "首亏", -140.0, -90.0, None, 65000, 8.0, False, False, True, json.dumps(["控股股东大额减持"])),
            (dates[15], "600814.SH", "2026Q3", 11.4, 8.5, 16.2, "预增", 15.0, 28.0, None, 32000, -4.5, False, False, False, "[]"),
            (dates[15], "000333.SZ", "2026Q3", 21.5, 10.2, 14.5, "预增", 12.0, 18.0, None, 120000, -5.2, False, False, False, "[]"),
            (dates[15], "601088.SH", "2026Q3", 15.2, 4.1, 6.0, "续盈", 3.0, 8.0, None, 140000, -2.5, False, False, False, "[]"),
        ],
    )
    # LHB seats: Institution (2) + Northbound (1) on 600814.SH
    db.executemany(
        """
        INSERT OR REPLACE INTO intel_lhb_seats
        (trade_date, symbol, side, seat_idx, seat_name, buy_yi, sell_yi, net_yi, seat_category, hot_money_tag)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (dates[15], "600814.SH", "BUY", 1, "机构专用", 0.85, 0.0, 0.85, "INSTITUTION", ""),
            (dates[15], "600814.SH", "BUY", 2, "机构专用", 0.62, 0.0, 0.62, "INSTITUTION", ""),
            (dates[15], "600814.SH", "BUY", 3, "沪股通专用", 0.45, 0.0, 0.45, "NORTHBOUND", ""),
        ],
    )
    refresh_sector_universe(db, days=30)
    return dates


def test_dual_track_risk_gate_ebb_exemption_and_fundamental_mine_hard_veto(tmp_path) -> None:
    """Verify TREND_ROTATION exempts ebb counter-trend consumer rotation, hard-vetoes mines & dual-index breakdown."""
    db = DuckDBClient(tmp_path / "phase3_gate.duckdb", DEFAULT_SCHEMA_PATH)
    dates = _seed_phase3_db(db)
    td_ebb = dates[15]

    consumer_sec = {"sector_code": "SUPER_CONSUMER", "sector_name": "大消费", "lifecycle_stage": "EMERGING", "rs_1d_pct": 2.4, "rs_5d_pct": 3.5, "etf_net_5d_yi": 1.8, "resonance_score": 82.0}
    ebb_emo = {"trade_date": td_ebb, "emotion_stage": "ebb", "emotion_score": 30, "index_regime": "NEUTRAL"}

    # 1. Counter-trend consumer stock on ebb day: SHORT_TERM blocks, TREND_ROTATION exempts!
    v_short = evaluate_unified_stock(db, "600814.SH", base_score=70.0, trade_date=td_ebb, strategy_track="SHORT_TERM", preloaded_ctx={"emotion": ebb_emo, "sector_ctx": consumer_sec})
    v_trend = evaluate_unified_stock(db, "600814.SH", base_score=70.0, trade_date=td_ebb, strategy_track="TREND_ROTATION", preloaded_ctx={"emotion": ebb_emo, "sector_ctx": consumer_sec})
    assert v_short.gate_passed is False
    assert v_trend.gate_passed is True
    assert v_trend.allow_new_buy is True
    assert v_trend.layer1 is not None and v_trend.layer1.sector_countertrend_exempt is True
    assert v_trend.position_cap_pct >= 45

    # 2. Layer-2 Institutional + Northbound + Capital + Sector Resonance bonuses
    assert v_trend.layer2.inst_northbound_bonus >= 6.0
    assert v_trend.layer2.capital_etf_bonus > 0.0
    assert v_trend.layer2.sector_resonance_bonus == 6.0
    assert v_trend.objective_score > v_trend.base_score

    # 3. Fundamental mine (首亏 + 减持): 100% hard veto on TREND_ROTATION, warning-only on SHORT_TERM
    ferment_emo = {"trade_date": td_ebb, "emotion_stage": "ferment", "emotion_score": 68, "index_regime": "BULL"}
    v_mine_trend = evaluate_unified_stock(db, "000716.SZ", base_score=80.0, trade_date=td_ebb, strategy_track="TREND_ROTATION", preloaded_ctx={"emotion": ferment_emo, "sector_ctx": consumer_sec})
    v_mine_short = evaluate_unified_stock(db, "000716.SZ", base_score=80.0, trade_date=td_ebb, strategy_track="SHORT_TERM", preloaded_ctx={"emotion": ferment_emo, "sector_ctx": consumer_sec})
    assert v_mine_trend.gate_passed is False
    assert v_mine_trend.final_grade == "AVOID"
    assert any("趋势轨排雷拦截" in r for r in v_mine_trend.veto_reasons)
    assert v_mine_short.gate_passed is True
    assert len(v_mine_short.fundamental_warnings) >= 1

    # 4. Dual-index below MA20 + weak sector triggers TREND_ROTATION defensive veto
    weak_bench = {
        "000300.SH": {"close": 3600.0, "ma20": 3900.0},
        "000905.SH": {"close": 5200.0, "ma20": 5800.0},
    }
    weak_sec = {"sector_code": "SUPER_TECH_AI", "sector_name": "人工智能", "lifecycle_stage": "NEUTRAL", "rs_1d_pct": -1.5, "rs_5d_pct": -3.0, "resonance_score": 32.0}
    v_dual_bear = evaluate_unified_stock(
        db,
        "300308.SZ",
        base_score=75.0,
        trade_date=td_ebb,
        strategy_track="TREND_ROTATION",
        preloaded_ctx={"emotion": ebb_emo, "benchmark_ctx": weak_bench, "sector_ctx": weak_sec},
    )
    assert v_dual_bear.gate_passed is False
    assert any("宽基双破20日线" in r for r in v_dual_bear.veto_reasons)
    db.close()


def test_four_trend_strategies_t10_t20_evolution_and_arena_api(public_workspace, tmp_path) -> None:
    """Verify 4 TREND_ROTATION strategies, T+10/T+20 outcomes, track-aware evolution & 15-strategy API."""
    db = DuckDBClient(tmp_path / "phase3_arena.duckdb", DEFAULT_SCHEMA_PATH)
    dates = _seed_phase3_db(db)
    td_focus = dates[15]

    from app.domains.strategy.repository import clear_bundle_cache, load_market_history_bundle

    clear_bundle_cache()
    bundle: MarketHistoryBundle = load_market_history_bundle(db, max_days=60, use_cache=False)

    trend_ids = ("sector_resonance_trend", "inst_vcp_breakout", "trend_core_dip_v2", "consumer_dividend_rotation")
    assert len(STRATEGY_CATALOG) == 17
    for sid in (*trend_ids, "chan_structure_buy", "breakout_pullback_vcp"):
        assert get_strategy_track(sid) == "TREND_ROTATION"
        expected = {
            "trend_core_dip_v2": TREND_CORE_PROFILE,
            "chan_structure_buy": replace(TREND_CORE_PROFILE, use_close_struct_stop=True),
            "consumer_dividend_rotation": DEFENSIVE_ROTATION_PROFILE,
        }.get(sid, TREND_ROTATION_PROFILE)
        assert get_exit_profile(sid) == expected

    # Evaluate all 4 trend strategies on ebb day (dates[15]) — must NOT return empty due to ebb & must NEVER emit fundamental mine 000716.SZ!
    p_sec = evaluate_strategy_on_date(bundle, "sector_resonance_trend", {"min_rs_20d": 1.0, "min_vol_mult": 1.1}, td_focus)
    p_vcp = evaluate_strategy_on_date(bundle, "inst_vcp_breakout", {"min_vol_mult": 1.2}, td_focus)
    p_dip = evaluate_strategy_on_date(bundle, "trend_core_dip_v2", {"min_circ_mv_yi": 80.0, "max_vol_mult": 1.4}, td_focus)
    p_con = evaluate_strategy_on_date(bundle, "consumer_dividend_rotation", {"min_rs_1d": 0.5}, td_focus)

    assert len(p_sec) > 0, "sector_resonance_trend should detect consumer resonance leaders on ebb day"
    assert any(p["symbol"] == "000333.SZ" for p in p_vcp), "inst_vcp_breakout should detect VCP tightening breakout"
    assert any(p["symbol"] == "601088.SH" for p in p_dip), "trend_core_dip_v2 should detect large-cap MA20 pullback"
    assert any(p["symbol"] == "600814.SH" for p in p_con), "consumer_dividend_rotation should detect counter-trend consumer"

    for group in (p_sec, p_vcp, p_dip, p_con):
        assert all(p["symbol"] != "000716.SZ" for p in group), "Fundamental mine 000716.SZ leaked into trend strategy!"

    # Verify T+10 / T+20 outcome & max_dd_20d_pct computation on an early date (dates[4] has 23 forward bars)
    ep = float(bundle.bars_by_sym["601088.SH"][dates[4]]["close"])
    out = compute_pick_outcome(bundle, "601088.SH", dates[4], ep)
    assert out["t10_close_pct"] is not None
    assert out["t20_close_pct"] is not None
    assert out["max_dd_20d_pct"] is not None

    # Track-aware evolution objective: TREND_ROTATION prioritizes T+10/T+20 & Sharpe over T+1
    flat_t1_strong_swing = {"avg_close_pct": 4.2, "avg_t10_pct": 8.5, "avg_t20_pct": 14.0, "sharpe_proxy": 1.8, "portfolio_return_pct": 18.0, "win_rate": 62.0, "big_noodle_rate": 8.0, "portfolio_max_dd_pct": 4.0, "avg_max_dd_20d_pct": 5.0}
    weak_swing = {"avg_close_pct": 0.5, "avg_t10_pct": -1.0, "avg_t20_pct": -2.5, "sharpe_proxy": 0.1, "portfolio_return_pct": 1.0, "win_rate": 45.0, "big_noodle_rate": 10.0, "portfolio_max_dd_pct": 14.0, "avg_max_dd_20d_pct": 15.0}
    assert _objective_score(flat_t1_strong_swing, "TREND_ROTATION") > _objective_score(weak_swing, "TREND_ROTATION")

    # Trend mutation space MUST NOT inject short-term `blocked_stages = ["ebb"]`
    m_base = simulate_dual_track_metrics(bundle, [], strategy_id="sector_resonance_trend")
    muts = generate_bounded_mutations("sector_resonance_trend", {"min_rs_20d": 2.0, "min_vol_mult": 1.2, "min_amount_yi": 2.0, "blocked_stages": []}, m_base)
    assert len(muts) >= 4
    assert all("ebb" not in (params.get("blocked_stages") or []) for _, params, _ in muts)

    # End-to-end FastAPI arena check
    reset_db_singleton(db)
    try:
        app = create_app()
        with TestClient(app) as client:
            resp = client.get(f"/api/v1/strategy/arena?strategy_id=sector_resonance_trend&trade_date={td_focus}")
            assert resp.status_code == 200
            body = resp.json()
            assert len(body["strategies"]) == 17
            assert any(c["key"] == "trend_rotation" for c in body["categories"])
            assert body["selected_strategy"]["strategy_track"] == "TREND_ROTATION"
            assert body["selected_strategy"]["eval_horizon"] == "T10_T20"
            assert body["emotion"]["stage_blocked"] is False
    finally:
        reset_db_singleton(None)
        db.close()


def test_ai_copilot_and_agent_dual_engine_eval_suite(tmp_path) -> None:
    """Deterministic >=5 positive/negative Before/After AI Eval Gate for ADR-007 Phase 3."""
    db = DuckDBClient(tmp_path / "phase3_ai_eval.duckdb", DEFAULT_SCHEMA_PATH)
    dates = _seed_phase3_db(db)

    # Case 1 (Positive): Stock diagnosis for counter-trend consumer stock on ebb day surfaces SUPER_CONSUMER + exemption
    sys_p, usr_p = build_unified_stock_diagnosis(
        db,
        user_id="",
        ctx={"symbol": "600814.SH", "name": "杭州解百", "industry": "百货", "price": 13.5, "pctChg": 4.2, "volMult": 1.9, "ma5": 12.8, "ma10": 12.5, "ma20": 12.1, "ma60": 11.8, "ma_trend": "多头", "macd_state": "金叉", "peak_chip_price": 12.6, "strike_low": 12.7, "strike_high": 13.2, "stop_price": 11.9, "intel": {}},
        question="今天适合介入吗？",
        base_system_prompt="你是专业A股交易副驾驶。",
    )
    assert "大消费" in usr_p
    assert "当日共振主线Top5" in usr_p
    assert "趋势轮动轨核验" in usr_p

    # Case 2 (Negative): Stock diagnosis for fundamental-mine stock surfaces 排雷预警 + 趋势轨拦截原因
    _, usr_mine = build_unified_stock_diagnosis(
        db,
        user_id="",
        ctx={"symbol": "000716.SZ", "name": "黑芝麻", "industry": "食品", "price": 13.0, "pctChg": 4.0, "volMult": 1.8, "ma5": 12.5, "ma10": 12.2, "ma20": 12.0, "ma60": 11.7, "ma_trend": "多头", "macd_state": "金叉", "peak_chip_price": 12.2, "strike_low": 12.3, "strike_high": 12.8, "stop_price": 11.6, "intel": {}},
        question="能做趋势持有吗？",
        base_system_prompt="你是专业A股交易副驾驶。",
    )
    assert "趋势轨排雷拦截" in usr_mine
    assert "首亏" in usr_mine

    # Case 3 (Positive): Daily review prompt spotlights Top 5 emerging/fermenting sectors
    _, rev_prompt = build_unified_daily_review_prompt(db, user_id="", trade_date=dates[15], base_system_prompt="你是盘后复盘顾问。")
    assert "dual_engine_sector_focus" in rev_prompt
    assert "大消费" in rev_prompt

    # Case 4 (Negative): Crowded climax washout day (dates[17]) triggers crowded_warnings in spotlight
    spot_crowded = _build_dual_engine_sector_spotlight(db, dates[17])
    assert "大消费" in spot_crowded["crowded"]

    # Case 5 (Positive): ReAct agent tool `get_sector_resonance_radar` returns structured focus_top5 & leaders
    tool_res, prop = execute_tool_call(
        db,
        user_id="",
        tool_name="get_sector_resonance_radar",
        arguments={"level": "SUPER", "limit": 8},
        run_id="eval_run_1",
        market_gate={"emotion_stage": "退潮", "position_cap_pct": 15},
    )
    assert prop is None
    assert len(tool_res.get("focus_top5") or []) >= 1
    assert "sectors" in tool_res

    # Case 6 (Positive): Morning/evening brief spotlight captures active sectors & sub-industry branches
    spot_active = _build_dual_engine_sector_spotlight(db, dates[15])
    assert any(s["sector_code"] == "SUPER_CONSUMER" for s in spot_active["focus_top5"])

    # Case 7 (Negative): Zero forbidden dev jargon in all 4 new strategy guides & tool display labels
    forbidden = ("DuckDB", "Redis", "MeoZ", "Polygon", "Massive", "OPRA", "VWAP", "VCP", "QFQ", "JSON", "API")
    for sid in ("sector_resonance_trend", "inst_vcp_breakout", "trend_core_dip_v2", "consumer_dividend_rotation"):
        blob = json.dumps(STRATEGY_GUIDES[sid], ensure_ascii=False)
        for bad in forbidden:
            assert bad not in blob, f"Forbidden jargon {bad!r} leaked in guide {sid}"
    labels_blob = json.dumps(TOOL_DISPLAY_LABELS, ensure_ascii=False)
    for bad in forbidden:
        assert bad not in labels_blob
    db.close()
