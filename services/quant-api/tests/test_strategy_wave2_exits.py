"""Signal-day risk levels, executable exits, archives and legacy versions."""

import json
from dataclasses import replace

import pytest

from app.domains.strategy.settlement import prepare_pick
from app.engines.strategy_arena import (
    LEGACY_V1_PARAMS,
    STRATEGY_BY_ID,
    backtest_strategy_params,
    compute_pick_outcome,
    evaluate_strategy_on_date,
    get_exit_profile,
    simulate_dual_track_metrics,
    simulate_trade_exit_on_bundle,
)
from app.engines.strategy_arena.exit_risk import effective_hard_stop_pct, signal_atr_fraction
from tests.test_chan_structure_causal import candles
from tests.test_strategy_dna_v2 import DAYS, SYM, TD, market
from tests.test_strategy_p2_wave2 import GROWTH, growth_market
from tests.test_structure_strategies_v3 import BREAK, CHAN, platform

DIP = "trend_core_dip_v2"
VOL = "vol_breakout"
SUPPORTS = {CHAN: 13.1, BREAK: 9.95, VOL: 10.14, "sector_resonance_trend": 9.99, "inst_vcp_breakout": 9.95}


def until(b, i):
    days = b.dates[:i+1]
    return replace(b, dates=days, date_to_idx={d: n for n, d in enumerate(days)})


def simulate(b, sid=DIP, *, sym=SYM, entry=15, version=None, **kwargs):
    return simulate_trade_exit_on_bundle(
        b, sym, DAYS[entry], 10, get_exit_profile(sid, version), one_way_cost=0, **kwargs,
    )


@pytest.mark.parametrize("closes", [
    [10, 10, 10, 9.9],                # Underwater and below MA5 on day four.
    [9.9, 9.9, 9.9, 9.9, 9.95],       # Still underwater, but recovered above MA5.
    [9.9, 9.9, 9.9, 9.9, 9.9],        # Exactly on MA5.
    [10.1, 10.1, 10.1, 10.1, 10.01],  # Below MA5, still in profit.
    [10.1, 10.1, 10.1, 10.1, 10.1, 9.9],  # First weak close on day six.
])
def test_only_fifth_close_can_trigger_weak_exit(closes):
    b = market()
    for i, close in enumerate(closes, 16):
        b.bars_by_sym[SYM][DAYS[i]].update(close=close)
    assert simulate(until(b, 15 + len(closes))) is None


@pytest.mark.parametrize("close", [9.9, 10.0])
def test_fifth_close_below_ma5_at_or_below_cost_exits_without_future_bars(close):
    b = market()
    history = b.bars_by_sym[SYM]
    for day in DAYS[16:20]:
        history[day].update(close=10.1)
    history[DAYS[20]].update(close=close)
    result = simulate(until(b, 20))
    assert result["exit_reason"] == "EARLY_WEAK" and result["hold_days"] == 5
    assert result["exit_trade_date"] == DAYS[20] and result["exit_reason_cn"] == "早期弱势提前离场"
    assert result["net_ret_pct"] == pytest.approx((close / 10 - 1) * 100)
    history[DAYS[21]].update(open=9.4, high=9.6, low=9.15, close=9.2)
    assert simulate(b) == result
    assert simulate(until(b, 20), version="v1.0") is None
    for sid in ("first_board", "auction_hunter", "r08_weak_to_strong"):
        assert simulate(b, sid)["hold_days"] == 1


def test_profit_taken_first_never_uses_weak_close_rule():
    b = market()
    b.bars_by_sym[SYM][DAYS[20]].update(high=10.8, low=9.85, close=9.9)
    result = simulate(until(b, 20))
    assert result["tp1_hit"] and result["exit_reason"] == "TRAIL_TP"
    assert result["net_ret_pct"] == pytest.approx(3.0)


