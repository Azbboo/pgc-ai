"""R1 probes also run unchanged against the archived first cache implementation."""

from copy import deepcopy
from dataclasses import replace
from datetime import datetime

from app.domains.strategy.bundle_loader import apply_dynamic_qfq_to_bars
from app.domains.strategy.proposal_store import upsert_track_proposals
from app.engines.strategy_arena import STRATEGY_BY_ID, backtest
from app.engines.strategy_arena.as_of import Revisions, industries_on, on_date
from app.engines.strategy_arena.eval_cache import _PrefixDateMap, evolution_batch
from app.engines.strategy_arena.models import _compute_symbol_rolling_stats
from app.engines.strategy_arena.registry import ranked_scan
from app.engines.strategy_arena.scoring import board_ranks, etf_ranks
from app.engines.strategy_arena.signal_prices import decision_prices
from tests.test_evo_eval_cache import BREAK, VOL, _exact, _extend, _sample
from tests.test_strategy_dna_v2 import DAYS, PREV, SEALED, SYM, TD, market


def _stats(b):
    return _compute_symbol_rolling_stats(decision_prices(b, TD), SYM, b.date_to_idx[TD])


def _picks(b, sid=VOL):
    return ranked_scan(b, TD, {sid: {}}, {})[sid]


def test_observed_step_after_missing_bar():
    b = market(VOL)
    bars = b.bars_by_sym[SYM]
    missing = "2026-11-20"
    for day, pc, close in ((missing, 10.4, 10.2), ("2026-11-23", 10.2, 10.2), ("2026-11-24", 8.16, 8.16)):
        b.date_to_idx[day] = len(b.dates)
        b.dates.append(day)
        bars[day] = dict(bars[TD], trade_date=day, prev_close=pc, open=pc, close=close,
                         high=max(pc, close), low=close, pct_chg=(close / pc - 1) * 100)
        b.bars_by_date[day] = [bars[day]]
    apply_dynamic_qfq_to_bars(b.bars_by_sym, b.dates)
    del bars[missing], b.bars_by_date[missing]
    assert bars[TD]["qfq_ratio"] == bars["2026-11-23"]["qfq_ratio"] != 1.
    batch = evolution_batch(b, read_only=True)
    assert batch.eval_cache.enabled
    plain = _stats(b)
    actual = _stats(batch)
    assert (plain["cur"]["close"], plain["ma5"]) == (10.4, 10.08)
    assert (actual["cur"]["close"], actual["ma5"]) == (10.4, 10.08)
    for day in (TD, missing, "2026-11-23"):
        assert decision_prices(batch, day).bars_by_sym[SYM] == decision_prices(b, day).bars_by_sym[SYM]
    params = STRATEGY_BY_ID[VOL]["default_params"]
    rows, metrics = backtest.backtest_strategy_params(b, VOL, params, recompute_history=True)
    assert rows
    assert _exact(backtest.backtest_strategy_params(batch, VOL, params, recompute_history=True)) == _exact((rows, metrics))


def test_external_dna_never_crosses_scans():
    external = {}
    b = replace(market(VOL), scan_dna_cache=external)
    assert len(_picks(evolution_batch(b, read_only=True))) == 1
    revised = replace(b, limits_by_date={PREV: {SYM: SEALED}})
    assert _picks(evolution_batch(revised, read_only=True)) == _picks(replace(revised, scan_dna_cache=None)) == []
    assert external == {}
    external[(len(DAYS)-1, SYM, "daily")] = {"depth": 0, "dna_score": 50}
    assert _picks(revised) == []
    assert len(external) == 1


