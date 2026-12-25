"""Only contemporaneous, distinct evidence can advance a hit to the research list."""

from types import SimpleNamespace

from app.domains.strategy import opportunities, tracking
from app.engines.strategy_arena import STRATEGY_BY_ID, MarketHistoryBundle
from app.engines.strategy_arena.observed import main_flow, market_break_rate
from app.engines.strategy_arena.registry import STRATEGY_EVALUATORS, evaluate_strategy_on_date

DAY = "2026-11-04"
SYMBOL = "600111.SH"
# Three core strategies on this pre-cutover day, including vol_breakout before its demotion.
FIRST, SECOND, THIRD = "first_board", "vol_breakout", "r08_weak_to_strong"


def meta(key, status="normal", blocked=False):
    return {
        **STRATEGY_BY_ID[key], "stage_blocked": blocked, "is_observation_demoted": False,
        "tracking": {"guard": {"level": status, "weight": {"pause": .5, "reduce": .75}.get(status, 1)}},
    }


def hit(score=70, **changes):
    return {
        "symbol": SYMBOL, "name": "当日样本", "price": 10, "amount_yi": 10, "pct_chg": 3, "score": score,
        "grade": "A", "signal_tag": "当日命中", "quadrant": {"size": 9}, **changes,
    }


def test_resonance_is_not_a_multiplier():
    strategies = [meta(s) for s in (FIRST, SECOND, THIRD)]
    single = {FIRST: [hit(), hit()]}
    assert opportunities.resonance(single, strategies, "start")[0] == []
    scans = {**single, SECOND: [hit()], THIRD: [hit()]}
    items, active, excluded = opportunities.resonance(scans, strategies, "start")
    assert (len(items), active, excluded) == (1, 3, 0)
    pick = items[0]
    assert pick["score"] == pick["quadrant"]["x"] == 70
    assert pick["hit_strategy_count"] == 3
    assert len({m["strategy_id"] for m in pick["matched_strategies"]}) == 3
    assert "matched_strategies" not in single[FIRST][0]
    scans[SECOND] = [hit(insufficient_history=True)]
    assert not opportunities.resonance(scans, strategies[:2], "start")[0]


def test_blocked_and_paused_hits_cannot_supply_a_second_core_signal():
    scans = {FIRST: [hit(98)], SECOND: [hit(78)], THIRD: [hit(94)]}
    strategies = [meta(FIRST, blocked=True), meta(SECOND, "reduce"), meta(THIRD, "pause")]
    items, active, excluded = opportunities.resonance(scans, strategies, "start")
    assert (active, excluded) == (2, 1)
    assert items[0]["core_paused"] and items[0]["source_strategy"] == SECOND
    assert items[0]["quadrant"]["x"] == 58.5
    broader = opportunities.opportunities(scans, strategies, "start")
    assert not broader[0]["core_paused"]
    assert broader[0]["hit_strategy_count"] == 3 and broader[0]["source_strategy"] == SECOND


def test_break_protection_requires_observed_rate():
    bundle = SimpleNamespace(limits_by_date={}, pulse_by_date={}, emotion_by_date={DAY: {"break_rate": float("nan")}})
    params = STRATEGY_BY_ID[FIRST]["default_params"]
    assert market_break_rate(bundle, DAY) is None
    assert tracking.protection(FIRST, "start", params, None) == "全市场炸板率待核"
    bundle.pulse_by_date[DAY] = {"seal_rate": 72}
    assert market_break_rate(bundle, DAY) == 28
    assert not tracking.protection(FIRST, "start", params, 28)
    bundle.limits_by_date[DAY] = {s: {"limit_type": "u", "is_break": s == "甲"} for s in ["甲", "乙"]}
    assert market_break_rate(bundle, DAY) == 50
    assert "已达" in tracking.protection(FIRST, "start", params, 50)
    assert tracking.protection(SECOND, "unknown", {}, None)
    assert not tracking.protection(SECOND, "start", {}, None)


def test_capture_main_flow_in_pick_and_reject_impossible_values(monkeypatch):
    flow = {"main_net_yi": 4.0}
    bundle = MarketHistoryBundle(
        dates=[DAY], date_to_idx={DAY: 0}, bars_by_date={DAY: [hit()]}, bars_by_sym={}, limits_by_date={},
        industry_map={}, pulse_by_date={}, lhb_by_date={}, hot_by_date={}, capital_flow_by_date={DAY: {SYMBOL: flow}},
    )
    monkeypatch.setitem(STRATEGY_EVALUATORS, SECOND, lambda _: [hit()])
    initial = evaluate_strategy_on_date(bundle, SECOND, {}, DAY)[0]
    assert initial["score"] == 72
    flow["main_net_yi"] = 11
    revised = evaluate_strategy_on_date(bundle, SECOND, {}, DAY)[0]
    assert revised["score"] == 70
    assert revised["factors"]["main_net_yi"] is None
    assert initial["factors"]["main_net_yi"] == 4
    for val in [None, float("inf"), -11, 12]:
        assert main_flow({"main_net_yi": val}, 10) is None