def test_locked_fifth_close_sells_on_first_tradable_open():
    b = market()
    history = b.bars_by_sym[SYM]
    history[DAYS[20]].update(open=9.6, high=9.6, low=9.6, close=9.6, prev_close=10.67, pct_chg=-10)
    assert simulate(until(b, 20)) is None
    history[DAYS[21]].update(open=9.4, high=9.5, low=9.3, close=9.5, prev_close=9.6)
    result = simulate(until(b, 21))
    assert result["exit_reason"] == "EARLY_WEAK" and result["hold_days"] == 6
    assert result["exit_trade_date"] == DAYS[21] and result["net_ret_pct"] == -6


@pytest.mark.parametrize(("sid", "support", "reason", "day"), [
    (DIP, None, "EARLY_WEAK", 20), (VOL, 9.8, "STRUCT_STOP", 16),
])
def test_locked_exit_waits_even_if_price_recovers(sid, support, reason, day):
    b = market()
    history = b.bars_by_sym[SYM]
    # Keep the first lock above the hard floor to isolate the original close trigger.
    history[DAYS[day]].update(open=9.6, high=9.6, low=9.6, close=9.6, prev_close=10.67, pct_chg=-10)
    history[DAYS[day+1]].update(open=8.64, high=8.64, low=8.64, close=8.64, prev_close=9.6, pct_chg=-10)
    assert simulate(until(b, day+1), sid, struct_low=support) is None
    history[DAYS[day+2]].update(open=8.8, high=8.9, low=8.6, close=8.85, prev_close=8.64)
    result = simulate(until(b, day+2), sid, struct_low=support)
    assert result["exit_reason"] == reason and result["exit_trade_date"] == DAYS[day+2]
    assert result["hold_days"] == day + 2 - 15 and result["net_ret_pct"] == -12


def test_resealed_close_is_not_a_fill():
    b = market()
    b.bars_by_sym[SYM][DAYS[20]].update(open=10.12, high=10.2, low=9.45, close=9.45, prev_close=10.5)
    assert simulate(until(b, 20)) is None
    result = simulate(until(b, 21))
    assert result["exit_reason"] == "EARLY_WEAK" and result["hold_days"] == 6


@pytest.mark.parametrize(("sym", "atr", "expected"), [
    (SYM, .01, .075), (SYM, .04, .088), (SYM, .20, .10),
    (GROWTH, .05, .11), (GROWTH, .09, .15), ("920001.BJ", .10, .20),
])
def test_volatility_floor_and_cap(sym, atr, expected):
    assert effective_hard_stop_pct(.075, atr, sym) == pytest.approx(expected)


def test_fourteen_true_ranges_include_gaps_but_never_future_bars():
    b = growth_market()
    hist = b.bars_by_sym[GROWTH]
    for day in DAYS[:16]:
        hist[day].update(high=11, low=10.9, open=11, close=11, prev_close=10)
    assert signal_atr_fraction(b, GROWTH, 12) == 0
    assert signal_atr_fraction(b, GROWTH, 15) == pytest.approx(.1)
    hist[DAYS[16]].update(open=11, high=11, low=9.4, close=10.9)
    assert simulate(until(b, 16), sym=GROWTH) is None
    hist[DAYS[16]].update(low=9.3)
    assert simulate(until(b, 16), sym=GROWTH)["net_ret_pct"] == -15
    assert simulate(until(b, 16), sym=GROWTH, version="v1.0")["net_ret_pct"] == -8
    for day in DAYS[:16]:
        hist[day].update(open=10, high=10.1, low=9.9, close=10)
    hist[DAYS[16]].update(open=10, low=9.2, high=30, close=10)
    assert simulate(until(b, 16), sym=GROWTH)["net_ret_pct"] == -7.5


def test_next_open_range_cannot_widen_signal_day_stop():
    b = market()
    b.bars_by_sym[SYM][DAYS[16]].update(open=10, high=15, low=5, close=10)
    b.bars_by_sym[SYM][DAYS[17]].update(low=9.2)
    result = simulate(until(b, 17), entry_mode="NEXT_OPEN")
    assert result["hold_days"] == 1 and result["net_ret_pct"] == -7.5