def test_writes_inside_batch_are_observable():
    source = market(VOL)
    observations = []

    def build(bundle, **kwargs):
        observations.append((_stats(bundle)["vol_mult_5d"], len(_picks(bundle))))
        bundle.bars_by_sym[SYM][TD]["vol"] = 1

    versions = {sid: dict(version=dict(version_id=sid, version_tag="v2.0", params={}), picks=[], metrics={})
                for sid in (VOL, "trend_core_dip_v2")}
    upsert_track_proposals(None, source, versions, days=45, latest_td=TD, now=datetime(2026, 1, 1),
                           existing_open={}, feedback_ctx={}, builder=build)
    b = market(VOL)
    risks = b.fundamental_risk_by_sym = Revisions()
    risks.record(SYM, PREV, {"roe_pct": 2})
    batch = evolution_batch(b)
    assert on_date(batch, TD).fundamental_risk_by_sym[SYM]["roe_pct"] == 2
    risks.record(SYM, TD, {"roe_pct": -9})
    roe = on_date(batch, TD).fundamental_risk_by_sym[SYM]["roe_pct"]

    b, _ = _sample(BREAK)
    batch = evolution_batch(b)
    assert len(_picks(batch, BREAK)) == 1
    b.bars_by_sym[SYM][PREV]["vol"] = 110
    assert not _picks(b, BREAK)
    observed = dict(volume=observations, risk=roe, structure=len(_picks(batch, BREAK)))
    assert observed == dict(volume=[(1.6, 1), (.01, 0)], risk=-9, structure=0)

    b = market(VOL)
    batch = evolution_batch(b)
    assert _picks(batch)
    b.limits_by_date[PREV] = {SYM: SEALED}
    assert _picks(batch) == _picks(b) == []
    batch = evolution_batch(b)
    assert board_ranks(batch, TD)
    b.capital_flow_by_date[TD][SYM]["main_net_yi"] = 99.
    assert board_ranks(batch, TD) == board_ranks(b, TD) == {}
    for day in DAYS[-5:]:
        b.etf_flow_by_date[day] = [dict(super_sector_id="X", est_net_inflow_yi=1.)]
    batch = evolution_batch(b)
    assert etf_ranks(batch, TD)
    b.etf_flow_by_date[TD].clear()
    assert etf_ranks(batch, TD) == etf_ranks(b, TD) == {}
    batch = evolution_batch(b)
    assert industries_on(batch, TD)[SYM] == "银行"
    b.symbol_sectors_by_date[TD][SYM].append(dict(level="INDUSTRY", sector_code="X", sector_name="机械"))
    assert industries_on(batch, TD) == industries_on(b, TD) == {SYM: "机械"}


def test_future_listing_with_null_ratio_and_empty_calendar():
    b = market()
    b.bars_by_sym["empty"] = {}
    b.bars_by_sym["future"] = {TD: dict(b.bars_by_sym[SYM][TD], symbol="future", qfq_ratio=None)}
    batch = evolution_batch(b, read_only=True)
    assert batch.eval_cache.enabled
    for day in (PREV, TD):
        assert decision_prices(batch, day).bars_by_sym == decision_prices(b, day).bars_by_sym
    empty = replace(b, dates=[], date_to_idx={}, bars_by_date={}, bars_by_sym={})
    assert decision_prices(evolution_batch(empty, read_only=True), TD).bars_by_sym == {}


def test_view_copy_and_deepcopy_are_plain_detached_dicts():
    b = market(VOL)
    _extend(b)
    batch = evolution_batch(b, read_only=True)
    history = decision_prices(batch, TD).bars_by_sym[SYM]
    stats = _stats(batch)
    assert isinstance(history, _PrefixDateMap)
    for copied in (stats.copy(), deepcopy(stats)):
        assert type(copied) is dict and copied == _stats(b)
        assert copied["cur"] is copied["hist"][-1][1]
        assert copied["prev_bar"] is copied["prev_bars"][-1]
        copied["cur"]["vol"] = -1
        copied["hist"].clear()
        assert stats["cur"]["vol"] == 160 and len(stats["hist"]) == len(DAYS)
    for copied in (history.copy(), deepcopy(history)):
        assert type(copied) is dict and copied == decision_prices(b, TD).bars_by_sym[SYM]
        assert max(copied) == TD
        copied[TD]["vol"] = -1
        assert history[TD]["vol"] == 160
