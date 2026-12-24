"""板幅、股性与日线及竞价筛选的因果边界。"""

from copy import deepcopy

import pytest

from app.engines.strategy_arena import LEGACY_V1_PARAMS, STRATEGY_BY_ID, evaluate_strategy_on_date
from app.engines.strategy_arena.board_scale import (
    auction_scale,
    board_scale_for_symbol,
    daily_scale,
    scale_params_for_symbol,
)
from app.engines.strategy_arena.selection import filter_auction_candidates_by_params, passes_dna
from app.engines.strategy_arena.stock_dna import compute_stock_dna
from tests.test_strategy_dna_v2 import DAYS, PREV, SEALED, SYM, TD, market, picks

GROWTH = "300674.SZ"


@pytest.mark.parametrize(("sym", "board", "daily", "auction"), [
    (SYM, 1, 1, 1), ("ST", 1, 1, 1), ("000001.SZ", 1, 1, 1),
    *((s, 2, 1.5, 1.25) for s in (GROWTH, "301123.SZ", "688001.SH", "689009.SH")),
    *((s, 3, 2, 1.5) for s in ("430001.BJ", "830001.BJ", "920001.BJ")),
])
def test_board_scales(sym, board, daily, auction):
    assert (board_scale_for_symbol(sym), daily_scale(sym), auction_scale(sym)) == (board, daily, auction)


def growth_market(sid=""):
    b = market(sid)
    for mapping in (b.bars_by_sym, b.industry_map, *b.limits_by_date.values(),
                    *b.capital_flow_by_date.values(), *b.valuation_by_date.values(),
                    *b.auction_by_date.values(), *b.symbol_sectors_by_date.values()):
        if SYM in mapping:
            mapping[GROWTH] = mapping.pop(SYM)
    for bar in b.bars_by_sym[GROWTH].values():
        bar["symbol"] = GROWTH
    if sid in ("auction_hunter", "r08_weak_to_strong"):
        b.auction_by_date[TD][GROWTH]["symbol"] = GROWTH
    return b


@pytest.mark.parametrize(("sym", "expected"), [(SYM, .05), (GROWTH, 0), ("920001.BJ", 0)])
def test_upper_wick_exemption_only_for_healthy_turnover_on_wider_boards(sym, expected):
    b = market()
    b.bars_by_sym = {sym: b.bars_by_sym[SYM]}
    bar = b.bars_by_sym[sym][PREV]
    bar.update(open=9.96, close=10.4, low=9.94, high=10.8, pct_chg=4)

    def fade():
        return compute_stock_dna(b, sym, len(DAYS)-1)["scumbag_rate_20d"]

    assert fade() == expected
    b.limits_by_date[PREV] = {sym: {**SEALED, "is_break": True}}
    assert fade() == .05
    b.limits_by_date.clear()
    bar.update(open=10.41)
    assert fade() == .05
    bar.update(open=9.96, high=10.99)
    assert fade() == .05  # 收盘偏低
    bar.update(high=12, low=8.9, pct_chg=4)
    assert fade() == .05  # 冲高回落超过板幅门槛


def test_only_last_twenty_sessions_and_no_streak_across_suspension():
    b = market()
    for d in (DAYS[-22], DAYS[-21], DAYS[-20], DAYS[-5], DAYS[-4], DAYS[-2], TD):
        b.limits_by_date[d] = {SYM: SEALED}
    del b.bars_by_sym[SYM][DAYS[-3]]
    dna = compute_stock_dna(b, SYM, len(DAYS)-1)
    assert dna["zt_cnt_20d"] == 5 and dna["zt_cnt_40d"] == 6
    assert dna["max_consec_boards_20d"] == 2
    b.bars_by_sym[SYM][TD].update(close=1, high=30, pct_chg=-90)
    assert compute_stock_dna(b, SYM, len(DAYS)-1) == dna


