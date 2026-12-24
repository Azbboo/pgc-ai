"""As-of seat evidence, delayed buys and cash release on actual selling days."""

import json
from dataclasses import replace

import pytest

from app.domains.review.seat_registry import normalize_seat_pattern
from app.domains.strategy import repository, tracking
from app.domains.strategy.seat_profiles import load_seat_profiles
from app.engines.strategy_arena import (
    LEGACY_V1_PARAMS,
    STRATEGY_BY_ID,
    backtest_strategy_params,
    compute_pick_outcome,
    evaluate_strategy_on_date,
    get_exit_profile,
    resolve_canonical_entry_price,
    simulate_trade_exit_on_bundle,
)
from tests.test_strategy_dna_v2 import DAYS, PREV, SYM, TD, market, picks
from tests.test_strategy_tracking import db as db

SID = "hotmoney_resonance"
P = STRATEGY_BY_ID[SID]["default_params"]
BRANCH = "某证券上海明月路营业部"


def seat(day, name, buy, sell=0, idx=1, tag=None):
    return dict(td=day, symbol=SYM, side="BUY", seat_idx=idx, seat_name=name, hot_money_tag=tag,
                buy_yi=buy, sell_yi=sell, net_yi=buy - sell)


class Archive:
    def __init__(self, rows, aliases=()):
        self.rows, self.aliases = rows, aliases

    def fetchall_dicts(self, sql, args):
        if "lhb_seat_aliases" in sql:
            return [dict(a) for a in self.aliases]
        assert "intel_lhb_seats" in sql and "BETWEEN" in sql
        return [x for x in self.rows if args[0] <= x["td"] <= args[1]]


def joint(day=TD):
    return [seat(day, "机构专用", .4), seat(day, BRANCH, .35, idx=2, tag="陈小群"),
            seat(day, "普通营业部", .2, idx=3)]


def test_alias_does_not_backfill_earlier_days_and_buy_sell_rows_do_not_double_count():
    b = market()
    alias = dict(created_at=TD + " 01:00:00", normalized_pattern=normalize_seat_pattern(BRANCH),
                 is_active=True, trader_name="陈小群")
    rows = [dict(r, hot_money_tag=None) for day in (PREV, TD) for r in joint(day)]
    rows.append(dict(rows[-2], side="SELL"))
    b.seat_profiles_by_date = load_seat_profiles(Archive(rows, [alias]), b)
    assert b.seat_profiles_by_date[PREV][SYM]["high_hot_cnt"] == 0
    today = b.seat_profiles_by_date[TD][SYM]
    assert today["high_hot_net_yi"] == .35 and today["high_hot_cnt"] == 1
    assert today["inst_3d_days"] == 2
    assert picks(b, SID)[0]["factors"]["entry_mode"] == "NEXT_OPEN"
    alias.update(is_active=False, updated_at=TD)
    assert not load_seat_profiles(Archive(joint(), [alias]), b)[TD][SYM]["high_hot_cnt"]


@pytest.mark.parametrize(("extra", "flag"), [
    ([seat(TD, "东方财富拉萨东环路营业部", .2, idx=4), seat(TD, "东方财富拉萨团结路营业部", .2, idx=5)], "has_lasa_crowd"),
    ([seat(TD, "机构专用", .3, .29, idx=4)], "has_fake_inst"),
    ([seat(TD, "中金上海分公司", .8, idx=4)], "has_quant_dominant"),
    ([seat(TD, "某大额营业部", 2, idx=4)], "is_buy1_solo"),
])
def test_all_four_vetoes(extra, flag):
    b = market()
    b.seat_profiles_by_date = load_seat_profiles(Archive(joint()), b)
    assert picks(b, SID)
    b.seat_profiles_by_date = load_seat_profiles(Archive(joint() + extra), b)
    assert b.seat_profiles_by_date[TD][SYM][flag]
    assert not picks(b, SID)


def test_institution_streak_requires_adjacent_trading_days_and_positive_net():
    b = market()
    rows = [r for d in DAYS[-3:] for r in joint(d)]
    for r in rows:
        r["hot_money_tag"] = None
    b.seat_profiles_by_date = load_seat_profiles(Archive(rows), b)
    signal, = picks(b, SID)
    assert signal["factors"]["inst_3d_days"] == 3 and "连续3日" in signal["signal_tag"]
    b.seat_profiles_by_date = load_seat_profiles(Archive([r for r in rows if r["td"] != PREV]), b)
    assert not picks(b, SID)


def test_v1_summary_rollback_does_not_switch_to_tomorrows_open():
    b = market()
    b.lhb_by_date[PREV] = {SYM: {"seat_profile": "机构", "net_yi": 1}}
    assert not picks(b, SID)
    old, = evaluate_strategy_on_date(b, SID, LEGACY_V1_PARAMS[SID], TD)
    assert old["price"] == 10.4 and "entry_mode" not in old["factors"]
    assert compute_pick_outcome(b, SYM, PREV, 10, strategy_id=SID)["next_trade_date"] == TD


SIGNAL, BUY, SELL = DAYS[20:23]


