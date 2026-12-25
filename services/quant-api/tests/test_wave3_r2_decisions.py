"""Cutoffs applied at the signal, independent of later quotes and publications."""

from copy import deepcopy
from datetime import datetime

import pytest

from app.domains.market import sessions
from app.domains.market.regime_router import INDICES, emotion_percentile, route
from app.domains.strategy import live_intraday_service as live
from app.domains.strategy.bundle_loader import apply_dynamic_qfq_to_bars
from app.domains.strategy.query_service import get_strategy_arena_payload
from app.engines.strategy_arena import STRATEGY_BY_ID, backtest_strategy_params
from app.engines.strategy_arena.global_portfolio import simulate_global_portfolio
from app.engines.strategy_arena.models import _compute_symbol_rolling_stats
from app.engines.strategy_arena.registry import ranked_scan
from app.engines.strategy_arena.scoring import Samples, score_day
from app.infra.snapshot_cache import clear_snapshot_caches
from tests.test_score_regime import market as empty_market
from tests.test_strategy_dna_v2 import DAYS, PREV, SYM, TD, market
from tests.test_strategy_tracking import db as db

VOL = "vol_breakout"


def copies(n):
    b = market(VOL)
    for i in range(2, n + 1):
        sym = f"6000{i:02d}.SH"
        b.industry_map[sym] = b.industry_map[SYM]
        b.bars_by_sym[sym] = {}
        for day, bar in b.bars_by_sym[SYM].items():
            other = dict(bar, symbol=sym)
            b.bars_by_sym[sym][day] = other
            b.bars_by_date[day].append(other)
    b.capital_flow_by_date.clear()
    b.valuation_by_date.clear()
    b.symbol_sectors_by_date.clear()
    return b


def test_p0_1_no_post_close_reports_in_live_or_close(monkeypatch):
    b = copies(4)
    symbols = list(b.bars_by_sym)
    target = symbols[-1]
    for day in DAYS[-6:]:
        b.etf_flow_by_date[day] = [dict(super_sector_id=code, est_net_inflow_yi=idx)
                                   for idx, code in enumerate(("SUPER_FIN_PROP", "X"))]
    b.symbol_sectors_by_date[TD] = {target: [dict(level="SUPER", sector_code="SUPER_FIN_PROP")]}
    monkeypatch.setattr(live, "_fetch_live_limit_pool_cached", lambda *a, **kw: dict(trade_date=TD, limits={}))
    monkeypatch.setattr(live, "_fetch_live_daily_cached", lambda *a, **kw: {s: b.bars_by_sym[s][TD] for s in symbols})
    cfg = live.Settings(_env_file=None)
    monkeypatch.setattr(live.Settings, "has_meoz_api_key", lambda self: True)

    def run():
        intraday, meta, _ = live.overlay_live_intraday_data(
            b, settings=cfg, force_refresh=True, now_cn=datetime.fromisoformat(TD+"T14:40:00+08:00"),
        )
        assert meta["is_live"]
        results = []
        for source in (intraday, b):
            picks = ranked_scan(source, TD, {VOL: {}}, {})[VOL]
            assert len(picks) == 4
            rows = [dict(p, strategy_id=VOL, trade_date=TD) for p in picks]
            state = {TD: dict(gross_cap=1, track_weights={"short_term": 1})}
            curve = simulate_global_portfolio(b, [TD], rows, state, shadow=True)["equity_curve"]
            assert len(curve[0]["holdings"]) == 2
            results.append(([(p["symbol"], p["score"], p["grade"], p["factors"]["s_raw"]) for p in picks], curve))
        return results

    before = run()
    b.seat_profiles_by_date[TD] = {target: {"high_inst_net_yi": .6}}
    b.etf_flow_by_date[TD][0]["est_net_inflow_yi"] = 100
    assert run() == before
    b.seat_profiles_by_date[PREV] = {target: {"high_inst_net_yi": .6}}
    assert run() != before

    # An explicitly after-hours order must not consume a closing slot on its signal date.
    state = {d: dict(gross_cap=1, track_weights={"short_term": 1}) for d in (PREV, TD)}
    order = dict(symbol=target, strategy_id=VOL, trade_date=PREV, score=80,
                 factors=dict(published_through=PREV, entry_mode="CLOSE"))
    curve = simulate_global_portfolio(b, [PREV, TD], [order], state, shadow=True)["equity_curve"]
    assert [p["holdings"] for p in curve] == [[], [target]]