@pytest.mark.parametrize(("pct", "high", "daily", "auction"), [
    (-7.49, 10, 0, 0), (-7.5, 10, 0, 1), (-9, 10, 1, 1),
    (-1, 10.775, 0, 1), (-1, 10.95, 1, 1),
])
def test_auction_does_not_inherit_daily_risk_tolerance(pct, high, daily, auction):
    b = growth_market()
    b.bars_by_sym[GROWTH][PREV].update(close=10+pct/10, pct_chg=pct, high=high, low=9)
    dna = compute_stock_dna(b, GROWTH, len(DAYS)-1)
    assert (dna["noodle_cnt_20d"], dna["noodle_cnt_20d_auction"]) == (daily, auction)
    assert dna["avg_amp_20d_norm"] == dna["avg_amp_20d"] / 1.5
    assert dna["avg_amp_20d_norm_auction"] == dna["avg_amp_20d"] / 1.25
    params = {"max_noodle_20d": 0}
    assert passes_dna(dna, params) == (not daily)
    assert passes_dna(dna, params, scale_mode="auction") == (not auction)
    assert bool(filter_auction_candidates_by_params(
        "auction_hunter", [{"dna": dna}], params, emotion_stage="start",
    )) == (not auction)
    amp = {"max_amp_20d": dna["avg_amp_20d"] / 1.4}
    assert passes_dna(dna, amp) and not passes_dna(dna, amp, scale_mode="auction")


@pytest.mark.parametrize("sid", ["auction_hunter", "r08_weak_to_strong"])
def test_auction_registry_uses_conservative_history(sid):
    b = growth_market(sid)
    if sid == "r08_weak_to_strong":
        b.bars_by_sym[GROWTH][PREV].update(high=12)
    assert picks(b, sid, max_noodle_20d=0)
    b.bars_by_sym[GROWTH][DAYS[-3]].update(pct_chg=-8, low=9.1, close=9.2)
    assert not picks(b, sid, max_noodle_20d=0)


def test_scaled_keys_and_unchanged_daily_gates():
    for spec in STRATEGY_BY_ID.values():
        params = deepcopy(spec["default_params"])
        assert scale_params_for_symbol(params, SYM) == spec["default_params"]
        scaled = scale_params_for_symbol(params, GROWTH)
        assert params == spec["default_params"]
        for key in ("min_amount_yi", "min_vol_mult", "min_close_pos", "max_amp_20d", "max_zt_20d", "max_turnover_pct"):
            assert scaled.get(key) == params.get(key)
        if params.get("min_pct", 0) > 0:
            assert scaled["min_pct"] == params["min_pct"]
    for sid in ("vol_breakout", "trend_core_dip_v2", "mainline_leader_dip", "inst_vcp_breakout"):
        assert STRATEGY_BY_ID[sid]["default_params"]["max_zt_20d"] == 0
    for key in ("max_pct", "max_pre_10d_pct", "max_trend_5d_pct", "max_ret_20d", "max_gain_10d_pct",
                "max_atr_pct", "max_ma10_dev_pct", "max_box_amp_pct"):
        assert scale_params_for_symbol({key: 4}, GROWTH)[key] == 6
    assert scale_params_for_symbol({"min_pct": -4}, GROWTH, scale_mode="auction")["min_pct"] == -5


def test_breakout_amplitude_v1_and_st_guards():
    sid = "vol_breakout"
    b = growth_market(sid)
    # Keep the normalized historical amplitude above the 2.2% floor.
    for bar in b.bars_by_sym[GROWTH].values():
        bar.update(high=10.18, low=9.82)
    bar = b.bars_by_sym[GROWTH][TD]
    bar.update(close=10.8, high=10.85, pct_chg=8.)
    assert picks(b, sid)
    bar.update(close=11.25, high=11.3, pct_chg=12.5)
    assert not evaluate_strategy_on_date(b, sid, LEGACY_V1_PARAMS[sid], TD)
    bar.update(close=10.8, high=10.85, pct_chg=8., name="*ST测试")
    assert not picks(b, sid)


def test_first_board_pullback_still_requires_shrinking_volume():
    sid = "first_board_pullback"
    b = market(sid)
    assert picks(b, sid)
    b.bars_by_sym[SYM][TD].update(amount_yi=150, vol=500)
    assert not picks(b, sid)
