"""End-to-end structure picks, opening-only gates and independent validation windows."""

import json
from copy import deepcopy
from dataclasses import replace

import pytest

from app.engines.strategy_arena import STRATEGY_BY_ID, evaluate_strategy_on_date, get_exit_profile
from app.engines.strategy_arena.evaluators_structure import breakout_pullback
from app.engines.strategy_arena.evolution import _split_is_oos_metrics, verification_window
from app.engines.strategy_arena.mutation_space import generate_bounded_mutations
from app.engines.strategy_arena.upgrades import LEGACY_V2_PARAMS
from tests.test_chan_structure_causal import candles
from tests.test_strategy_dna_v2 import BEFORE, DAYS, DUMP, PREV, SEALED, SYM, TD, market, picks

BREAK = "breakout_pullback_vcp"
CHAN = "chan_structure_buy"
RED = "broken_board_rebound"
RELAY = "r03_leader_relay"


def platform():
    rows = [dict(high=10, low=9.5, open=9.75, close=9.8, vol=110) for _ in range(10)]
    rows += [dict(high=9.96, low=9.75, open=9.8, close=9.9, vol=90) for _ in range(10)]
    rows += [dict(high=10.4, low=9.8, open=9.91, close=10.35, vol=160),
             dict(high=10.23, low=9.95, open=10, close=10.2, vol=90)]
    return rows


@pytest.mark.parametrize(("index", "changes"), [
    (20, dict(close=10.09)), (20, dict(high=11)), (20, dict(vol=149)), (21, dict(vol=120)),
    (21, dict(low=9.74)), (21, dict(close=9.99)), (21, dict(open=10.21)),
    (11, dict(low=9.43)), (11, dict(vol=310)), (21, dict(vol=0)),
])
def test_reject_false_breakout(index, changes):
    rows = platform()
    assert breakout_pullback(rows)["days_since_breakout"] == 1
    assert not breakout_pullback(rows[:-1])
    rows[index].update(changes)
    assert not breakout_pullback(rows)


def test_five_day_retest_and_support_failure():
    rows = platform()
    rows.extend([rows[-1].copy() for _ in range(4)])
    assert breakout_pullback(rows)["days_since_breakout"] == 5
    assert not breakout_pullback([*rows, rows[-1]])
    rows[-2]["close"] = 9.7
    assert not breakout_pullback(rows)


@pytest.mark.parametrize(("sid", "bars", "title"), [(BREAK, platform(), "颈线"), (CHAN, candles(), "日线三买")])
def test_structure_scan_risk_gates_and_mutations(sid, bars, title):
    b = market()
    b.dates = DAYS[-len(bars):]
    b.date_to_idx = {d: i for i, d in enumerate(b.dates)}
    for d, row in zip(b.dates, bars, strict=True):
        b.bars_by_sym[SYM][d].update({**row, "trade_date": d, "prev_close": row["open"], "pct_chg": .5})
    p = dict(STRATEGY_BY_ID[sid]["default_params"])
    # Isolate structure recognition from the synthetic large price steps of the stroke fixture.
    if sid == CHAN:
        b.scan_dna_cache = {(len(bars)-1, SYM, "daily"): {"depth": 0, "dna_tag": "样本观察中", "dna_score": 50}}
    pick, = evaluate_strategy_on_date(b, sid, p, TD)
    assert title in pick["signal_tag"] and pick["strategy_track"] == "TREND_ROTATION"
    assert get_exit_profile(sid, "v1.0").mode == "split_trail"
    assert pick["levels"]["stop_price"] < pick["price"] < pick["levels"]["target_price"]
    assert not any(k in pick["reason_brief"] for k in ("VCP", "CHAN", "DNA", "NEXT_OPEN"))
    assert generate_bounded_mutations(sid, p, {})
    json.dumps(pick, allow_nan=False)
    b.fundamental_risk_by_sym[SYM] = {"major_risk_flag": True}
    assert not picks(b, sid)
    b.fundamental_risk_by_sym.clear()
    b.sector_universe_by_date[TD]["SUPER:SUPER_FIN_PROP"]["lifecycle_stage"] = "CROWDED"
    assert not picks(b, sid)


