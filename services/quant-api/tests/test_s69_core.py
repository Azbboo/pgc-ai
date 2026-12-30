import asyncio

import pytest
from test_auction_fast_loop import DAY
from test_auction_fast_loop import desk as desk
from test_s69_contract import compute
from test_s69_contract import market as market

from app.engines.call_auction.dual_scorer import _quant_stat_fallback, score_candidates_dual_async
from app.engines.call_auction.v6_scorer import qualify_v6_verdict as verdict


def test_rank_probability_gate_and_veto_priorities(market):
    row = dict(
        compute(market)["candidates"][0],
        gate_passed=True,
        dual_veto=False,
        k3_risk=74,
        pro_score=15,
        _stage="start",
        v6_score=82,
        dual_ai_prob=55,
        main_pool_rank=5,
    )
    assert verdict(row) == "CORE_MEAT"
    for change in (
        dict(main_pool_rank=0),
        dict(main_pool_rank=6),
        dict(main_pool_rank=True),
        dict(_stage="unknown"),
        dict(_raw={}),
        dict(_parts=None),
        dict(_stage="climax"),
        dict(_stage="ebb", dual_ai_prob=67.99),
        dict(dual_ai_prob=54.99),
        dict(v6_score=81),
        dict(is_observation=True),
        dict(main_pool_eligible=False),
    ):
        assert verdict(row | change) == "WATCH"
    assert verdict(dict(row, _stage="climax", v6_score=86)) == "CORE_MEAT"
    assert verdict(dict(row, _stage="ebb", dual_ai_prob=68)) == "CORE_MEAT"
    for change in (
        dict(gate_passed=None),
        dict(gate_passed=False),
        dict(dual_veto=True),
        dict(tail_hard_block=True),
        dict(k3_risk=75, pro_score=14.9),
        dict(brief={"anomaly_safety_distance": {"risk_level": "DANGER"}}),
    ):
        assert verdict(row | change) == "HIGH_RISK"
        assert verdict(dict(row | change, is_locked_yizi=True)) == "LOCKED_LIMIT"


def test_statistics_consume_uncapped_sector_and_no_shadow():
    def score(sec, pattern):
        row = dict(hunter_score=80, auc_pct_chg=3, sector_score=sec, sector_bonus_v6=4, tail_pattern=pattern)
        return _quant_stat_fallback(row, {}, emotion_stage="start")[0]

    assert score(20, "TAIL_AMBUSH") == score(20, "STEADY") == 74.4
    assert score(10, "STEADY") == 60.4 and score(20, "TAIL_SURGE") == 78.4


@pytest.mark.parametrize("veto", [False, True])
def test_single_channel_cannot_lift_quant_probability(market, veto):
    row = dict(compute(market)["candidates"][0], gate_passed=True)

    async def only_risk(*args):
        return {"k3_risk": 1, "veto": veto}

    def score(**kw):
        return asyncio.run(
            score_candidates_dual_async(
                market[0], [row], trade_date=DAY, market_ctx={"emotion_stage": "start"}, samples=1, **kw
            )
        )[0]

    quant = score(is_live_today=False)
    partial = score(llm_caller=only_risk)
    assert partial["engine_mode"] == "大模型单通道降级"
    assert partial["dual_ai_prob"] == (15 if veto else quant["dual_ai_prob"])
    if veto:
        assert partial["verdict_tier"] == "HIGH_RISK"
