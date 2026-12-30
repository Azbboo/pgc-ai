"""The canonical bytes below come from an isolated b9590f29 export."""

import json
from hashlib import sha256

from test_strategy_dna_v2 import DAYS, SEALED, SYM, TD, market, picks

from app.engines.strategy_arena import STRATEGY_BY_ID
from app.engines.strategy_arena.backtest import backtest_strategy_params
from app.engines.strategy_arena.global_portfolio import simulate_global_portfolio
from app.engines.strategy_arena.registry import ranked_scan
from app.engines.strategy_arena.scoring import risk_track

SIX = (
    "first_board",
    "r08_weak_to_strong",
    "trend_core_dip_v2",
    "consumer_dividend_rotation",
    "vol_breakout",
    "inst_vcp_breakout",
)
BASE_BYTES = "5ee9bcb21d92bf1ae56ca864e2fb5437d194e2ff3039a1dd0424f3b72ac5eda6"


def snapshots(order):
    versions = {s: dict(params=STRATEGY_BY_ID[s]["default_params"].copy()) for s in order}
    result = {}
    for sid in order:
        b = market(sid)
        if sid == "first_board":
            b.industry_map["同行"] = "银行"
            b.limits_by_date[TD] = {
                SYM: dict(
                    SEALED,
                    name="测试股份",
                    amount_yi=10.0,
                    fd_amount_yi=2.0,
                    first_time="09:45",
                    open_times=0,
                ),
                "同行": dict(SEALED, limit_times=2),
            }
        for peer in b.bars_by_date[TD][1:]:
            peer.update(
                open=10.0, high=10.0, low=10.0, vol=1, prev_close=10.0, name=peer["symbol"], amount_yi=0.0
            )
        b.evaluation_days = 2
        single = picks(b, sid)
        scan = ranked_scan(b, TD, versions, {})
        rows, metrics = backtest_strategy_params(b, sid, versions[sid]["params"])
        assert single and scan[sid] and rows, sid
        regimes = {d: dict(track_weights={risk_track(s): 1.0 for s in order}, gross_cap=1.0) for d in DAYS}
        books = {
            name: simulate_global_portfolio(
                b, DAYS[-2:], [dict(r, strategy_id=sid) for r in rows], regimes, shadow=shadow
            )
            for name, shadow in (("active_4", False), ("shadow_core6", True))
        }
        result[sid] = dict(single=single, scan=scan, backtest=[rows, metrics], **books)
    return json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()


def test_frozen_strategies_do_not_depend_on_auction_version(monkeypatch):
    expected = snapshots(SIX)
    assert sha256(expected).hexdigest() == BASE_BYTES
    for version in ("v5", None, "v6"):
        if version is None:
            monkeypatch.delenv("AUCTION_SCORER_VERSION", raising=False)
        else:
            monkeypatch.setenv("AUCTION_SCORER_VERSION", version)
        for order in (SIX, SIX[::-1]):
            assert snapshots(order) == expected
