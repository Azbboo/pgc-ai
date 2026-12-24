"""Keep observation, strategy admission and simulated fills separate."""

import pytest

from app.engines.strategy_arena import STRATEGY_BY_ID, evolution
from app.engines.strategy_arena.backtest import backtest_strategy_params
from app.engines.strategy_arena.global_portfolio import simulate_global_portfolio
from app.engines.strategy_arena.outcomes import compute_pick_outcome
from app.engines.strategy_arena.registry import ranked_scan
from tests.test_strategy_dna_v2 import SYM, TD, market
from tests.test_strategy_p2_wave1 import _fb_bundle

DAY = "2026-12-21"
TURNOVER, YIZI = "600001.SH", "600002.SH"
SID = "vol_breakout"


@pytest.fixture
def sealed_boards():
    bundle = _fb_bundle(DAY, [
        (TURNOVER, "换手股份", 1.5, 5., 2.),
        (YIZI, "一字股份", 1.5, 5., 10.),
    ])
    bundle.emotion_by_date[DAY] = {"emotion_stage": "start", "emotion_score": 60}
    bundle.bars_by_sym[YIZI][DAY]["low"] = 11.
    bundle.limits_by_date[DAY][YIZI]["first_time"] = "09:25"
    for bar in bundle.bars_by_date[DAY]:
        bar.update(raw_open=bar["open"], raw_close=11., raw_prev_close=10.)
        bundle.limits_by_date[DAY][bar["symbol"]]["open_times"] = 0
    return bundle


@pytest.mark.parametrize("display", [True, False])
def test_ranked_scan_scores_sealed_turnover_but_excludes_yizi(sealed_boards, display):
    picks = ranked_scan(sealed_boards, DAY, {"first_board": {}}, {}, display=display)["first_board"]
    assert [p["symbol"] for p in picks] == [TURNOVER]
    pick = picks[0]
    assert pick["quadrant"]["sweet"] and pick["factors"]["open_times"] == 0
    assert pick["score"] == pick["factors"]["percentile_score"] == 50.
    assert pick["grade"] == "B"


def test_sealed_turnover_is_visible_but_not_fillable_at_close(sealed_boards):
    order = dict(strategy_id="first_board", trade_date=DAY, symbol=TURNOVER, entry_mode="CLOSE", score=90.)
    regimes = {DAY: {"gross_cap": .8, "track_weights": {"short_term": 1.}}}

    def holdings():
        return simulate_global_portfolio(sealed_boards, [DAY], [order], regimes)["equity_curve"][0]["holdings"]

    outcome = compute_pick_outcome(sealed_boards, TURNOVER, DAY, 11., strategy_id="first_board", entry_mode="CLOSE")
    assert outcome["outcome_status"] == "UNBUYABLE" and outcome.get("split_trail_ret_pct") is None
    assert holdings() == []
    sealed_boards.limits_by_date[DAY][TURNOVER]["open_times"] = 1
    assert holdings() == [TURNOVER]


@pytest.mark.parametrize("stage", ["ebb", "diverge"])
def test_ranked_scan_respects_default_and_explicit_stage_blocks(stage):
    bundle = market(SID)
    bundle.emotion_by_date[TD] = {"emotion_stage": stage}

    def scan(version):
        return ranked_scan(bundle, TD, {SID: version}, {})[SID]

    defaults = STRATEGY_BY_ID[SID]["default_params"]
    assert [p["symbol"] for p in scan({"params": dict(defaults, blocked_stages=[])})] == [SYM]
    assert scan({"params": dict(defaults, blocked_stages=[stage])}) == []
    assert scan({}) == []


def test_parameter_backtest_applies_ebb_veto():
    bundle = market(SID)
    bundle.evaluation_days = 1
    bundle.emotion_by_date[TD] = {"emotion_stage": "ebb"}
    defaults = STRATEGY_BY_ID[SID]["default_params"]
    allowed, _ = backtest_strategy_params(bundle, SID, dict(defaults, blocked_stages=[]))
    blocked, _ = backtest_strategy_params(bundle, SID, dict(defaults, blocked_stages=["ebb"]))
    assert [p["symbol"] for p in allowed] == [SYM]
    assert blocked == []


def test_evolution_ebb_mutation_really_changes_backtested_samples(monkeypatch):
    bundle = market(SID)
    base = dict(STRATEGY_BY_ID[SID]["default_params"], blocked_stages=[])
    for day in bundle.dates[6::3]:
        bundle.bars_by_sym[SYM][day].update(bundle.bars_by_sym[SYM][TD], trade_date=day, vol=200)
        bundle.emotion_by_date[day] = {"emotion_stage": "ebb"}
    bundle.emotion_by_date[TD] = {"emotion_stage": "ebb"}
    picks, metrics = backtest_strategy_params(bundle, SID, base)
    assert sum(p.get("next_close_pct") is not None for p in picks) >= evolution.MIN_TOTAL_VERIFIED_SAMPLES
    assert {p["emotion_stage"] for p in picks} == {"ebb"}
    veto_runs = []

    def observe(history, sid, params, **kwargs):
        rows, report = backtest_strategy_params(history, sid, params, **kwargs)
        if params.get("blocked_stages") == ["ebb"]:
            veto_runs.append([p["trade_date"] for p in rows])
        return rows, report

    monkeypatch.setattr(evolution, "backtest_strategy_params", observe)
    evolution.build_attribution_and_proposal(bundle, SID, "vol_breakout@v2.0", "v2.0", base, picks, metrics)
    assert veto_runs == [[]]
