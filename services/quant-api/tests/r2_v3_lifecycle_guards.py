"""V3 pool lifecycle guards."""

from app.engines.v3_buy_lifecycle import (
    compute_v3_defense_levels,
    evaluate_v3_pool_state,
    infer_default_entry_mode,
)


def test_v3_buy_lifecycle_triple_gate_modes_eliminations_and_t0_guard() -> None:
    """Verify V3 triple gate, all 3 buy modes, 4 eliminations, holding exits, T+0 guard & pure-Chinese copy."""
    assert infer_default_entry_mode(source_tag="竞价分歧弱转强") == "AUC_CONFIRM"
    assert infer_default_entry_mode(source_tag="首板回踩", has_today_zt=True) == "BREAKOUT_RETEST"
    assert infer_default_entry_mode(source_tag="温和放量") == "RIGHT_DIP"

    # 1. Triple gate failure blocks trigger
    blocked = evaluate_v3_pool_state(
        current_stage="WATCHING",
        entry_mode="RIGHT_DIP",
        entry_ref_price=10.0,
        entry_price=None,
        watch_days=1,
        bar={"open": 10.0, "high": 10.4, "low": 9.95, "close": 10.35, "pct_chg": 3.5},
        ma5=10.1,
        ma10=10.0,
        ma20=9.8,
        vol_mult=1.1,
        market_above_ma10=False,
        theme_above_ma10=True,
        theme_mf_net_yi=5.2,
    )
    assert blocked["lifecycle_stage"] == "WATCHING"
    assert blocked["v3_gate"]["passed"] is False
    assert "V3" not in blocked["action_hint"]

    # 2. All three buy-point modes trigger when triple gate passes
    t_dip = evaluate_v3_pool_state(
        current_stage="WATCHING",
        entry_mode="RIGHT_DIP",
        entry_ref_price=10.0,
        entry_price=None,
        watch_days=2,
        bar={"open": 10.05, "high": 10.40, "low": 10.00, "close": 10.35, "pct_chg": 3.5},
        ma5=10.2,
        ma10=10.0,
        ma20=9.7,
        vol_mult=1.05,
        market_above_ma10=True,
        theme_above_ma10=True,
        theme_mf_net_yi=3.8,
    )
    assert t_dip["lifecycle_stage"] == "TRIGGERED"
    assert t_dip["v3_gate"]["passed"] is True

    t_retest = evaluate_v3_pool_state(
        current_stage="WATCHING",
        entry_mode="BREAKOUT_RETEST",
        entry_ref_price=10.0,
        entry_price=None,
        watch_days=1,
        bar={"open": 10.10, "high": 10.65, "low": 10.05, "close": 10.60, "pct_chg": 5.2},
        prev_bar={"open": 10.45, "close": 10.08},
        ma5=10.20,
        ma10=10.00,
        ma20=9.50,
        vol_mult=1.45,
        market_above_ma10=True,
        theme_above_ma10=True,
        theme_mf_net_yi=6.1,
    )
    assert t_retest["lifecycle_stage"] == "TRIGGERED"

    t_auc = evaluate_v3_pool_state(
        current_stage="WATCHING",
        entry_mode="AUC_CONFIRM",
        entry_ref_price=10.0,
        entry_price=None,
        watch_days=1,
        bar={"open": 10.25, "high": 10.40, "low": 10.15, "close": 10.30, "pct_chg": 2.5},
        ma5=10.1,
        ma10=10.0,
        ma20=9.6,
        vol_mult=1.3,
        auc_pct=2.2,
        auc_vol_ratio=1.6,
        market_above_ma10=True,
        theme_above_ma10=True,
        theme_mf_net_yi=2.0,
    )
    assert t_auc["lifecycle_stage"] == "TRIGGERED"
    assert "V3" not in t_auc["action_hint"]

    # 3. Four elimination rules
    e_break = evaluate_v3_pool_state(
        current_stage="WATCHING", entry_mode="RIGHT_DIP", entry_ref_price=10.0, entry_price=None, watch_days=1,
        bar={"open": 9.8, "high": 9.9, "low": 9.1, "close": 9.2, "pct_chg": -6.0},
        ma5=9.9, ma10=10.0, ma20=9.8, vol_mult=1.2, struct_low=9.6,
    )
    assert e_break["lifecycle_stage"] == "ELIMINATED"

    e_climax = evaluate_v3_pool_state(
        current_stage="WATCHING", entry_mode="RIGHT_DIP", entry_ref_price=10.0, entry_price=None, watch_days=1,
        bar={"open": 10.6, "high": 10.7, "low": 9.8, "close": 9.85, "pct_chg": -4.5},
        ma5=10.0, ma10=9.9, ma20=9.5, vol_mult=3.1,
    )
    assert e_climax["lifecycle_stage"] == "ELIMINATED"

    e_runaway = evaluate_v3_pool_state(
        current_stage="WATCHING", entry_mode="RIGHT_DIP", entry_ref_price=10.0, entry_price=None, watch_days=2,
        bar={"open": 11.5, "high": 12.1, "low": 11.4, "close": 12.0, "pct_chg": 5.0},
        ma5=11.0, ma10=10.5, ma20=9.8, vol_mult=1.2,
    )
    assert e_runaway["lifecycle_stage"] == "ELIMINATED"

    e_timeout = evaluate_v3_pool_state(
        current_stage="WATCHING", entry_mode="BREAKOUT_RETEST", entry_ref_price=10.0, entry_price=None, watch_days=5,
        bar={"open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0, "pct_chg": 0.0},
        ma5=10.0, ma10=9.9, ma20=9.6, vol_mult=1.0,
    )
    assert e_timeout["lifecycle_stage"] == "ELIMINATED"

    # 4. Holding defense: T+0 guard blocks same-day stop-out; T+1 executes hard/struct/BE/trail stops
    hold_t0 = evaluate_v3_pool_state(
        current_stage="HOLDING", entry_mode="RIGHT_DIP", entry_ref_price=10.0, entry_price=10.0, watch_days=1,
        bar={"open": 9.5, "high": 10.2, "low": 9.0, "close": 10.0, "pct_chg": 0.0},
        ma5=10.0, ma10=9.9, ma20=9.6, struct_low=9.6, can_exit_today=False,
    )
    assert hold_t0["lifecycle_stage"] == "HOLDING"

    hold_hard = evaluate_v3_pool_state(
        current_stage="HOLDING", entry_mode="RIGHT_DIP", entry_ref_price=10.0, entry_price=10.0, watch_days=2,
        bar={"open": 9.5, "high": 9.6, "low": 9.10, "close": 9.20, "pct_chg": -8.0},
        ma5=9.8, ma10=9.7, ma20=9.5, struct_low=9.6, can_exit_today=True,
    )
    assert hold_hard["lifecycle_stage"] == "EXITED"
    assert "硬止损" in hold_hard["exit_reason"]

    hold_be = evaluate_v3_pool_state(
        current_stage="HOLDING", entry_mode="BREAKOUT_RETEST", entry_ref_price=10.0, entry_price=10.0, watch_days=3,
        bar={"open": 10.5, "high": 10.6, "low": 9.98, "close": 10.10, "pct_chg": -4.0},
        ma5=10.4, ma10=10.1, ma20=9.6, high_since_entry=10.95, struct_low=9.6, can_exit_today=True,
    )
    assert hold_be["lifecycle_stage"] == "EXITED"
    assert hold_be["tp1_hit"] is True
    assert "保本" in hold_be["exit_reason"]

    defense = compute_v3_defense_levels(
        entry_price=10.0, struct_low=9.6, entry_mode="BREAKOUT_RETEST", high_since_entry=11.0, ma5=10.6, ma10=10.2
    )
    assert defense["tp1_hit"] is True
    assert defense["trailing_stop"] >= 10.03
