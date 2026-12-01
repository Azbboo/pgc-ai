"""Unit tests for all 4 Quant Engines, zero-division guards, and AGENTS.md Redline #4."""

from __future__ import annotations

import pandas as pd

from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.funnel_screener import run_daily_selection_funnel
from app.engines.pullback_validator import compute_odds_and_position, evaluate_pullback_4d
from app.engines.sector_anomaly_engine import classify_sector_anomaly
from app.utils.math_safe import safe_div, safe_float, safe_mean, safe_pct_change


def test_math_safe_zero_div_and_nan_guards() -> None:
    assert safe_div(10.0, 0.0, -1.0) == -1.0
    assert safe_div(float("nan"), 5.0, 0.0) == 0.0
    assert safe_float(float("inf"), 99.0) == 99.0
    assert safe_pct_change(12.0, 0.0, 0.0) == 0.0
    assert safe_mean([], 0.0) == 0.0


def test_funnel_screener_4_stage_pipeline() -> None:
    quotes = pd.DataFrame(
        [
            {"symbol": "600001.SH", "name": "*ST退市", "open": 2.0, "close": 2.1, "vol_mult_5d": 2.0, "consec_boards": 1, "turnover_rate": 5.0, "theme_id": "CHIP", "tier_bucket": "CORE", "first_mover_rank": 1, "seal_timestamp_asc": 93500, "net_buy_yi": 2.0},
            {"symbol": "688256.SH", "name": "寒武纪", "open": 400.0, "close": 440.0, "vol_mult_5d": 2.2, "consec_boards": 0, "turnover_rate": 5.0, "theme_id": "CHIP", "tier_bucket": "CORE", "first_mover_rank": 1, "seal_timestamp_asc": 94800, "net_buy_yi": 5.4},
            {"symbol": "002156.SZ", "name": "通富微电", "open": 25.0, "close": 26.0, "vol_mult_5d": 1.8, "consec_boards": 0, "turnover_rate": 6.0, "theme_id": "CHIP", "tier_bucket": "CORE", "first_mover_rank": 4, "seal_timestamp_asc": 142500, "net_buy_yi": 0.4},
            {"symbol": "300528.SZ", "name": "幸福蓝海", "open": 10.0, "close": 11.0, "vol_mult_5d": 2.1, "consec_boards": 1, "turnover_rate": 12.0, "theme_id": "META_EBB", "tier_bucket": "CORE", "first_mover_rank": 1, "seal_timestamp_asc": 100000, "net_buy_yi": -1.0},
        ]
    )
    sectors = pd.DataFrame(
        [
            {"theme_id": "CHIP", "sector_zt_count": 12, "sector_net_inflow_yi": 150.0},
            {"theme_id": "META_EBB", "sector_zt_count": 0, "sector_net_inflow_yi": -80.0},
        ]
    )
    res = run_daily_selection_funnel(quotes, sectors)
    assert res.total_ashare == 3  # *ST filtered
    assert res.mild_vol_recall == 3
    assert res.mainline_protected == 2  # META_EBB dropped due to zt < 3
    assert res.curated_cores == 1
    assert res.picks[0]["symbol"] == "688256.SH"
    assert len(res.rejected) == 1
    assert res.rejected[0]["symbol"] == "002156.SZ"


def test_pullback_validator_4d_and_odds_zero_safety() -> None:
    good = evaluate_pullback_4d(
        close=11.6,
        ma5=11.4,
        ma10=10.8,
        vol_ratio_vs_peak=0.60,
        vol_mult_5d=1.4,
        turnover_rate=14.0,
        pct_chg=-1.2,
        sector_zt_count=10,
        sector_dt_count=0,
        dev_10d_pct=35.0,
    )
    assert good.passed_count == 4
    assert good.is_actionable_pullback is True

    bad = evaluate_pullback_4d(
        close=10.2,
        ma5=12.0,
        ma10=11.5,
        vol_ratio_vs_peak=1.25,
        vol_mult_5d=3.9,
        turnover_rate=40.0,
        pct_chg=-8.5,
        sector_zt_count=0,
        sector_dt_count=5,
        high_leader_nuked=True,
        dev_10d_pct=88.0,
        under_monitor_warning=True,
    )
    assert bad.passed_count == 0
    assert bad.is_actionable_pullback is False

    # Zero-denominator protection when trig == stop
    odds_zero = compute_odds_and_position(
        current_price=10.0, trig_price=10.0, stop_price=10.0, target_price=12.0, risk_budget_pct=1.5
    )
    assert odds_zero["low_buy"]["rr_ratio"] == 0.0
    assert odds_zero["low_buy"]["suggested_pos_pct"] == 0.0

    # Normal favorable low-buy vs chase comparison
    odds_ok = compute_odds_and_position(
        current_price=11.8, trig_price=11.45, stop_price=10.68, target_price=13.80, risk_budget_pct=1.5
    )
    assert odds_ok["low_buy"]["rr_ratio"] > odds_ok["chase_plus5"]["rr_ratio"]
    assert odds_ok["low_buy"]["suggested_pos_pct"] > 0


def test_sector_anomaly_engine_classifications() -> None:
    ignite = classify_sector_anomaly(
        event_time="09:42", speed_5m_pct=2.3, has_early_leader_seal=True
    )
    assert ignite.kind == "IGNITE"

    bleed = classify_sector_anomaly(
        event_time="09:45",
        mainline_tech_gain_pct=2.4,
        window_15m_drop_pct=-3.6,
        is_meta_or_crowd_sector=True,
    )
    assert bleed.kind == "BLEED"

    laggard = classify_sector_anomaly(event_time="14:18", market_advancers=4500)
    assert laggard.kind == "LAGGARD"


def test_driver_attribution_redline4_never_counts_688_or_300_as_metaphysics() -> None:
    # 688 STAR Market hard-tech stock MUST have meta_pct == 0
    star = attribute_stock_drivers(
        symbol="688256.SH",
        name="寒武纪",
        inst_net_buy_yi=5.4,
        has_hard_tech_orders=True,
        earnings_beat=True,
    )
    assert star.meta_pct == 0
    assert star.fund_pct + star.pos_pct + star.meta_pct == 100
    assert star.drv_class == "hard"

    # 300 ChiNext hard-tech stock MUST have meta_pct == 0
    chinext = attribute_stock_drivers(
        symbol="300502.SZ",
        name="新易盛",
        inst_net_buy_yi=6.28,
        has_hard_tech_orders=True,
        earnings_beat=True,
    )
    assert chinext.meta_pct == 0
    assert chinext.fund_pct + chinext.pos_pct + chinext.meta_pct == 100

    # Metaphysics / Meme stock (九阳股份 + 哈基米豆浆) MUST flag meta
    meme = attribute_stock_drivers(
        symbol="002242.SZ",
        name="九阳股份",
        clarification_no_revenue=True,
        extra_meme_text="哈基米豆浆",
    )
    assert meme.meta_pct >= 50
    assert meme.drv_class == "meta"
    assert meme.fund_pct + meme.pos_pct + meme.meta_pct == 100
