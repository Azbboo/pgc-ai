"""One read-only track shares market inputs, never candidates or variant scores."""
import gc
import json
import weakref
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from app.domains.strategy import proposal_store
from app.domains.strategy.bundle_loader import apply_dynamic_qfq_to_bars
from app.domains.strategy.compact_rows import BarRow
from app.engines.strategy_arena import LEGACY_V1_PARAMS, STRATEGY_BY_ID, backtest, evolution, signal_prices
from app.engines.strategy_arena.as_of import Revisions, industries_on, on_date
from app.engines.strategy_arena.board_scale import daily_limits, scale_params_for_symbol
from app.engines.strategy_arena.eval_cache import _PrefixDateMap, evolution_batch
from app.engines.strategy_arena.models import _compute_symbol_rolling_stats
from app.engines.strategy_arena.registry import ranked_scan
from app.engines.strategy_arena.scoring import board_ranks, etf_ranks
from tests.test_chan_structure_causal import candles
from tests.test_strategy_dna_v2 import BEFORE, DAYS, PREV, SEALED, SYM, TD, market
from tests.test_strategy_p2_wave1 import _fb_bundle
from tests.test_strategy_r2_selection import resonance
from tests.test_strategy_r3_boundaries import proposal_market
from tests.test_structure_strategies_v3 import BREAK, CHAN, RED, platform

VOL = "vol_breakout"


def _extend(b):
    for i in range(1, 5):
        day = (date.fromisoformat(b.dates[-1]) + timedelta(days=1)).isoformat()
        b.bars_by_date[day] = []
        for bars in b.bars_by_sym.values():
            prev = bars[b.dates[-1]]
            price = prev["close"] * (.83 if i == 2 else 1.)
            bar = dict(prev, trade_date=day, prev_close=price, open=price, high=price+.1,
                       low=price-.1, close=price, pct_chg=0., vol=100.)
            bars[day] = bar
            b.bars_by_date[day].append(bar)
        b.date_to_idx[day] = len(b.dates)
        b.dates.append(day)
    apply_dynamic_qfq_to_bars(b.bars_by_sym, b.dates)


def _sample(sid):
    b = market("auction_hunter" if sid == RED else sid)
    if sid == "first_board":
        b = _fb_bundle("2026-12-21", [(SYM, "测试股份", .5, 5., 2.), ("300001.SZ", "样本股份", .5, 5., 2.)])
    if sid == "hotmoney_resonance":
        resonance(b, SYM)
    if sid == RED:
        b.limits_by_date[BEFORE] = {SYM: {**SEALED, "limit_times": 2}}
    if sid in (CHAN, BREAK):
        # Keep the confirmed turns but avoid artificial limit-up wicks.
        rows = candles((34, 30, 33, 31, 37, 34)) if sid == CHAN else platform()
        b.dates = DAYS[-len(rows):]
        b.date_to_idx = {day: i for i, day in enumerate(b.dates)}
        for day, row in zip(b.dates, rows, strict=True):
            b.bars_by_sym[SYM][day].update({**row, "trade_date": day, "pct_chg": .5})
    for bars in b.bars_by_sym.values():
        for prev, day in zip(b.dates, b.dates[1:], strict=False):
            bars[day]["prev_close"] = bars[prev]["close"]
    day = b.dates[-1]
    _extend(b)
    b.evaluation_days = 12
    return b, day


def _exact(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, ensure_ascii=False)


