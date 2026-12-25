from copy import deepcopy

import pytest

from app.domains.market.regime_router import emotion_percentile, route
from app.engines.strategy_arena.models import STRATEGY_BY_ID, MarketHistoryBundle
from app.engines.strategy_arena.scoring import WEIGHTS, board_ranks, etf_ranks, grade, risk_track, score_day


def market():
    days = [f"{i:03}" for i in range(80)]
    return MarketHistoryBundle(days, {d: i for i, d in enumerate(days)}, {}, {}, {}, {}, {}, {}, {})


def test_neutral_and_weights():
    assert WEIGHTS == dict(low_atr_14=.20, dna_score=.30, raw_score=.25, mf_pct_board=.12,
                           etf_inflow_3d5d=.05, lhb_real=.05, s56_us=.03)
    assert sum(WEIGHTS.values()) == pytest.approx(1)
    rows = {"first_board": [dict(symbol="600001.SH", factors={}, score=88)]}
    score_day(market(), "030", rows, {})
    f = rows["first_board"][0]["factors"]
    assert f["raw_score"] == 88 and f["percentile_score"] == 50
    for k in WEIGHTS.keys() - {"raw_score"}:
        assert f["factor_breakdown"][k] == {"score": 50, "missing": True}


@pytest.mark.parametrize("dna,atr,noise,reason", [
    (49, .04, False, "股性"), (60, .066, False, "波动"), (70, None, False, "波动"), (88, .01, True, "席位"),
])
def test_quality_floor(dna, atr, noise, reason):
    g, note = grade(90, dna, atr, noise)
    assert g == "A" and reason in note
    assert grade(90, 50, .065, False) == ("S", None)
    assert grade(70, 0, None, False) == ("A", None)
    assert grade(69.99, 99, .01, False) == ("B", None)


def test_board_split_and_etf_no_price_proxy():
    b = market()
    for symbol, net in zip(["600001.SH", "600002.SH", "300001.SZ", "300002.SZ"], [4, 5, -2, -1], strict=True):
        b.bars_by_sym[symbol] = {"030": dict(amount_yi=10)}
        b.capital_flow_by_date.setdefault("030", {})[symbol] = dict(main_net_yi=net, source_flags="kp")
    ranks = board_ranks(b, "030")
    assert ranks["300002.SZ"] == ranks["600002.SH"] > ranks["600001.SH"]
    for day in b.dates[26:31]:
        b.etf_flow_by_date[day] = [dict(super_sector_id="a", est_net_inflow_yi=-2, pct_chg=10),
                                   dict(super_sector_id="b", est_net_inflow_yi=2, pct_chg=-10),
                                   dict(super_sector_id="c", pct_chg=20)]
    r = etf_ranks(b, "030")
    assert r["b"] > r["a"] and "c" not in r
    assert etf_ranks(b, "031") == {}


def test_score_window_and_auction_clock():
    b = market()
    sid = "r08_weak_to_strong"
    sym = "300001.SZ"
    b.bars_by_sym[sym] = {d: dict(open=10, high=10.2, low=9.8, prev_close=10, close=10) for d in b.dates}
    b.seat_profiles_by_date["030"] = {sym: dict(has_fake_inst=True)}
    history = {"006": {sid: [.1] * 20}}
    def run():
        rows = {sid: [dict(symbol=sym, score=80, factors={})]}
        score_day(b, "030", rows, deepcopy(history))
        return rows[sid][0]
    initial = run()
    assert initial["grade"] == "S"
    assert initial["factors"]["factor_breakdown"]["lhb_real"]["missing"]
    b.bars_by_sym[sym]["030"].update(high=99)
    history.update({"004": {sid: [1.] * 500}, "031": {sid: [1.] * 500}})
    assert run() == initial
    b.seat_profiles_by_date["029"] = {sym: dict(has_quant_dominant=True)}
    assert run()["grade"] == "A" and "席位" in run()["factors"]["s_veto_reason"]


