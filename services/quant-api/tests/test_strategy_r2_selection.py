"""Date-bounded watch evidence, price-only scaling and conservative opening scores."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.domains.auction import sector_members_helper as live
from app.domains.trading_agent.market_candidates import build_market_candidates
from app.domains.trading_agent.pick_ranking import select_balanced_picks
from app.engines.call_auction import eval_r08_weak_to_strong_auction
from app.engines.strategy_arena.evaluators_auction import _prepare_auction_inputs
from app.engines.strategy_arena.stock_dna import compute_stock_dna, scan_dna
from tests.test_strategy_dna_v2 import BEFORE, DAYS, PREV, SEALED, SYM, TD, market, picks
from tests.test_strategy_p2_wave1 import _fb_bundle
from tests.test_strategy_p2_wave2 import GROWTH, growth_market
from tests.test_strategy_s43_auction import context
from tests.test_strategy_wave2_watch import CN, DAY, quote, theme_rows
from tests.test_strategy_wave2_watch import db as db


def next_morning(db, *, theme="", updated="2026-12-17 16:30", amount=31.01):
    quote(db, GROWTH, theme=theme, amount=amount)
    db.execute(
        """INSERT INTO subtheme_daily_pulse
        (trade_date,subtheme_code,subtheme_name,early_ignition_score,stage,updated_at)
        VALUES(?,'SUB:FINTECH_PAY','金融科技与跨境支付',95,'FERMENTING',?)""", [DAY, updated],
    )
    return build_market_candidates(db, DAY, [], cutoff_cn=datetime(2026, 12, 18, 8, 45, tzinfo=CN))


def test_next_morning_does_not_add_midnight_evidence_to_yesterdays_watch(db):
    theme_rows(db)
    row, = next_morning(db, theme="主线")
    assert row["quasi_zt_watch"]
    assert row["market_sources"] == ["强攻未封观察·主线"]
    assert not row.get("subtheme_codes")


@pytest.mark.parametrize(("updated", "amount"), [("2026-12-17 16:30", 31.01), ("2026-12-17 08:00", 4.99)])
def test_subtheme_alone_cannot_bypass_watch_eligibility_or_ice_quota(db, updated, amount):
    rows = next_morning(db, updated=updated, amount=amount)
    ranked = [dict(r, grade="A", composite_score=88) for r in rows]
    for stage in ("冰点", "退潮"):
        assert not select_balanced_picks(ranked, emotion_stage=stage)
    assert not rows


def test_qualified_subtheme_watch_keeps_relay_limits_next_morning(db):
    row, = next_morning(db, updated="2026-12-17 08:00")
    assert row["quasi_zt_watch"]
    ranked = [dict(row, grade="A", composite_score=88)]
    assert select_balanced_picks(ranked, emotion_stage="发酵")
    assert not select_balanced_picks(ranked, emotion_stage="冰点")


def test_turnover_is_not_price_volatility():
    sid = "sector_resonance_trend"
    b = growth_market(sid)
    value = b.valuation_by_date[TD][GROWTH]
    value["turnover_rate_f"] = 18.
    assert picks(b, sid)
    value["turnover_rate_f"] = 19.
    assert not picks(b, sid)


def test_first_board_normalizes_prior_gain_only_on_wider_boards():
    b = _fb_bundle(TD, [(sym, "样本股份", .5, 5., 2.) for sym in (SYM, GROWTH)])
    for sym in (SYM, GROWTH):
        b.bars_by_sym[sym][b.dates[-11]]["close"] = 8.  # 25%
    assert [p["symbol"] for p in picks(b, "first_board")] == [GROWTH]


def resonance(b, sym):
    b.seat_profiles_by_date[TD] = {sym: dict(
        has_fake_inst=False, has_lasa_crowd=False, has_quant_dominant=False, is_buy1_solo=False,
        high_inst_net_yi=.5, high_hot_net_yi=.6, high_hot_cnt=1, inst_3d_days=1, inst_3d_net_yi=.5,
    )}


def test_resonance_normalizes_preceding_gain_only_on_wider_boards():
    for sym, b in ((SYM, market()), (GROWTH, growth_market())):
        resonance(b, sym)
        b.bars_by_sym[sym][DAYS[-11]]["close"] = 10.4 / 1.70
        assert bool(picks(b, "hotmoney_resonance")) == (sym == GROWTH)


def add_loss(b):
    b.bars_by_sym[GROWTH][DAYS[-5]].update(pct_chg=-8, low=9.1, close=9.2, high=10)


@pytest.mark.parametrize("auction_first", [False, True])
def test_auction_and_daily_scores_labels_and_cache_are_independent(auction_first):
    b = growth_market()
    for bar in b.bars_by_sym[GROWTH].values():
        bar.update(high=10.29, low=9.75)
    add_loss(b)
    ctx = SimpleNamespace(bundle=b, date_idx=len(DAYS)-1, dna_cache={})
    modes = ("auction", "daily") if auction_first else ("daily", "auction")
    result = {mode: scan_dna(ctx, GROWTH, scale_mode=mode) for mode in modes}
    daily, auction = result["daily"], result["auction"]
    assert daily["noodle_cnt_20d"] == 0 and daily["dna_tag"] == "股性干净稳健"
    assert auction["noodle_cnt_20d"] == 1 and auction["dna_tag"] != daily["dna_tag"]
    assert auction["dna_score"] == pytest.approx(daily["dna_score"] - 9)
    assert auction["avg_amp_20d_norm"] == pytest.approx(daily["avg_amp_20d"] / 1.25)
    for mode in modes:
        assert scan_dna(ctx, GROWTH, scale_mode=mode) is result[mode]
    assert len(ctx.dna_cache) == 2


@pytest.mark.parametrize("sid", [
    "broken_board_rebound", "auction_hunter", "r08_weak_to_strong", "hotmoney_resonance",
])
def test_opening_scores_and_display_use_the_auction_loss_count(sid):
    b = growth_market("r08_weak_to_strong" if sid == "r08_weak_to_strong" else "auction_hunter")
    if sid == "broken_board_rebound":
        b.limits_by_date[BEFORE] = {GROWTH: {**SEALED, "limit_times": 2}}
    if sid == "r08_weak_to_strong":
        b.bars_by_sym[GROWTH][PREV].update(high=12)
    if sid == "hotmoney_resonance":
        resonance(b, GROWTH)
    reference, = picks(b, sid)
    add_loss(b)
    daily = compute_stock_dna(b, GROWTH, len(DAYS)-1)
    signal, = picks(b, sid)
    facts = signal["factors"]
    assert daily["noodle_cnt_20d"] == 0 and facts["noodle_cnt_20d"] == 1
    assert facts["dna_score"] == pytest.approx(daily["dna_score"] - 9)
    assert "股性干净稳健" not in (facts["dna_tag"] + signal["reason_brief"])
    if sid in ("broken_board_rebound", "hotmoney_resonance"):
        assert signal["score"] < reference["score"]


def test_opening_label_uses_conservative_normalized_amplitude():
    b = growth_market()
    for bar in b.bars_by_sym[GROWTH].values():
        bar.update(high=10.22, low=9.8)
    daily = compute_stock_dna(b, GROWTH, len(DAYS)-1)
    auction = compute_stock_dna(b, GROWTH, len(DAYS)-1, scale_mode="auction")
    assert daily["avg_amp_20d_norm"] < 3.2 < auction["avg_amp_20d_norm"]
    assert daily["dna_tag"] == "低波抗跌股性"
    assert auction["dna_tag"] == "股性干净稳健"


def test_direct_auction_scorer_converts_daily_context_without_mutating_it():
    sid = "r08_weak_to_strong"
    b = growth_market(sid)
    b.bars_by_sym[GROWTH][PREV].update(high=12)
    add_loss(b)
    ctx = context(b, sid)
    rows, sector, fd, previous, val, _, _ = _prepare_auction_inputs(ctx)
    daily = compute_stock_dna(b, GROWTH, len(DAYS)-1)
    previous[GROWTH]["dna"] = daily
    item, = eval_r08_weak_to_strong_auction(
        rows, sector_result=sector, fd_map=fd, prev_ctx=previous, valuation_map=val,
        emotion_stage="start", params=ctx.params,
    )
    assert daily["noodle_cnt_20d"] == 0 and item["dna"]["noodle_cnt_20d"] == 1
    assert item["dna"]["dna_score"] == pytest.approx(daily["dna_score"] - 9)


def test_live_opening_context_uses_the_same_penalty(db, monkeypatch):
    monkeypatch.setattr(live, "prior_session", lambda d: DAYS[DAYS.index(d) - 1])
    db.executemany(
        """INSERT INTO screener_daily_snapshot VALUES (?,?,'样本股份',10,10,9.1,?,10,?,100,10,1)""",
        [(d, GROWTH, 9.2 if d == BEFORE else 10, -8 if d == BEFORE else 0) for d in DAYS[:-1]],
    )
    _, context = live.load_prev_context_map(db, TD)
    dna = context[GROWTH]["dna"]
    assert dna["noodle_cnt_20d"] == 1 and dna["dna_tag"] != "股性干净稳健"