@pytest.mark.parametrize("sid", tuple(STRATEGY_BY_ID))
def test_exact_scan_backtest_and_mutations(sid, monkeypatch):
    source, day = _sample(sid)
    params = STRATEGY_BY_ID[sid]["default_params"]
    trials = []

    def record(*args, **kwargs):
        assert kwargs["recompute_history"]
        result = backtest.backtest_strategy_params(*args, **kwargs)
        trials.append(result)
        return result

    monkeypatch.setattr(evolution, "backtest_strategy_params", record)

    def run(b):
        trials.clear()
        history = {}
        ranked = ranked_scan(b, day, {sid: {}}, history)
        assert ranked[sid] and "factor_breakdown" in ranked[sid][0]["factors"]
        rows, metrics = backtest.backtest_strategy_params(b, sid, params, recompute_history=True)
        assert rows and rows[0]["next_close_pct"] is not None
        # Exercise the real mutation loop even for this single-event fixture.
        proposal = evolution.build_attribution_and_proposal(
            b, sid, sid+"@v3.0", "v3.0", params, rows * evolution.MIN_TOTAL_VERIFIED_SAMPLES, metrics,
        )
        assert len(trials) >= 2
        return _exact((ranked, history, rows, metrics, trials, proposal))

    expected = run(source)
    cached = evolution_batch(source, read_only=True)
    assert run(cached) == expected
    assert cached.eval_cache.qfq_epochs
    if sid in (CHAN, BREAK):
        assert cached.eval_cache.chan_signals if sid == CHAN else cached.eval_cache.breakout_pullback


def test_nonempty_evolution_proposal():
    source = proposal_market()
    params = LEGACY_V1_PARAMS[VOL]

    def propose(b):
        rows, metrics = backtest.backtest_strategy_params(b, VOL, params, version_tag="v1.0")
        result = evolution.build_attribution_and_proposal(b, VOL, VOL+"@v1.0", "v1.0", params, rows, metrics)
        assert result and result["attribution"]["validation_gate"]["passed"]
        return _exact(result)

    assert propose(source) == propose(evolution_batch(source, read_only=True))


def test_track_reuses_one_epoch_then_drops_it(monkeypatch):
    source = market()
    source.bars_by_sym[SYM][TD].update(prev_close=9., close=9., pct_chg=0.)
    apply_dynamic_qfq_to_bars(source.bars_by_sym, source.dates)
    calls = []
    openings = []
    original = signal_prices.through_signal

    def observe(bars):
        calls.append(len(bars))
        return original(bars)

    def window(bundle, sid, days):
        assert bundle.eval_cache.enabled
        view = signal_prices.decision_prices(bundle, PREV)
        assert view.bars_by_sym[SYM][PREV]["close"] == 10.
        openings.append(view.bars_by_sym[SYM][PREV]["open"])
        return evolution.verification_window(bundle, sid, days)

    monkeypatch.setattr(signal_prices, "through_signal", observe)
    monkeypatch.setattr(proposal_store, "verification_window", window)
    versions = {sid: dict(version=dict(version_id=sid, version_tag="v2.0", params={}), picks=[], metrics={})
                for sid in ("vol_breakout", "trend_core_dip_v2")}

    def run():
        proposal_store.upsert_track_proposals(None, source, versions, days=45, latest_td=TD,
                                              now=datetime(2026, 1, 1), existing_open={}, feedback_ctx={})

    run()
    assert calls == [len(DAYS) - 1]
    source.bars_by_sym[SYM][PREV]["raw_open"] = 9.73
    run()
    assert len(calls) == 2
    assert openings == [10., 10., 9.73, 9.73]
    assert not source.eval_cache.enabled


def test_prefix_hides_every_future_access_and_is_read_only():
    first = {"close": 10.}
    view = _PrefixDateMap({TD: {"close": 11.}, PREV: first}, PREV)
    assert list(view) == list(view.keys()) == [PREV] and len(view) == 1
    assert list(view.items()) == [(PREV, first)]
    assert PREV in view and TD not in view and view.get(TD, "missing") == "missing"
    with pytest.raises(KeyError):
        view[TD]
    with pytest.raises(TypeError):
        view[PREV] = {}
    with pytest.raises(TypeError):
        view.get(PREV)["close"] = 1
    assert first["close"] == 10.


