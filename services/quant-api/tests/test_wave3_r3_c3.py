"""The locked C3 specification. These checks never consult realized returns."""

from copy import deepcopy
from datetime import datetime
from math import fsum
from types import SimpleNamespace

import pytest

from app.domains.market.regime_router import INDICES, route
from app.domains.sector.inputs import _load_sector_inputs_from_db
from app.domains.strategy import live_intraday_service as live
from app.domains.strategy.activation import at_close
from app.engines.strategy_arena.global_portfolio import (
    ACTIVE_5,
    SHADOW_CORE8,
    atr_scale,
    simulate_global_portfolio,
)
from app.engines.strategy_arena.scoring import WEIGHTS, Samples, grade, score_day
from tests.test_global_portfolio import fixture
from tests.test_score_regime import market
from tests.test_strategy_tracking import db as db

VOL = "vol_breakout"
FIRST = "first_board"


def test_same_strategy_comparison_is_stable_across_sibling_distributions():
    b = market()
    picks = [dict(symbol=f"60000{i}.SH", score=20*i) for i in range(4)]
    rows = {FIRST: deepcopy(picks)}
    score_day(b, "030", rows, {})
    assert [p["score"] for p in rows[FIRST]] == [50.] * 4
    history = {"005": {FIRST: Samples([.1] * 5, "CLOSE")}, "004": {FIRST: [1.] * 100}}
    for other in ([], [dict(symbol=f"60{i:04}.SH", score=80.) for i in range(100)]):
        rows = {FIRST: deepcopy(picks), VOL: other}
        score_day(b, "030", rows, {**history, "029": {VOL: [1.] * 200, FIRST: Samples([1.] * 100, "NEXT_OPEN")}})
        assert [p["score"] for p in rows[FIRST]] == [95., 85., 75., 65.]
    rows = {FIRST: deepcopy(picks[:3])}
    score_day(b, "030", rows, history)
    assert [p["score"] for p in rows[FIRST]] == [100.] * 3


def test_weighted_inputs_and_dominant_fake_veto():
    b = market()
    assert fsum(WEIGHTS.values()) == pytest.approx(1.)
    sym = "600001.SH"
    b.seat_profiles_by_date["029"] = {sym: {"is_dominant_fake_inst": True, "high_inst_net_yi": 1.}}
    rows = {FIRST: [dict(symbol=sym, score=50.)]}
    score_day(b, "030", rows, {"029": {FIRST: [0.]}})
    factors = rows[FIRST][0]["factors"]
    assert factors["s_raw"] == pytest.approx(.475)
    assert factors["factor_breakdown"]["etf_inflow_3d5d"] == {"score": 50., "missing": True}
    assert factors["seat_noise"] and "席位" in factors["s_veto_reason"]
    assert grade(95, 90., .03, factors["seat_noise"])[0] == "A"


def test_light_risk_parity_and_cash_flows_reconcile():
    b, picks, states = fixture()
    assert [atr_scale(v) for v in (.001, .036, .038, .4, None)] == pytest.approx([1.15, .038/.036, 1., .85, 1.])
    picks[0]["factors"]["atr_14_pct"] = .1
    picks[1]["strategy_id"] = VOL
    picks[1]["factors"]["atr_14_pct"] = 10.
    b.bars_by_sym[picks[0]["symbol"]]["02"].update(close=10.3)
    contributions = {}
    book = simulate_global_portfolio(b, b.dates, picks[:2], states, contributions=contributions)
    assert set(contributions) == {FIRST, VOL}
    assert sum(contributions.values()) == pytest.approx(book["equity_curve"][-1]["nav"]-1, abs=1e-9)
    assert len(ACTIVE_5) == 5 and SHADOW_CORE8 - ACTIVE_5 == {
        "sector_resonance_trend", "inst_vcp_breakout", "mainline_leader_dip",
    }