def test_only_five_active_profiles_use_support():
    profiles = {sid: get_exit_profile(sid) for sid in STRATEGY_BY_ID}
    swing = {sid: p for sid, p in profiles.items() if p.mode == "split_trail"}
    assert {sid for sid, p in profiles.items() if p.use_close_struct_stop} == SUPPORTS.keys()
    assert all(p.tp1_fraction == .50 for p in swing.values())
    for sid in (DIP, "mainline_leader_dip"):
        b = market()
        b.bars_by_sym[SYM][DAYS[16]].update(low=9.65, close=9.7)
        assert simulate(until(b, 16), sid, struct_low=9.8) is None


@pytest.mark.parametrize("sid", SUPPORTS)
def test_signal_to_archive_and_actual_close_break(sid):
    b = market(sid)
    if sid == "sector_resonance_trend":
        b.benchmark_by_date = {d: {"000300.SH": {"close": 100}} for d in b.dates}
    hist = b.bars_by_sym[SYM]
    if sid in (BREAK, CHAN):
        rows = platform() if sid == BREAK else candles((14, 10, 13, 11, 17, 13.4))
        b.dates = DAYS[-len(rows):]
        b.date_to_idx = {d: i for i, d in enumerate(b.dates)}
        for d, bar in zip(b.dates, rows, strict=True):
            hist[d].update({**bar, "trade_date": d, "prev_close": bar["open"], "pct_chg": .5})
    pick, = evaluate_strategy_on_date(b, sid, {}, TD)
    support = pick["factors"]["struct_low"]
    assert support == pytest.approx(SUPPORTS[sid])
    price = pick["price"]
    for day, close in (("2026-11-20", support), ("2026-11-21", support-.01)):
        b.date_to_idx[day] = len(b.dates)
        b.dates.append(day)
        hist[day] = dict(hist[TD], trade_date=day, open=price, high=price, prev_close=price,
                         close=close, low=support-.02)
    assert evaluate_strategy_on_date(b, sid, {}, TD) == [pick]
    result = compute_pick_outcome(b, SYM, TD, price, strategy_id=sid, factors=pick["factors"])
    assert result["exit_reason"] == "STRUCT_STOP" and result["exit_trade_date"] == b.dates[-1]
    row = dict(symbol=SYM, trade_date=TD, entry_close=price, factors_json=json.dumps(pick["factors"]))
    prepare_pick(row, {"strategy_id": sid}, b)
    assert row["exit_reason"] == "STRUCT_STOP"
    assert row["split_trail_ret_pct"] == result["split_trail_ret_pct"]
    m = simulate_dual_track_metrics(b, [{**pick, "trade_date": TD}], strategy_id=sid)
    assert m["verified_picks"] == 1 and m["avg_close_pct"] == result["split_trail_ret_pct"]


def test_missing_invalid_or_too_close_support_and_split_units():
    b = market()
    b.bars_by_sym[SYM][DAYS[16]].update(low=9.7, close=9.86)
    assert simulate(until(b, 16), VOL, struct_low=10.2) is None
    b.bars_by_sym[SYM][DAYS[17]].update(low=9.7, close=9.84)
    assert simulate(until(b, 17), VOL, struct_low=10.2)["exit_reason"] == "STRUCT_STOP"
    for value in (None, -1, "bad", float("nan")):
        assert simulate(until(b, 17), VOL, struct_low=value) is None
    b.bars_by_sym[SYM][DAYS[15]].update(qfq_ratio=.5)
    assert simulate(until(b, 17), VOL, struct_low=19.6) is None
    assert simulate(until(b, 17), VOL, struct_low=19.7)["exit_reason"] == "STRUCT_STOP"


def test_legacy_backtest_without_version_metadata_uses_archived_profile():
    b = replace(market(VOL), evaluation_days=1)
    picks, metrics = backtest_strategy_params(b, VOL, LEGACY_V1_PARAMS[VOL])
    assert picks and "struct_low" not in picks[0]["factors"]
    assert metrics["exit_mode_label"] == get_exit_profile(VOL, "v1.0").label