def test_future_split_and_halt_do_not_repaint_prices_or_rolling_history():
    source = market(VOL)
    bars = source.bars_by_sym[SYM]
    bars[BEFORE].update(close=10.125, high=10.25)
    bars[PREV].update(prev_close=10.125)
    original = _compute_symbol_rolling_stats(source, SYM, len(DAYS)-1)
    expected = original["cur"]["close"], original["ma5"]
    _extend(source)
    cached = evolution_batch(source, read_only=True)
    assert signal_prices.decision_prices(cached, cached.dates[-1]).bars_by_sym is source.bars_by_sym
    assert cached.eval_cache.split_symbols is None and not cached.eval_cache.qfq_epochs
    view = signal_prices.decision_prices(cached, TD)
    assert max(view.bars_by_sym[SYM]) == TD
    stats = _compute_symbol_rolling_stats(view, SYM, len(DAYS)-1)
    assert (stats["cur"]["close"], stats["ma5"]) == expected
    for epoch in cached.eval_cache.qfq_epochs.values():
        assert all(isinstance(x, BarRow) for x in epoch.values())
    stats["hist"].clear()
    assert len(stats["hist"]) == len(DAYS)
    with pytest.raises(TypeError):
        stats["prev_bar"]["close"] = 1
    with pytest.raises(TypeError):
        stats["ma5"] = 1

    # A second split after a suspension. Both ends of the same epoch must
    # produce the exact multiply-backward prefix, including all raw prices.
    source = market()
    bars = source.bars_by_sym[SYM]
    del bars[DAYS[30]]
    source.bars_by_date[DAYS[30]] = []
    for i, factor in ((12, .95987654), (31, .84), (42, .93)):
        bars[DAYS[i]].update(prev_close=10*factor, pct_chg=0.)
    apply_dynamic_qfq_to_bars(source.bars_by_sym, source.dates)
    cached = evolution_batch(source, read_only=True)
    for i in (35, 31, 30, 12, 21, 7, 29, 41):
        day = DAYS[i]
        plain = signal_prices.decision_prices(source, day)
        hot = signal_prices.decision_prices(cached, day)
        assert hot.bars_by_sym[SYM] == plain.bars_by_sym[SYM]
        assert max(hot.bars_by_sym[SYM]) <= day
        for j in (i, 5, len(DAYS) - 1):
            assert _compute_symbol_rolling_stats(hot, SYM, j) == _compute_symbol_rolling_stats(plain, SYM, j)
    assert len(cached.eval_cache.qfq_epochs) == 3
    assert (DAYS[35], 5, SYM) in cached.eval_cache.rolling_stats
    assert (DAYS[35], 35, SYM) in cached.eval_cache.rolling_stats
    truncated = replace(source, dates=DAYS[:31])
    assert signal_prices.decision_prices(evolution_batch(truncated, read_only=True), DAYS[30]).bars_by_sym[SYM] == (
        signal_prices.decision_prices(source, DAYS[30]).bars_by_sym[SYM]
    )