def history():
    b = market()
    b.seat_profiles_by_date = load_seat_profiles(Archive(joint(SIGNAL)), b)
    b.auction_by_date[BUY] = {SYM: {"m_price": 20.4, "auc_pct_chg": 2}}
    b.bars_by_sym[SYM][BUY].update(qfq_ratio=.5, open=10.1, low=10, high=11, close=10.5)
    b.bars_by_sym[SYM][SELL].update(open=10.6, high=10.9, low=10.3, close=10.8)
    b.emotion_by_date[SIGNAL] = {"emotion_stage": "ferment", "emotion_score": 68}
    return b


def test_delayed_open_is_the_basis_of_every_forward_measurement():
    b = history()
    options = dict(strategy_id=SID, entry_mode="NEXT_OPEN")
    assert resolve_canonical_entry_price(b, SYM, SIGNAL, 10, **options) == 10.2
    for n in (3, 5, 10, 20):
        b.bars_by_sym[SYM][DAYS[21+n]].update(close=11, high=11)
    out = compute_pick_outcome(b, SYM, SIGNAL, 10, **options)
    assert out["next_trade_date"] == SELL and out["t0_o2c_pct"] == 2.94
    assert (out["next_open_pct"], out["next_high_pct"], out["next_close_pct"]) == (3.92, 6.86, 5.88)
    assert all(out[f"t{n}_close_pct"] == 7.84 for n in (3, 5, 10, 20))
    b.auction_by_date.clear()
    assert resolve_canonical_entry_price(b, SYM, SIGNAL, 10, **options) == 10.1
    del b.bars_by_sym[SYM][BUY]
    assert compute_pick_outcome(b, SYM, SIGNAL, 10, **options) == {"outcome_status": "PENDING", "is_big_noodle": False}


def test_no_early_proceeds_no_slot_for_locked_buy_and_no_day_zero_fallback():
    b = history()
    rows, metrics = backtest_strategy_params(b, SID, P)
    assert len(rows) == 1 and rows[0]["next_trade_date"] == SELL
    assert metrics["verified_picks"] == 1
    first, second = metrics["equity_curve"][:2]
    assert first["trade_date"] == BUY and first["day_signal_pct"] == 0 and first["picks_count"] == 1
    assert second["trade_date"] == SELL and second["day_signal_pct"] > 5
    assert 0 < first["raw_return_pct"] < second["raw_return_pct"]
    short = replace(b, dates=DAYS[:21], date_to_idx={d: i for i, d in enumerate(DAYS[:21])})
    assert backtest_strategy_params(short, SID, P)[1]["equity_curve"] == []
    b.bars_by_sym[SYM][BUY].update(open=11, high=11, low=11, close=11, pct_chg=10)
    rows, metrics = backtest_strategy_params(b, SID, P)
    assert rows[0]["outcome_status"] == "UNBUYABLE" and "next_close_pct" not in rows[0]
    assert metrics["equity_curve"] == [] and metrics["verified_picks"] == 0


@pytest.mark.parametrize("opened", [9, 9.8])
def test_first_sellable_close_may_follow_the_observed_second_day(opened):
    b = history()
    b.bars_by_sym[SYM][SELL].update(open=opened, high=opened, low=9, close=9, pct_chg=-10)
    out = compute_pick_outcome(b, SYM, SIGNAL, 10, entry_mode="NEXT_OPEN")
    assert out["next_trade_date"] == SELL
    result = simulate_trade_exit_on_bundle(b, SYM, SIGNAL, 10, get_exit_profile(SID), entry_mode="NEXT_OPEN")
    assert result["exit_trade_date"] == DAYS[23] and result["hold_days"] == 2
    _, metrics = backtest_strategy_params(b, SID, P)
    assert metrics["equity_curve"][1]["day_signal_pct"] == 0
    assert metrics["equity_curve"][2]["day_signal_pct"] == result["net_ret_pct"]


def test_persisted_entry_and_buy_day_return_use_the_same_real_auction(db):
    version = dict(version_id=SID + "@v2.0", version_tag="v2.0", strategy_id=SID, params=P)
    repository._persist_version_picks_and_outcomes(db, history(), version, force_rescan=True)
    price, factors = db.fetchall_tuples(
        "SELECT entry_close, factors_json FROM strategy_daily_picks WHERE version_id=?", [version["version_id"]]
    )[0]
    assert price == 10.2
    data = json.loads(factors)
    assert data["close_price"] == 10.5 and data["t0_o2c_pct"] == 2.94
    assert str(db.fetch_scalar("SELECT next_trade_date FROM strategy_pick_outcomes")) == SELL


def test_sealed_observation_ignores_gap_and_waits_for_sellable_day():
    archive = [
        dict(day=f"2026-11-0{d}", stage="ferment", signals={}, versions={}, changes={SYM: 1.1}) for d in (2, 3, 4)
    ]
    archive[0].update(versions={SID: dict(version_id="v", params=P, guard=dict(level="pending"))},
                      signals={SID: [SYM]})
    archive[1]["opening_changes"] = {SYM: 1.02}
    assert tracking.report(archive[:2], SID, "v")["waiting"] == 1
    assert tracking.report(archive, SID, "v")["mean_pct"] == 12.2
    archive[1]["opening_changes"].clear()
    assert tracking.report(archive, SID, "v")["missing"] == 1