def test_route_cutoffs_and_tracks():
    b = market()
    for i, d in enumerate(b.dates):
        b.emotion_by_date[d] = dict(up_cnt=i, down_cnt=100-i, zt_cnt=None, dt_cnt=None)
        b.benchmark_by_date[d] = {s: dict(close=100+i*k) for s, k in zip(
            ["000300.SH", "000905.SH", "000852.SH", "399006.SZ"], [1, 2, 3, 2], strict=True)}
    state = route(b.dates, b.emotion_by_date, b.benchmark_by_date, "060")
    assert state["above_cnt"] == 4 and state["size_rs_20d"] > 0 and state["mkt_trend"] > .6
    assert state["emotion_percentile"] > .95 and .65 <= state["gross_cap"] <= .85
    assert state["track_weights"]["defensive"] == pytest.approx(.2)
    b.emotion_by_date["061"]["up_cnt"] = 999999
    b.benchmark_by_date["061"]["000300.SH"]["close"] = 999999
    assert route(b.dates, b.emotion_by_date, b.benchmark_by_date, "060") == state
    b.emotion_by_date["000"]["up_cnt"] = 999999
    assert route(b.dates, b.emotion_by_date, b.benchmark_by_date, "060")["emotion_percentile"] < 1.
    assert emotion_percentile([{"zt_cnt": 1}, {"zt_cnt": 2}]) == 1.
    assert {risk_track(s) for s in STRATEGY_BY_ID} == set(state["track_weights"])
    for idx in b.benchmark_by_date.values():
        for row in idx.values():
            row["close"] = 1000 / row["close"]
    bear = route(b.dates, b.emotion_by_date, b.benchmark_by_date, "060")
    assert .18 <= bear["gross_cap"] <= .35
    assert bear["track_weights"]["defensive"] == .35
    assert sum(bear["track_weights"].values()) < 1
    flat = route(b.dates, {}, {}, "060")
    assert .35 <= flat["gross_cap"] <= .65 and flat["emotion_percentile"] == .5
    for r in (flat, state):
        assert sum(r["track_weights"].values()) == pytest.approx(1)


def test_midrank_formula_separates_auction_and_tracks():
    b = market()
    rows = {"first_board": [dict(symbol=f"60000{i}.SH", score=10*i) for i in range(4)],
            "vol_breakout": [dict(symbol="600009.SH", score=81)],
            "r08_weak_to_strong": [dict(symbol="600007.SH", score=100)],
            "inst_vcp_breakout": [dict(symbol="600008.SH", score=60)]}
    old = {"029": {"first_board": [0.] * 6}}
    score_day(b, "030", rows, old)
    # Four first-board signals only, even with a same-track closing peer.
    assert rows["first_board"][0]["score"] == pytest.approx(100 * (.6 * 1 + .4 * .875))
    assert rows["r08_weak_to_strong"][0]["score"] == 50
    assert rows["inst_vcp_breakout"][0]["score"] == 50


def test_frozen_actual_volatility_is_independent_of_strategy_subset():
    b = market()
    sym = "600001.SH"
    for index in range(1, 5):
        b.bars_by_sym[f"60000{index}.SH"] = {d: dict(open=10, high=10+.1*index, low=9.9, prev_close=10, close=10)
                                              for d in b.dates}
    candidate = {"first_board": [dict(symbol=sym, score=85)]}
    combined = {**deepcopy(candidate), "vol_breakout": [dict(symbol="600002.SH", score=55)]}
    score_day(b, "030", candidate, {})
    score_day(b, "030", combined, {})
    assert candidate["first_board"] == combined["first_board"]
    f = candidate["first_board"][0]["factors"]
    assert f["factor_breakdown"]["low_atr_14"]["score"] == 87.5
    assert f["atr_14_pct"] == pytest.approx(2.)


@pytest.mark.parametrize("tag", ["has_fake_inst", "has_lasa_crowd", "has_quant_dominant"])
def test_noisy_seats_veto_despite_verified_net(tag):
    b = market()
    sym, sid = "600001.SH", "first_board"
    b.bars_by_sym[sym] = {d: dict(open=10, high=10.2, low=9.8, prev_close=10, close=10) for d in b.dates}
    b.seat_profiles_by_date["029"] = {sym: {tag: True, "high_inst_net_yi": 2}}
    rows = {sid: [dict(symbol=sym, score=95)]}
    score_day(b, "030", rows, {"029": {sid: [.01] * 20}})
    p = rows[sid][0]
    assert p["score"] >= 90 and p["grade"] == "A"
    assert p["factors"]["factor_breakdown"]["lhb_real"]["score"] == 0
    assert p["factors"]["s_veto_reason"] == "龙虎榜席位杂音降档"