def test_p0_2_auction_intraday_and_close_use_separate_market_readings(db, monkeypatch):
    days = [f"2026-11-{i:02d}" for i in range(1, 26)]
    day = days[-1]
    db.executemany("INSERT INTO screener_daily_snapshot VALUES (?, '600001.SH','样本',10,10,10,10,10,0,100,2,1)",
                   [(d,) for d in days])
    db.executemany("INSERT INTO index_benchmark_daily(trade_date,symbol,close) VALUES (?,?,?)",
                   [(d, s, 95 if d == day else 100) for d in days for s in INDICES])
    db.executemany("INSERT INTO market_emotion_daily(trade_date,zt_cnt,emotion_stage,emotion_score) VALUES (?,?,?,?)",
                   [(d, 1, "ice", 20) if d == day else (d, 20, "start", 55) for d in days])
    monkeypatch.setattr(live.Settings, "has_meoz_api_key", lambda self: False)

    def read(sid, at):
        now = datetime.fromisoformat(day+"T"+at+":00+08:00")
        monkeypatch.setattr(sessions, "now_cn", lambda: now)
        payload = get_strategy_arena_payload(db, sid, trade_date=day)
        return payload["market_regime"], payload["emotion"]["stage_key"]

    early = read("auction_hunter", "09:25")
    midday = read(VOL, "14:40")
    closing = read(VOL, "15:30")
    assert early[0]["gross_cap"] == midday[0]["gross_cap"] == .5
    assert early[1] == midday[1] == "start" and closing[1] == "ice"
    assert closing[0]["gross_cap"] < .5
    clear_snapshot_caches()
    db.execute("UPDATE index_benchmark_daily SET close=105 WHERE trade_date=?", [day])
    db.execute("UPDATE market_emotion_daily SET zt_cnt=45,emotion_stage='climax' WHERE trade_date=?", [day])
    assert read(VOL, "15:30")[0]["gross_cap"] > .5
    assert read(VOL, "14:40") == midday
    assert read("auction_hunter", "09:25") == early


def test_p0_3_later_split_cannot_repaint_ma_or_ranked_signal():
    b = market(VOL)
    for day, close in zip(DAYS[-5:], [10.53, 10.53, 10.54, 10, 10.40], strict=True):
        bar = b.bars_by_sym[SYM][day]
        bar["close"] = close
        if day != TD:
            bar.update(high=close+.1, low=close-.1, open=close)
    for i, day in enumerate(DAYS[1:], 1):
        b.bars_by_sym[SYM][day]["prev_close"] = b.bars_by_sym[SYM][DAYS[i-1]]["close"]

    def observe(source):
        apply_dynamic_qfq_to_bars(source.bars_by_sym, source.dates)
        stats = _compute_symbol_rolling_stats(source, SYM, source.date_to_idx[TD])
        picks = ranked_scan(source, TD, {VOL: {}}, {})[VOL]
        return stats["cur"]["close"], stats["ma5"], picks

    expected = observe(deepcopy(b))
    assert expected[:2] == (10.4, 10.4) and len(expected[2]) == 1
    for d, prev, close in [("2026-11-20", 10.4, 10.7), ("2026-11-23", 10.5, 10.6)]:
        b.date_to_idx[d] = len(b.dates)
        b.dates.append(d)
        row = dict(symbol=SYM, trade_date=d, close=close, prev_close=prev, open=prev, low=prev, high=close,
                   vol=100, amount_yi=2, pct_chg=(close/prev-1)*100)
        b.bars_by_sym[SYM][d] = row
        b.bars_by_date[d] = [row]
    assert observe(b) == expected
    auction = market("r08_weak_to_strong")
    expected_open, = ranked_scan(auction, TD, {"r08_weak_to_strong": {}}, {})["r08_weak_to_strong"]
    auction.dates = b.dates
    auction.date_to_idx = b.date_to_idx
    for d in b.dates[-2:]:
        auction.bars_by_sym[SYM][d] = deepcopy(b.bars_by_sym[SYM][d])
    apply_dynamic_qfq_to_bars(auction.bars_by_sym, auction.dates)
    actual_open, = ranked_scan(auction, TD, {"r08_weak_to_strong": {}}, {})["r08_weak_to_strong"]
    assert actual_open == expected_open
    assert b.bars_by_sym[SYM][TD]["close"] == pytest.approx(10.4*10.5/10.7)


