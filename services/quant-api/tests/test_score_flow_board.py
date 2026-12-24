"""The same weak cash-flow ratio on different trading boards."""

from types import SimpleNamespace

from app.engines.strategy_arena.models import MarketHistoryBundle
from app.engines.strategy_arena.selection import daily_evidence


def test_twenty_and_thirty_percent_board_can_reach_the_soft_rank():
    day = "2026-12-23"
    symbols = ("300001.SZ", "688001.SH", "920001.BJ", "600001.SH")
    bar = dict(close=10, high=10.1, low=9.9, amount_yi=10)
    b = MarketHistoryBundle([day], {day: 0}, {}, {}, {}, {}, {}, {}, {})
    b.capital_flow_by_date[day] = {s: dict(main_net_yi=.1, source_flags="kp") for s in symbols}
    ctx = SimpleNamespace(bundle=b, date_idx=0, trade_date=day, dna_cache={})
    for s in symbols[:-1]:
        evidence = daily_evidence(ctx, s, bar, {"min_mf_ratio": .02})
        assert evidence is not None and evidence["mf_ratio"] == .01
    assert daily_evidence(ctx, symbols[-1], bar, {"min_mf_ratio": .02}) is None
