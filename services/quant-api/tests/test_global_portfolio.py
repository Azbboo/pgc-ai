import pytest

from app.engines.strategy_arena.global_portfolio import (
    ACTIVE_4,
    SHADOW_CORE6,
    atr_scale,
    breaker,
    simulate_global_portfolio,
)
from app.engines.strategy_arena.models import STRATEGY_BY_ID, MarketHistoryBundle


def fixture():
    days = ["01", "02", "03", "04"]
    b = MarketHistoryBundle(days, {d: i for i, d in enumerate(days)}, {}, {}, {}, {}, {}, {}, {})
    picks = []
    for i in range(10):
        sym = f"60000{i}.SH"
        b.bars_by_sym[sym] = {d: dict(open=10, high=10, low=10, close=10, prev_close=10, vol=100.) for d in days}
        picks.append(dict(trade_date="01", symbol=sym, industry=f"行业{i}", strategy_id="first_board",
                          score=99-i, factors=dict(risk_themes=[str(i)], atr_14_pct=None)))
    states = {d: {"track_weights": dict(short_term=1., trend_small=1.), "gross_cap": 1.} for d in days}
    return b, picks, states


def run(b, picks, states, **kw):
    return simulate_global_portfolio(b, b.dates, picks, states, **kw)


def test_breaker_lag_hysteresis_and_scale():
    assert [atr_scale(x) for x in (None, 0, .01, .038, .1)] == [1, 1, 1.15, 1, .85]
    assert breaker([1., .94], False)
    assert breaker([1., .96], True)
    assert not breaker([1., .97], True)
    assert not breaker([1.] + [.9] * 10, False)
    b, picks, states = fixture()
    for bars in b.bars_by_sym.values():
        bars["02"].update(open=9.3, high=9.3, low=9.3, close=9.3)
    out = run(b, picks, states)
    assert [p["breaker_active"] for p in out["equity_curve"]] == [False, False, True, True]
    assert out["equity_curve"][2]["gross_cap"] == .5 and out["breaker_days"] == 2


def test_consensus_and_industry_concept_caps():
    b, picks, states = fixture()
    for p in picks:
        p["industry"] = "银行"
    twin = {**picks[-1], "strategy_id": "vol_breakout"}
    first = run(b, picks + [twin], states, shadow=True)["equity_curve"][0]
    assert first["holdings"] == [twin["symbol"], picks[0]["symbol"]]
    for i, p in enumerate(picks):
        p.update(industry=str(i), factors=dict(risk_themes=["主线"]))
    assert len(run(b, picks, states)["equity_curve"][0]["holdings"]) == 2


def test_locked_sale_and_fees():
    b, picks, states = fixture()
    bars = b.bars_by_sym[picks[0]["symbol"]]
    bars["02"].update(open=9, high=9, low=9, close=9)
    bars["03"].update(open=9.3, high=9.3, low=9.3, close=9.3, prev_close=9)
    curve = run(b, picks[:1], states)["equity_curve"]
    assert [len(p["holdings"]) for p in curve] == [1, 1, 0, 0]
    assert curve[1]["nav"] == pytest.approx(.9 + .09 / 1.0015)
    assert curve[2]["nav"] == pytest.approx(.9 + .093 * .9985 / 1.0015)
    assert run(b, picks[:1], states)["equity_curve"][:2] == simulate_global_portfolio(
        b, b.dates[:2], picks[:1], states)["equity_curve"]


def test_shadow_isolation():
    assert len(ACTIVE_4) == 4 and len(SHADOW_CORE6) == 6
    assert all(STRATEGY_BY_ID[s]["is_observation_demoted"] for s in SHADOW_CORE6 - ACTIVE_4)
    b, picks, states = fixture()
    p = {**picks[0], "strategy_id": "inst_vcp_breakout"}
    assert not run(b, [p], states)["equity_curve"][0]["holdings"]
    assert run(b, [p], states, shadow=True)["equity_curve"][0]["holdings"] == [p["symbol"]]


def test_auction_uses_previous_budget_and_closing_cannot_retroactively_sell():
    b, picks, states = fixture()
    p = {**picks[0], "strategy_id": "r08_weak_to_strong", "trade_date": "02"}
    states["02"]["gross_cap"] = 0.
    first = run(b, [p], states)["equity_curve"][1]
    assert first["exposure"] == pytest.approx(.1 / 1.0015 / first["nav"])
    states["01"]["gross_cap"] = 0.
    assert run(b, [p], states)["equity_curve"][1]["exposure"] == 0


def test_partial_trend_sale_books_only_half_and_does_not_require_a_future_exit():
    b, picks, states = fixture()
    p = {**picks[0], "strategy_id": "trend_core_dip_v2"}
    for state in states.values():
        state["track_weights"] = {"trend_large": 1.}
    b.bars_by_sym[p["symbol"]]["02"].update(open=10.3, high=11.2, low=10.3, close=11.1)
    early = simulate_global_portfolio(b, b.dates[:2], [p], states)["equity_curve"]
    second = early[1]
    assert second["exposure"] * second["nav"] == pytest.approx(.05 * 1.11 / 1.0015)
    b.bars_by_sym[p["symbol"]]["03"].update(open=7, low=6, high=12, close=10)
    assert run(b, [p], states)["equity_curve"][:2] == early
