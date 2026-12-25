"""Regression boundaries for dated sector coverage, auction parameters and daily structures."""


from app.domains.auction.active_params import filter_auction_candidates_by_params
from app.engines.call_auction import eval_r03_leader_relay_auction
from app.engines.strategy_arena import (
    LEGACY_V1_PARAMS,
    STRATEGY_BY_ID,
    evaluate_strategy_on_date,
    get_strategy_guide,
)
from app.engines.strategy_arena import evaluators_structure as structure
from app.engines.strategy_arena.chan_structure import evaluate_chan_buy_signal
from app.engines.strategy_arena.upgrades import LEGACY_V2_PARAMS
from tests.test_chan_structure_causal import candles
from tests.test_strategy_dna_v2 import BEFORE, DAYS, PREV, SEALED, SYM, TD, market, picks
from tests.test_structure_strategies_v3 import BREAK, CHAN, RED, RELAY, platform

HUNTER = "auction_hunter"
DIP = "mainline_leader_dip"


def test_four_core_strategies_and_two_live_observations():
    active = {sid for sid, spec in STRATEGY_BY_ID.items() if not spec.get("is_observation_demoted")}
    assert active == {"trend_core_dip_v2", "consumer_dividend_rotation", "first_board", "r08_weak_to_strong"}
    live = {sid for sid, spec in STRATEGY_BY_ID.items() if not spec["is_retired"]}
    assert live - active == {"vol_breakout", "inst_vcp_breakout"}
    for sid in live - active:
        assert get_strategy_guide(sid)["category"] == "observation"


def test_hunter_replay_uses_dated_coverage_and_independent_dna():
    b = market(HUNTER)
    assert picks(b, HUNTER)
    assert STRATEGY_BY_ID[HUNTER]["default_params"]["min_prev_sector_zt"] == 2
    b.symbol_themes_by_date[PREV] = {SYM: [("T1", "主线")]}
    assert not picks(b, HUNTER, min_sector_score=100)
    for sym in ("同行甲", "同行乙"):
        b.industry_map[sym] = "银行"
        b.limits_by_date.setdefault(PREV, {})[sym] = SEALED
    assert picks(b, HUNTER, min_sector_score=100)[0]["factors"]["prev_sector_zt"] == 2
    b.symbol_themes_by_date.clear()
    for d in DAYS[-10:-7]:
        b.bars_by_sym[SYM][d].update(pct_chg=-7)
    legacy = LEGACY_V1_PARAMS[HUNTER]
    assert evaluate_strategy_on_date(b, HUNTER, legacy, TD)
    assert "股性" not in get_strategy_guide(HUNTER, legacy)["entry_discipline"]
    assert not evaluate_strategy_on_date(b, HUNTER, dict(legacy, max_noodle_20d=1), TD)
    assert not picks(b, HUNTER)


def test_live_hunter_knows_missing_versus_weak_themes():
    item = dict(auc_amt_yi=.15, hunter_score=64, sector_score=10, prev_sector_zt=2)
    p = STRATEGY_BY_ID[HUNTER]["default_params"]

    def live(has_map, **changes):
        return filter_auction_candidates_by_params(
            HUNTER, [{**item, **changes}], p, emotion_stage="start", has_theme_map=has_map,
        )

    assert not live(None)
    assert live(True) and live(False, prev_sector_zt=0)
    assert not live(True, prev_sector_zt=1)
    assert live(True, prev_sector_zt=0, sector_score=14)
    for has_map in (True, False):
        assert not live(has_map, dna=dict(depth=5, scumbag_rate_20d=.21))
        assert not live(has_map, dna=dict(depth=5, noodle_cnt_20d=2))
        assert not live(has_map, auc_amt_yi=.149)
        assert not live(has_map, hunter_score=63)


def relay(params=None, *, stage="start", pct=3., ret=0., bid=0.):
    row = dict(symbol=SYM, auc_pct_chg=pct, auc_amt=1e8, auc_to_pre_vol_pct=5, open_bid_pct=bid)
    prev = dict(prev_boards=3, prev_amount_yi=10, ret_10d=ret)
    return eval_r03_leader_relay_auction(
        [row], sector_result={}, fd_map={}, prev_ctx={SYM: prev}, valuation_map={},
        emotion_stage=stage, params=params,
    )


def test_relay_default_and_explicit_filters_match():
    p = STRATEGY_BY_ID[RELAY]["default_params"]
    for kwargs in (dict(pct=.99), dict(pct=4.51), dict(stage="diverge"), dict(bid=-.5)):
        assert relay(**kwargs) == relay(p, **kwargs) == []
    assert relay() == relay(p) and relay()
    assert relay(LEGACY_V2_PARAMS[RELAY], pct=5, stage="diverge")


def test_relay_override_open_return_and_guide():
    p = dict(STRATEGY_BY_ID[RELAY]["default_params"], min_open_pct=2.5, max_open_pct=5.5, max_ret_10d=83)
    assert not relay(p, pct=2.49)
    assert relay(p, pct=2.5, ret=82) and relay(p, pct=5.5, ret=82)
    assert not relay(p, pct=5.51) and not relay(p, pct=3, ret=83)
    text = get_strategy_guide(RELAY, p)["best_stage_note"]
    assert all(word in text for word in ("2.5%", "5.5%", "83%"))


