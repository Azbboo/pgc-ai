"""Observable sector, seal and capital evidence at the entry close."""

import pytest

from app.domains.strategy.repository import ensure_default_strategy_versions
from app.engines.strategy_arena import compute_pick_outcome
from app.engines.strategy_arena.observed import main_flow
from app.engines.strategy_arena.upgrades import LEGACY_V2_PARAMS
from tests.test_strategy_dna_v2 import PREV, SEALED, SYM, TD, market, picks
from tests.test_strategy_tracking import db as db


def test_fresh_catalog_lineage(db):
    versions = {r["version_id"]: r for r in ensure_default_strategy_versions(db)}
    for sid, active_tag in (("first_board", "v2.2"), ("consumer_dividend_rotation", "v2.1")):
        current = versions[f"{sid}@{active_tag}"]
        previous = versions[sid + "@v2.0"]
        assert current["status"] == "ACTIVE" and current["parent_version_id"] == previous["version_id"]
        assert previous["status"] == "ARCHIVED" and previous["parent_version_id"] == sid + "@v1.0"
        assert previous["params"] == LEGACY_V2_PARAMS[sid]
    assert previous["params"]["min_mf_ratio"] == 0.02 and previous["params"]["min_rs_1d"] == 0.8


@pytest.mark.parametrize(
    "op,low,breaks,status",
    [
        (11, 11, 0, "UNBUYABLE"),
        (11, 10.4, 1, "UNBUYABLE"),
        (10.3, 10, 0, "UNBUYABLE"),
        (10.3, 10, 1, "COMPLETE"),
    ],
)
def test_close_entry_with_adjustment(op, low, breaks, status):
    b = market()
    b.limits_by_date[PREV] = {SYM: {**SEALED, "open_times": breaks}}
    b.bars_by_sym[SYM][PREV].update(
        open=op * 0.5, low=low * 0.5, high=5.5, close=5.5, prev_close=5, qfq_ratio=0.5, pct_chg=10
    )
    out = compute_pick_outcome(b, SYM, PREV, 5.5, strategy_id="first_board")
    assert out["outcome_status"] == status


@pytest.mark.parametrize("industry", [None, "A股"])
def test_first_board_no_assistance_from_unknown_industries(industry):
    b = market()
    b.industry_map.clear()
    b.capital_flow_by_date.clear()
    b.symbol_sectors_by_date.clear()
    if industry:
        b.industry_map[SYM] = industry
    b.limits_by_date[TD] = {
        SYM: {**SEALED, "name": "测试股份", "amount_yi": 10.0, "fd_amount_yi": 2.0, "first_time": "09:45"},
        "同行": {**SEALED, "limit_times": 2},
    }
    (pick,) = picks(b, "first_board")
    assert pick["sector_zt_count"] is None and pick["quadrant"]["y"] == 0
    b.industry_map[SYM] = "银行"
    assert not picks(b, "first_board")
    b.industry_map["同行"] = "银行"
    (assisted,) = picks(b, "first_board")
    assert assisted["score"] == pick["score"] + 6


@pytest.mark.parametrize("flags", ["margin", "nb", "margin,nb"])
def test_missing_flow_does_not_invent_a_zero_or_block_defensive_rotation(flags):
    sid = "consumer_dividend_rotation"
    b = market(sid)
    flows = b.capital_flow_by_date[TD]
    flows[SYM] = {"source_flags": flags, "main_net_yi": 0}
    assert main_flow(flows[SYM], 10) is None
    assert picks(b, sid, min_mf_ratio=0.02)
    flows["同行"] = {"source_flags": "kp,nb", "main_net_yi": 0.3}
    assert picks(b, sid) and not picks(b, sid, min_mf_ratio=0.02)
    for source in ("l2,margin", "kp", ""):
        flows[SYM].update(source_flags=source, main_net_yi=-0.01)
        assert not picks(b, sid)
        flows[SYM]["main_net_yi"] = 0
        assert picks(b, sid)


@pytest.mark.parametrize("kind,status,bonus", [
    ("absent", "UNBUYABLE", None), ("missing", "UNBUYABLE", 0), (None, "UNBUYABLE", 0),
    (0, "UNBUYABLE", 6), (1, "COMPLETE", 1),
])
def test_sealed_close_requires_reopening_evidence_but_only_confirmed_zero_earns_bonus(kind, status, bonus):
    b = market()
    b.industry_map.clear()
    b.capital_flow_by_date.clear()
    b.symbol_sectors_by_date.clear()
    lp = dict(SEALED, name="测试股份", amount_yi=10, fd_amount_yi=2, first_time="09:45")
    lp.pop("open_times", None)
    b.limits_by_date[TD] = {SYM: lp}
    neutral, = picks(b, "first_board")
    if kind != "missing":
        lp["open_times"] = kind
    if kind == "absent":
        b.limits_by_date[TD] = {}
    b.limits_by_date[PREV] = b.limits_by_date[TD]
    b.bars_by_sym[SYM][PREV].update(open=10.3, high=11, low=10, close=11, prev_close=10, pct_chg=10)
    assert compute_pick_outcome(b, SYM, PREV, 11, strategy_id="first_board")["outcome_status"] == status
    b.bars_by_sym[SYM][PREV].update(open=10, high=10, low=10, close=10, pct_chg=0)
    b.limits_by_date[PREV] = {}
    found = picks(b, "first_board")
    if bonus is None:
        assert not found
    else:
        assert found[0]["score"] == neutral["score"] + bonus
        assert bool(picks(b, "first_board", zero_break_only=True)) == (kind == 0)