def test_mutable_sources_live_overlays_and_replacements():
    b = market(VOL)
    b.industry_map = Revisions()
    b.industry_map.record(SYM, BEFORE, "银行")
    risks = b.fundamental_risk_by_sym = Revisions()
    risks.record(SYM, PREV, {"risk_tags": ["旧"], "roe_pct": 2})
    risks.record(SYM, TD, {"risk_tags": ["新"], "roe_pct": 3})
    for day in DAYS[-5:]:
        b.etf_flow_by_date[day] = [dict(super_sector_id="X", est_net_inflow_yi=1.)]
    batch = evolution_batch(b, read_only=True)
    assert board_ranks(batch, TD) == board_ranks(b, TD) == {SYM: .5}
    assert etf_ranks(batch, TD) == etf_ranks(b, TD) == {"X": .5}
    prior = on_date(batch, PREV)
    assert prior.fundamental_risk_by_sym[SYM]["roe_pct"] == 2
    prior.fundamental_risk_by_sym[SYM]["risk_tags"].clear()
    assert on_date(batch, PREV).fundamental_risk_by_sym[SYM]["risk_tags"] == ["旧"]
    assert on_date(batch, TD).fundamental_risk_by_sym[SYM]["roe_pct"] == 3
    for result in (board_ranks(batch, TD), etf_ranks(batch, TD), industries_on(batch, TD)):
        with pytest.raises(TypeError):
            result[SYM] = 1
    assert board_ranks(replace(batch, capital_flow_by_date={}), TD) == {}
    assert etf_ranks(replace(batch, etf_flow_by_date={}), TD) == {}
    assert industries_on(replace(batch, industry_map={}), TD) == {}
    assert not batch.eval_cache.accepts(replace(batch, dates=batch.dates[:]))
    assert not batch.eval_cache.accepts(replace(batch, bars_by_date=dict(batch.bars_by_date)))
    close = signal_prices.decision_prices(batch, TD)
    assert _compute_symbol_rolling_stats(close, SYM, 49)["cur"]["close"] == 10.4
    changed = dict(b.bars_by_sym[SYM])
    changed[TD] = dict(changed[TD], close=9., is_volume_projected=True)
    projected = replace(close, bars_by_sym={SYM: changed})
    assert _compute_symbol_rolling_stats(projected, SYM, 49)["cur"]["close"] == 9.
    assert not batch.eval_cache.accepts(projected)
    b.capital_flow_by_date[TD][SYM] = {"main_net_yi": 99.}
    b.etf_flow_by_date[TD].clear()
    b.industry_map.record(SYM, TD, "通信")
    for source in (b, evolution_batch(b), replace(batch, intraday_day=TD),
                   replace(batch, intraday_fallbacks={TD: {}})):
        assert board_ranks(source, TD) == {}
        assert etf_ranks(source, TD) == {}
        assert industries_on(source, TD)[SYM] == "通信"


def test_distinct_25_session_histories_for_two_variants(monkeypatch):
    b = proposal_market()
    for bars in b.bars_by_sym.values():
        for row in bars.values():
            if not row["pct_chg"]:
                row.update(high=13.18, low=12.82)
    b.evaluation_days = 35
    b.score_history[b.dates[5]] = {VOL: [.99]*30}
    b = evolution_batch(b, read_only=True)
    params = dict(STRATEGY_BY_ID[VOL]["default_params"], blocked_stages=[])
    rows, metrics = backtest.backtest_strategy_params(b, VOL, params)
    assert len(rows) >= 12
    variants = [("可入", dict(params, blocked_stages=[]), []), ("禁入", dict(params, blocked_stages=["diverge"]), [])]
    monkeypatch.setattr(evolution, "generate_bounded_mutations", lambda *a: variants)
    monkeypatch.setattr(evolution, "build_feedback_driven_mutations", lambda *a: [])
    observations = []
    histories = []

    def observe(bundle, day, versions, history, **kwargs):
        if day == b.dates[0]:
            assert history == {}
            histories.append(history)
        result = ranked_scan(bundle, day, versions, history, **kwargs)
        observations.append((day, len(result[VOL])))
        return result

    monkeypatch.setattr(backtest, "ranked_scan", observe)
    evolution.build_attribution_and_proposal(b, VOL, VOL+"@v3.0", "v3.0", params, rows, metrics)
    assert [d for d, _ in observations] == b.dates * 2
    assert histories[0] is not histories[1]
    assert len(histories[0][b.dates[5]][VOL]) == 3 and not histories[1][b.dates[5]]
    assert observations[5][1] == 3 and observations[65][1] == 0
    assert b.score_history == {b.dates[5]: {VOL: [.99]*30}}


def test_cache_release_and_no_mutable_pick_aliases():
    source, day = _sample(BREAK)
    batch = evolution_batch(source, read_only=True)
    ref = weakref.ref(batch.eval_cache)
    first = ranked_scan(batch, day, {BREAK: {}}, {})
    expected = _exact(first)
    first[BREAK][0]["factors"].update(support_price=-1., dna_score=-1.)
    assert _exact(ranked_scan(batch, day, {BREAK: {}}, {})) == expected
    assert batch.eval_cache.breakout_pullback and batch.eval_cache.dna_cache
    assert not source.eval_cache.enabled and source.scan_dna_cache is None
    del batch
    gc.collect()
    assert ref() is None