def test_p1_1_previous_25_sessions_same_strategy_and_clock_only():
    b = empty_market()

    def rank(history):
        rows = {VOL: [dict(symbol=f"60000{i}.SH", score=90) for i in range(4)]}
        score_day(b, "030", rows, history)
        return [p["score"] for p in rows[VOL]]

    ignored = {"004": {VOL: [1.]}, "029": {"auction_hunter": [1.], "trend_core_dip_v2": [1.],
                                           "hotmoney_resonance": [1.]}, "031": {VOL: [1.]}}
    assert rank({**ignored, "005": {"first_board": [.4]*4}}) == [50.]*4
    assert rank({**ignored, "005": {VOL: Samples([.4]*4, "NEXT_OPEN")}}) == [50.]*4
    assert rank({**ignored, "005": {VOL: Samples([.4]*4, "CLOSE")}}) == [80.]*4
    assert rank({"029": {VOL: [.4]*4}}) == [80.]*4
    assert rank(deepcopy(ignored)) == [50.]*4


def test_p1_2_prior_sixty_emotion_sessions_exclude_today():
    days = [f"{i:03d}" for i in range(62)]
    values = {d: dict(zt_cnt=i) for i, d in enumerate(days)}
    assert emotion_percentile(list(values.values())[:61]) == 1.
    values[days[0]]["zt_cnt"] = 999
    assert route(days, values, {}, days[-1])["emotion_percentile"] == 1.
    values[days[1]]["zt_cnt"] = 999
    assert route(days, values, {}, days[-1])["emotion_percentile"] == pytest.approx(59/60)
    assert emotion_percentile([{"zt_cnt": 1}]) == .5


def test_p1_5_tied_cutoffs_are_independent_of_input_order():
    b = copies(13)

    def selected():
        return [p["symbol"] for p in ranked_scan(b, TD, {VOL: {}}, {})[VOL][:12]]

    first = selected()
    b.bars_by_date[TD].reverse()
    assert selected() == first == sorted(b.bars_by_sym)[:12]


def test_p1_6_backtest_uses_frozen_pre_window_history_without_mutating_it():
    b = market(VOL)
    b.evaluation_days = 1
    b.score_history = {PREV: {VOL: [.4]*15}, TD: {VOL: [.99]}}
    frozen = deepcopy(b.score_history)
    version = {"params": STRATEGY_BY_ID[VOL]["default_params"]}
    ordinary, = ranked_scan(b, TD, {VOL: version}, deepcopy(frozen))[VOL]
    replay, _ = backtest_strategy_params(b, VOL, version["params"])
    assert b.score_history == frozen
    assert replay[0]["score"] == ordinary["score"] > 90
    assert replay[0]["grade"] == ordinary["grade"] == "S"


def test_p1_6_evolution_rebuilds_each_mutations_history(monkeypatch):
    from app.engines.strategy_arena import backtest, evolution

    b = market(VOL)
    b.evaluation_days = 38
    params = dict(STRATEGY_BY_ID[VOL]["default_params"], blocked_stages=[])
    for day in DAYS[6::3]:
        b.bars_by_sym[SYM][day].update(b.bars_by_sym[SYM][TD], trade_date=day, vol=200)
        b.emotion_by_date[day] = {"emotion_stage": "ebb"}
    frozen = {DAYS[9]: {VOL: [.99]*30}}
    b.score_history = deepcopy(frozen)
    rows, metrics = backtest_strategy_params(b, VOL, params)
    assert sum(p.get("next_close_pct") is not None for p in rows) >= evolution.MIN_TOTAL_VERIFIED_SAMPLES
    variants = [("可入", params, []), ("禁入", dict(params, blocked_stages=["ebb"]), [])]
    monkeypatch.setattr(evolution, "generate_bounded_mutations", lambda *args: variants)
    monkeypatch.setattr(evolution, "build_feedback_driven_mutations", lambda *args: [])
    original = backtest.evaluate_strategy_on_date
    observations = []

    def observe(bundle, sid, rules, day, **kwargs):
        result = original(bundle, sid, rules, day, **kwargs)
        if day == DAYS[9]:
            observations.append((rules["blocked_stages"], len(result)))
        return result

    monkeypatch.setattr(backtest, "evaluate_strategy_on_date", observe)
    evolution.build_attribution_and_proposal(b, VOL, VOL+"@v2.0", "v2.0", params, rows, metrics)
    assert observations == [([], 1), (["ebb"], 0)]
    assert b.score_history == frozen


def test_p1_7_open_objects_keep_indexes_on_named_and_nested_fields():
    from scripts.export_openapi import _schema_to_ts

    empty = {"type": "object", "additionalProperties": True}
    open_row = {**empty, "properties": {"value": {"type": "number"}}}
    nested = {"type": "object", "additionalProperties": open_row}
    assert _schema_to_ts(empty, 0) == "Record<string, unknown>"
    rendered = _schema_to_ts(nested, 0)
    assert rendered.startswith("Record<string, {")
    assert "[key: string]: unknown;" in rendered and "value?: number;" in rendered
