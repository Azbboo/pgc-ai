"""Adversarial callback and retained-view probes, also run against the R1 archive."""

from copy import deepcopy
from datetime import datetime

import pytest

from app.domains.strategy.proposal_store import upsert_track_proposals
from app.engines.strategy_arena.as_of import Revisions, on_date
from app.engines.strategy_arena.board_scale import daily_limits, scale_params_for_symbol
from app.engines.strategy_arena.eval_cache import _PrefixDateMap, _RollingStatsView, evolution_batch
from app.engines.strategy_arena.models import _compute_symbol_rolling_stats
from app.engines.strategy_arena.registry import ranked_scan
from app.engines.strategy_arena.signal_prices import decision_prices
from tests.test_evo_eval_cache import VOL, _extend
from tests.test_strategy_dna_v2 import DAYS, PREV, SYM, TD, market


def _run_builders(source, callback):
    versions = {sid: dict(version=dict(version_id=sid, version_tag="v2.0", params={}), picks=[], metrics={})
                for sid in (VOL, "trend_core_dip_v2")}
    upsert_track_proposals(None, source, versions, days=45, latest_td=TD, now=datetime(2026, 1, 1),
                           existing_open={}, feedback_ctx={}, builder=callback)


def test_callback_cannot_reuse_replaced_risk_row():
    b = market(VOL)
    risks = b.fundamental_risk_by_sym = Revisions()
    row = {"major_risk_flag": True}
    risks.record(SYM, PREV, row)
    result = []

    def build(bundle, strategy_id, **kwargs):
        if strategy_id == VOL:
            assert on_date(bundle, TD).fundamental_risk_by_sym[SYM]["major_risk_flag"] is True
            backup = row.copy()
            row["major_risk_flag"] = False
            risks[SYM] = backup
            risks.history[SYM][0] = PREV, backup
        else:
            result.extend(ranked_scan(bundle, TD, {VOL: {}}, {})[VOL])

    _run_builders(b, build)
    assert result == ranked_scan(b, TD, {VOL: {}}, {})[VOL] == []


def test_callback_replacing_observed_etf_value_with_boolean():
    b = market(VOL)
    for day in DAYS[-4:-1]:
        b.etf_flow_by_date[day] = [dict(super_sector_id="SUPER_FIN_PROP", est_net_inflow_yi=1.),
                                   dict(super_sector_id="B", est_net_inflow_yi=0.)]
    result = []

    def score(bundle):
        pick = ranked_scan(bundle, TD, {VOL: {}}, {PREV: {VOL: [.55]}})[VOL][0]
        return pick["score"], pick["grade"]

    def build(bundle, **kwargs):
        result.append(score(bundle))
        b.etf_flow_by_date[PREV][0]["est_net_inflow_yi"] = True

    _run_builders(b, build)
    assert score(b) == (0., "B")
    assert result == [(100., "S"), score(b)]


@pytest.mark.parametrize("depth", [3, 1])
def test_issued_rolling_window_survives_session_removal(depth):
    b = market(VOL)
    b.dates = DAYS[-depth:]
    b.date_to_idx = {day: i for i, day in enumerate(b.dates)}
    expected = _compute_symbol_rolling_stats(decision_prices(b, TD), SYM, depth - 1)
    view = decision_prices(evolution_batch(b, read_only=True), TD)
    first = _compute_symbol_rolling_stats(view, SYM, depth - 1)
    hot = _compute_symbol_rolling_stats(view, SYM, depth - 1)
    assert isinstance(first, _RollingStatsView) and first == hot == expected
    del b.bars_by_sym[SYM][TD], b.bars_by_date[TD]
    for stats in (first, hot):
        for result in (stats.copy(), deepcopy(stats), stats):
            assert result["trade_date"] == result["cur"]["trade_date"] == TD
            assert result["bar_depth"] == len(result["hist"]) == depth
            assert result == expected


@pytest.mark.parametrize("kind", ["stats", "prefix"])
def test_nested_mutables_in_copies_are_detached(kind):
    b = market(VOL)
    extra = {"tags": [{"labels": ["old"], "codes": {1}}]}
    b.bars_by_sym[SYM][TD]["extra"] = deepcopy(extra)
    _extend(b)
    expected = decision_prices(b, TD).bars_by_sym[SYM]
    bundle = decision_prices(evolution_batch(b, read_only=True), TD)
    prefix = bundle.bars_by_sym[SYM]
    assert isinstance(prefix, _PrefixDateMap)
    obj = prefix if kind == "prefix" else _compute_symbol_rolling_stats(bundle, SYM, b.date_to_idx[TD])
    key = TD if kind == "prefix" else "cur"
    del b.bars_by_sym[SYM][TD], b.bars_by_date[TD]
    for copied in (deepcopy(obj), obj.copy()):
        assert type(copied) is dict
        tags = copied[key]["extra"]["tags"]
        tags[0]["labels"].append("new")
        tags[0]["codes"].add(2)
        tags[0]["other"] = 3
        assert obj[key]["extra"] == expected[TD]["extra"] == extra
        assert prefix == expected


def test_prefix_retains_borrowed_date_index():
    b = market(VOL)
    prefix = _PrefixDateMap(b.bars_by_sym[SYM], TD)
    del b.bars_by_sym[SYM][TD], b.bars_by_date[TD]
    for result in (prefix.copy(), deepcopy(prefix), prefix):
        assert TD in result and result[TD]["trade_date"] == TD


def test_scale_snapshots_detach_mutable_parameters():
    p = {"max_pct": 3., "blocked_stages": ["ice"]}
    limits = daily_limits(p)
    old = limits("300001.SZ")
    p["blocked_stages"].append("ebb")
    assert old["blocked_stages"] == ["ice"]
    for sym in (SYM, "300001.SZ"):
        view = limits(sym)
        assert view["blocked_stages"] == ["ice", "ebb"]
        view["blocked_stages"].append("bad")
        view.copy()["blocked_stages"].append("bad")
        scale_params_for_symbol(p, sym)["blocked_stages"].append("bad")
        assert p["blocked_stages"] == ["ice", "ebb"]
        assert limits(sym)["blocked_stages"] == ["ice", "ebb"]