def test_box_width_and_dna_are_isolated():
    source, day = _sample(BREAK)
    batch = evolution_batch(source, read_only=True)
    params = STRATEGY_BY_ID[BREAK]["default_params"]

    def scan(width):
        ver = {BREAK: dict(params=dict(params, max_box_amp_pct=width))}
        return ranked_scan(batch, day, ver, {})[BREAK]

    assert not scan(1.)
    assert scan(20.)
    assert not scan(1.)
    idx = batch.date_to_idx[day]
    assert {key[-1] for key in batch.eval_cache.breakout_pullback} == {1.01, 1.2}
    assert (idx, SYM, "daily") in batch.eval_cache.dna_cache
    supplied = {}
    ranked_scan(replace(batch, scan_dna_cache=supplied), day, {BREAK: {}}, {})
    assert supplied == {}
    seen = []

    def observe(context, *args, **kwargs):
        seen.append(context.scan_dna_cache is batch.eval_cache.dna_cache)
        return []

    for changed in (dict(limits_by_date={}), dict(intraday_day=day), dict(bars_by_sym={}), dict(dates=list(batch.dates))):
        ranked_scan(replace(batch, **changed), day, {BREAK: {}}, {}, evaluate=observe)
    assert seen == [False] * 4


def test_compact_truthiness_and_local_scale_lifetime():
    bar = BarRow(TD, SYM, "样本", 10., 10., 10., 10., 10., 0., 1., 1., 1.)
    assert bar
    del bar["trade_date"]
    assert bar
    bar.clear()
    assert not bar
    bar["extra"] = 0
    assert bar
    p = dict(min_pct=-1., max_pct=3., min_amount_yi=4.)
    limits = daily_limits(p)
    for sym in (SYM, "300001.SZ", "920001.BJ"):
        assert limits(sym) == scale_params_for_symbol(p, sym)
        with pytest.raises(TypeError):
            limits(sym)["max_pct"] = 0
    assert limits("300001.SZ") is limits("688001.SH")
    old = limits("300001.SZ")
    p["max_pct"] = 4.
    assert old["max_pct"] == 4.5 and limits("300001.SZ")["max_pct"] == 6.
    assert limits(SYM)["max_pct"] == 4.
    assert daily_limits(dict(p, max_pct=4.))("300001.SZ")["max_pct"] == 6.


def test_mutable_compact_row_and_historical_revision_bypass_shared_cache():
    source = market(VOL)
    bar = BarRow.from_decision(source.bars_by_sym[SYM][TD])
    source.bars_by_sym[SYM][TD] = source.bars_by_date[TD][0] = bar
    batch = evolution_batch(source)
    assert batch is source and not batch.eval_cache.enabled
    assert ranked_scan(batch, TD, {VOL: {}}, {})[VOL]
    bar["vol"] = 1
    assert not ranked_scan(batch, TD, {VOL: {}}, {})[VOL]
    assert not batch.eval_cache.enabled

    risks = source.fundamental_risk_by_sym = Revisions()
    risks.record(SYM, PREV, {"roe_pct": 2})
    risks.record(SYM, TD, {"roe_pct": 3})
    batch = evolution_batch(source)
    assert on_date(batch, PREV).fundamental_risk_by_sym[SYM]["roe_pct"] == 2
    risks.history[SYM][0] = PREV, {"roe_pct": -2}
    assert on_date(batch, PREV).fundamental_risk_by_sym[SYM]["roe_pct"] == -2
    assert not batch.eval_cache.enabled


def test_only_read_only_loop_can_share_even_when_receiving_an_active_batch():
    source = proposal_market()
    assert not evolution_batch(source).eval_cache.enabled
    batch = evolution_batch(source, read_only=True)
    assert batch.eval_cache.accepts(batch)
    assert not evolution_batch(batch).eval_cache.enabled
    assert batch.eval_cache.accepts(batch)