def test_defensive_excess_is_uninvested():
    days = market().dates
    prices = {d: {s: {"close": 200 - 2*i} for s in INDICES} for i, d in enumerate(days)}
    bear = route(days, {}, prices, days[-1])
    assert bear["mkt_trend"] == -1.
    weights = bear["track_weights"]
    assert weights["defensive"] == pytest.approx(.35)
    assert sum(weights.values()) == pytest.approx(.80)
    b, picks, _ = fixture()
    for p in picks:
        p["strategy_id"] = "consumer_dividend_rotation"
    book = simulate_global_portfolio(b, b.dates, picks, dict.fromkeys(b.dates, bear))
    assert book["equity_curve"][0]["exposure"] == pytest.approx(.35 * bear["gross_cap"], abs=1e-5)


def test_sector_window_reads_previous_session_only(db):
    days = [f"2026-10-{i:02d}" for i in range(1, 13)]
    db.executemany("INSERT INTO screener_daily_snapshot VALUES (?, '600001.SH','样本',10,10,10,10,10,0,100,2,1)",
                   [(day,) for day in days])
    db.executemany("""INSERT INTO etf_daily_flow (trade_date,etf_symbol,super_sector_id,est_net_inflow_yi)
                      VALUES (?, '159928.SZ','SUPER_CONSUMER',?)""", [(day, i) for i, day in enumerate(days)])
    for day in days[-2:]:
        inp = _load_sector_inputs_from_db(db, days=1, end_trade_date=day)
        i = days.index(day)
        assert inp["dates"] == days[i-9:i+1]
        assert inp["prior_etf_day"] == days[i-10]
        assert sorted(inp["etf_flow_by_date"]) == days[i-10:i]


def test_historical_shadow_ends_at_retirement_or_first_activation():
    v = dict(status="ARCHIVED", created_at="2026-12-10", version_id=VOL+"@shadow-old", version_tag="v2-影",
             strategy_id=VOL, summary={"retired_at": "2026-12-23T16:00:00Z"})
    assert at_close([v], "2026-12-23")[0]["status"] == "SHADOW"
    assert not at_close([v], "2026-12-24")
    v.update(promoted_at="2026-12-24", summary={"activation_windows": [
        {"from": "2026-12-11", "to": "2026-12-12"}, {"from": "2026-12-24", "to": "2026-12-25"},
    ]})
    assert at_close([v], "2026-12-10")[0]["status"] == "SHADOW"
    assert not at_close([v], "2026-12-23")


def test_mixed_phase_samples_stay_independent_across_days():
    b = market()
    history = {"029": {VOL: {"NEXT_OPEN": [1.], "CLOSE": [0.]}}}
    rows = {VOL: [dict(symbol="600002.SH", entry_mode="NEXT_OPEN", score=90.),
                  dict(symbol="600001.SH", entry_mode="CLOSE", score=70.)]}
    score_day(b, "030", rows, history)
    assert [p["score"] for p in rows[VOL]] == [100., 0.]
    assert rows[VOL][0]["factors"]["score_samples"] == {"NEXT_OPEN": [.5], "CLOSE": [.5]}
    assert history["030"][VOL] == rows[VOL][0]["factors"]["score_samples"]


def test_cache_rejects_undated_post_cutoff_or_after_close_snapshot(monkeypatch):
    day = "2026-12-24"
    snapshot = {"trade_date": day, "bars": {"600001.SH": {"close": 10.4}}}
    monkeypatch.setattr(live, "get_redis_runtime", lambda cfg: SimpleNamespace(get_json=lambda key: snapshot))

    def read():
        return live._fetch_live_daily_cached(None, day, cutoff_cn=datetime(2026, 12, 24, 14, 40))

    assert not read()
    for stamp in ("2026-12-23T14:39", "2026-12-24T14:40:01", "2026-12-24T15:00", "bad"):
        snapshot["observed_at"] = stamp
        assert not read()
    snapshot["observed_at"] = "2026-12-24T14:39:59"
    assert read() == snapshot["bars"]