def test_leadership_and_stable_right_side_required_but_v2_unchanged():
    sid = "mainline_leader_dip"
    b = market(sid)
    assert picks(b, sid)[0]["factors"]["support_days"] == 5
    b.sector_universe_by_date.clear()
    assert not picks(b, sid)
    assert evaluate_strategy_on_date(b, sid, LEGACY_V2_PARAMS[sid], TD)
    for k in ("同行甲", "同行乙"):
        b.industry_map[k] = "银行"
        b.limits_by_date.setdefault(TD, {})[k] = SEALED
    assert picks(b, sid)
    b.bars_by_sym[SYM][TD]["vol"] = 110
    assert not picks(b, sid)
    b.bars_by_sym[SYM][TD].update(vol=90, open=10.21)
    assert not picks(b, sid)


def test_trend_flow_and_price_support():
    sid = "trend_core_dip_v2"
    b = market(sid)
    assert picks(b, sid)
    b.capital_flow_by_date[TD][SYM]["main_net_yi"] = -.3
    assert not picks(b, sid)
    assert evaluate_strategy_on_date(b, sid, LEGACY_V2_PARAMS[sid], TD)
    b.capital_flow_by_date.clear()
    assert picks(b, sid)[0]["factors"]["main_net_yi"] is None
    b.bars_by_sym[SYM][TD]["vol"] = 101
    assert not picks(b, sid)


def test_red_open_is_invariant_to_every_post_auction_field():
    b = market("auction_hunter")
    b.limits_by_date[BEFORE] = {SYM: {**SEALED, "limit_times": 2}}
    signal, = picks(b, RED)
    assert signal["factors"]["entry_mode"] == "AUCTION_OPEN" and signal["price"] == 10.3
    b.bars_by_sym[SYM][TD].update(close=1, low=0, high=50, amount_yi=0, vol=1, pct_chg=-90)
    b.capital_flow_by_date[TD][SYM]["main_net_yi"] = -10
    b.emotion_by_date[TD]["emotion_stage"] = "ice"
    b.limits_by_date[TD] = {SYM: SEALED}
    assert picks(b, RED) == [signal]
    b.bars_by_date[TD] = []
    del b.bars_by_sym[SYM][TD]
    assert picks(b, RED) == [signal]
    b.auction_tick_features_by_date[TD] = {SYM: DUMP}
    assert not picks(b, RED)
    b.auction_tick_features_by_date.clear()
    b.auction_by_date[TD][SYM]["auc_amt"] = 1
    assert not picks(b, RED)


def test_hunter_sector_threshold_and_legacy():
    b = market("auction_hunter")
    assert picks(b, "auction_hunter", min_sector_score=10)
    assert picks(b, "auction_hunter", min_sector_score=11)  # No dated themes yet.
    for d in DAYS[-10:-7]:
        b.bars_by_sym[SYM][d].update(pct_chg=-7)
    assert not picks(b, "auction_hunter", min_sector_score=10)


def test_relay_sweet_spot_stage_and_redline():
    b = market(RELAY)
    for stage in ("start", "ferment", "ice", "ebb", "diverge", "climax", "unknown"):
        b.emotion_by_date[PREV]["emotion_stage"] = stage
        assert bool(picks(b, RELAY)) == (stage in {"start", "ferment"})
    b.emotion_by_date[PREV]["emotion_stage"] = "start"
    for pct in (.99, 1., 4.5, 4.51):
        b.auction_by_date[TD][SYM]["auc_pct_chg"] = pct
        assert bool(picks(b, RELAY)) == (1 <= pct <= 4.5)
    b.auction_by_date[TD][SYM]["auc_pct_chg"] = 3
    b.bars_by_sym[SYM][DAYS[-12]]["close"] = 5
    assert not picks(b, RELAY)


def test_window_reuses_history_and_training_cannot_settle_with_blind_quotes():
    base = market()
    long = replace(base, dates=[str(i) for i in range(185)])
    for sid in (CHAN, BREAK, "trend_core_dip_v2"):
        trend = verification_window(long, sid, 45)
        assert len(trend.evaluation_dates) == 120 and trend.bars_by_sym is long.bars_by_sym
        assert len(verification_window(base, sid, 45).evaluation_dates) == len(DAYS)
    assert len(verification_window(long, RED, 45).evaluation_dates) == 45
    assert long.evaluation_days is None
    signal = dict(symbol=SYM, trade_date=PREV, price=10, next_trade_date=TD, next_close_pct=20)
    def measure(b):
        return _split_is_oos_metrics(b, [signal], split_date=TD, max_daily_picks=3, strategy_id=CHAN)[0]
    before = measure(base)
    changed = deepcopy(base)
    changed.bars_by_sym[SYM][TD].update(high=16, close=15)
    assert measure(changed) == before and before["verified_picks"] == 0