def test_relay_stage_veto_can_be_cleared_for_raw_scan():
    spec = STRATEGY_BY_ID[RELAY]
    p = spec["default_params"]
    for stage in ("ice", "climax", "ebb", "diverge"):
        assert not relay(p, stage=stage)
        assert relay(dict(p, blocked_stages=[]), stage=stage)
        b = market(RELAY)
        b.emotion_by_date[PREV]["emotion_stage"] = stage
        assert picks(b, RELAY, blocked_stages=[])
    assert set(spec["best_stages"]) == {"start", "ferment"}
    assert set(p["blocked_stages"]) == {"ice", "climax", "ebb", "diverge"}


def test_missing_leadership_sources_do_not_replace_price_volume_checks():
    b = market(DIP)
    b.industry_map.clear()
    b.symbol_sectors_by_date.clear()
    b.sector_universe_by_date.clear()
    b.symbol_sectors_by_date["2099-01-01"] = {SYM: [{"sector_code": "未来行业"}]}
    assert picks(b, DIP)[0]["factors"]["sector_meta_available"] is False
    b.bars_by_sym[SYM][TD]["vol"] = 110
    assert not picks(b, DIP)
    b.bars_by_sym[SYM][TD]["vol"] = 90
    b.industry_map[SYM] = "银行"
    b.limits_by_date[TD] = {}
    for sym in ("同行甲", "同行乙"):
        b.industry_map[sym] = "银行"
        b.limits_by_date[TD][sym] = SEALED
        if len(b.limits_by_date[TD]) == 1:
            assert not picks(b, DIP)
    assert picks(b, DIP)[0]["factors"]["sector_meta_available"] is True


def test_first_board_always_needs_liquidity_only_requires_known_assists():
    b = market(HUNTER)
    b.limits_by_date[BEFORE] = {SYM: SEALED}
    b.bars_by_sym[SYM][PREV]["amount_yi"] = 3.99
    assert not picks(b, RED)
    b.bars_by_sym[SYM][PREV]["amount_yi"] = 4.
    assert picks(b, RED)
    b.industry_map.update({"同业甲": "银行", "同业乙": "银行"})
    b.limits_by_date[PREV] = {"同业甲": SEALED}
    assert not picks(b, RED)
    b.limits_by_date[PREV]["同业乙"] = SEALED
    assert picks(b, RED)


def test_platform_width_defaults_to_twenty_and_accepts_overrides():
    bars = platform()
    bars[0]["low"] = 8.
    assert not structure.breakout_pullback(bars)
    assert structure.breakout_pullback(bars, max_box_ratio=1.25)
    b = market()
    b.dates = DAYS[-len(bars):]
    b.date_to_idx = {d: i for i, d in enumerate(b.dates)}
    for d, row in zip(b.dates, bars, strict=True):
        b.bars_by_sym[SYM][d].update(row)
    assert not picks(b, BREAK)
    assert picks(b, BREAK, max_box_amp_pct=25)
    assert STRATEGY_BY_ID[BREAK]["default_params"]["max_box_amp_pct"] == 20
    guide = get_strategy_guide(BREAK, {"max_box_amp_pct": 23})
    assert any("振幅" in r["label"] and "23%" in r["value"] for r in guide["thresholds"])


def test_third_buy_must_return_within_eight_percent_of_pivot():
    limit = 13.1 * 1.08 + .2
    assert evaluate_chan_buy_signal(candles((14, 10, 13, 11, 17, limit)))["buy_type"] == "buy3"
    assert not evaluate_chan_buy_signal(candles((14, 10, 13, 11, 17, limit + .01)))


def test_chan_must_hold_within_one_percent_of_twenty_day_average(monkeypatch):
    b = market()
    monkeypatch.setattr(structure, "evaluate_chan_buy_signal", lambda bars: dict(
        signal_type="buy2", support_price=9, shrink_ratio_pct=35, summary_cn="背驰二买",
    ))
    stats = dict(ma5=10, ma10=10.2, ma20=10.4 / .99)
    monkeypatch.setattr(structure, "_compute_symbol_rolling_stats", lambda *args: stats)
    assert picks(b, CHAN)
    stats["ma20"] += .01
    assert not picks(b, CHAN)


def test_hunter_live_context_includes_non_leader_dna_and_no_future_assists(monkeypatch):
    from app.config import DEFAULT_SCHEMA_PATH
    from app.domains.auction import sector_members_helper as live
    from app.storage.duckdb_client import DuckDBClient

    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    monkeypatch.setattr(live, "prior_session", lambda d: DAYS[DAYS.index(d) - 1])
    try:
        db.executemany(
            """INSERT INTO screener_daily_snapshot VALUES (?,?,'测试股份',10,10.1,9.2,10,10,?,100,10,1)""",
            [(d, SYM, -7 if d in DAYS[-8:-6] else 0) for d in DAYS[:-1]],
        )
        db.executemany(
            "INSERT INTO stock_directory(symbol,code,name,industry,updated_at) VALUES (?,?,'样本','未来行业','2099-01-01')",
            [(s, s[:6]) for s in (SYM, "600002.SH", "600003.SH")],
        )
        db.executemany(
            "INSERT INTO limit_pool_history(trade_date,symbol,name) VALUES (?,?,'同行')",
            [(PREV, s) for s in ("600002.SH", "600003.SH")],
        )
        _, context = live.load_prev_context_map(db, TD)
        assert context[SYM]["dna"]["noodle_cnt_20d"] == 2
        assert context[SYM]["prev_sector_zt"] == 0
        db.execute("UPDATE stock_directory SET updated_at = '2026-09-01'")
        assert live.load_prev_context_map(db, TD)[1][SYM]["prev_sector_zt"] == 2
    finally:
        db.close()
