"""Eight R4 adversarial cases exercise the same public entry points on both snapshots."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.domains.market import sessions
from app.domains.sector import radar_service as radar
from app.domains.strategy import intraday_timeline_query as timeline
from app.domains.strategy import live_intraday_service as live
from app.domains.strategy import query_service
from app.domains.strategy.bundle_loader import load_adr007_bundle_extras
from app.engines.strategy_arena import (
    get_exit_profile,
    simulate_dual_track_metrics,
    simulate_trade_exit_on_bundle,
)
from app.engines.strategy_arena.evaluators_trend import _etf_inflow_for_super
from app.engines.strategy_arena.registry import ranked_scan
from app.engines.unified_selection.engine import evaluate_unified_batch, evaluate_unified_stock
from app.engines.unified_selection.scorer import compute_layer2_objective
from tests.test_intraday_timeline import DAY, SEALED, SID, A, bar, cn, tick
from tests.test_strategy_dna_v2 import PREV, SYM, TD, market
from tests.test_strategy_tracking import db as db
from tests.test_wave3_r3_boundaries import mock_feed, tape


def test_p0_1_start_uses_shared_temperature_and_legacy_alias():
    b, picks = tape()
    b.bars_by_sym[picks[0]["symbol"]]["02"].update(open=10.5, high=10.5, close=10.5)
    for reading in (dict(emotion_score=55), dict(sentiment_temp=55, emotion_score=0), {}, dict(emotion_score=0)):
        b.pulse_by_date["01"]["sentiment_temp"] = 55
        if reading == {"emotion_score": 55}:
            b.pulse_by_date["01"].pop("sentiment_temp")
        b.emotion_by_date["01"] = dict(emotion_stage="start", **reading)
        card = simulate_dual_track_metrics(b, picks[:1], strategy_id="first_board", max_daily_picks=1)
        first = card["equity_curve"][0]
        assert (first["stage_key"], first["temp"], first["pos_cap_pct"]) == ("start", 55, 50)
        assert card["portfolio_return_pct"] == 2.34


def test_p0_2_opening_prefix_survives_later_filtered_and_valid_close_orders():
    b, picks = tape()
    first = dict(picks[0], entry_mode="CLOSE", factors={"published_through": "01"})
    for d in b.dates[1:]:
        b.bars_by_sym[first["symbol"]][d].update(high=10.5, close=10.5)
    later = dict(picks[1], trade_date="04", entry_mode="CLOSE")

    def curve(rows):
        return simulate_dual_track_metrics(b, rows, strategy_id="first_board", max_daily_picks=1)["equity_curve"]

    original = curve([first])
    assert [x["raw_return_pct"] for x in original[:2]] == [2.42, 2.34]
    for extra in (dict(later, insufficient_history=True), dict(later, factors={"insufficient_history": True}),
                  later, dict(later, entry_mode="AUCTION_OPEN")):
        mixed = curve([extra, first])
        assert mixed[:2] == original[:2]
        if extra.get("insufficient_history") or extra["factors"].get("insufficient_history"):
            assert mixed == original
        else:
            assert mixed[-1]["picks_count"] == 1
    # Reverse the order of phases: a future opening cannot change an existing close.
    previous = dict(first, factors={})
    assert curve([previous])[:3] == curve([previous, dict(later, entry_mode="AUCTION_OPEN")])[:3]
    observed = dict(previous, factors={"insufficient_history": True}, outcome_status="COMPLETE",
                    exit_trade_date="02", split_trail_ret_pct=-7.78)
    card = simulate_dual_track_metrics(b, [observed], strategy_id="trend_core_dip_v2")
    assert (card["verified_picks"], card["avg_close_pct"]) == (1, -7.78)
    assert card["equity_curve"] == [] and card["portfolio_return_pct"] == card["unconstrained_return_pct"] == 0


CODE = "SUPER_PHARMA"


def sector_feed(monkeypatch):
    dates = [f"2026-12-{d}" for d in (14, 15, 16, 17, 18, 21)]
    symbols = [f"60000{i}.SH" for i in range(1, 6)]
    definition = {CODE: dict(sector_name="医药", members=set(symbols))}
    inp = dict(dates=dates, defs_by_level={"SUPER": definition},
               definitions={"SUPER": dict.fromkeys(dates, definition), "CONCEPT": {}, "INDUSTRY": {}},
               bars_by_date={day: [dict(symbol=s, name=s, amount_yi=3, pct_chg=2) for s in symbols] for day in dates},
               industries_by_date={}, limits_by_date={}, industry_map={}, capital_flow_by_date={},
               theme_flow_by_date={}, catalyst_counts_by_date={},
               etf_flow_by_date={day: [dict(super_sector_id=CODE, est_net_inflow_yi=.5)] for day in dates})
    monkeypatch.setattr(radar, "_load_sector_inputs_from_db", lambda *a, **kw: inp)
    return inp, dates[-1]


def test_p0_3_skipped_rebuild_never_certifies_legacy_sector_rows(db, monkeypatch):
    inp, end = sector_feed(monkeypatch)
    definitions = inp["definitions"].pop("SUPER")
    inp["definitions"]["SUPER"] = {}
    db.execute("""INSERT INTO sector_universe_daily
        (trade_date,level,sector_code,parent_sector_id,lifecycle_stage,resonance_score,etf_net_5d_yi)
        VALUES (?,'SUPER',?,?,'EMERGING',95,4)""", [end, CODE, CODE])
    db.execute("INSERT INTO sector_member_map VALUES (?,'SUPER',?,'医药','',?,'jx')", [end, CODE, SYM])

    def read():
        return load_adr007_bundle_extras(db, end, end)["sector_universe_by_date"].get(end, {})

    assert radar.refresh_sector_universe(db) == 0
    assert not read()
    v = evaluate_unified_batch(db, [dict(symbol=SYM, score=50)], trade_date=end, point_in_time=True)[SYM]
    assert v.layer2.sector_resonance_bonus == v.layer2.capital_etf_bonus == 0
    inp["definitions"]["SUPER"] = definitions
    assert radar.refresh_sector_universe(db) == len(inp["dates"])
    after = read()
    assert after[CODE]["parent_sector_id"] == CODE and after[CODE]["etf_net_5d_yi"] == 2.5
    inp["etf_flow_by_date"][end][0]["est_net_inflow_yi"] = -999
    radar.refresh_sector_universe(db)
    assert read() == after


def test_p0_4_arena_projection_never_loads_final_flows_or_constituent_quotes(db, monkeypatch):
    b = market(SID)
    monkeypatch.setattr(query_service, "_ensure_arena_ready", lambda *a: b)
    db.execute("INSERT INTO stock_capital_flow_daily (trade_date,symbol,main_net_yi) VALUES (?,?,0)", [TD, SYM])
    for day in (PREV, TD):
        db.execute("INSERT INTO sector_member_map VALUES (?,'SUPER',?,'医药','',?,'jx')", [day, CODE, SYM])

    def read(sid, sector=None):
        return query_service.get_strategy_arena_payload(
            db, sid, TD, refresh=True, sector_code=sector, sector_level="SUPER",
        )["items"]

    for at, sid in (("09:25", "r08_weak_to_strong"), ("14:40", SID), ("15:30", "r08_weak_to_strong")):
        mock_feed(monkeypatch, TD, at)
        monkeypatch.setattr(query_service, "_scan_all_strategies_cached",
                            lambda *a, sid=sid, **kw: {sid: [dict(symbol=SYM, score=50., factors={})]})
        grades = []
        for net in (0., .6):
            db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=?", [net])
            grades.append(read(sid)[0]["unified_grade"])
        assert grades == ["AVOID", "AVOID"]
    mock_feed(monkeypatch, TD, "14:40")
    monkeypatch.setattr(query_service, "_scan_all_strategies_cached", lambda *a, **kw: {})
    for price in (10.4, 10.2):
        monkeypatch.setattr(radar, "get_sector_constituents", lambda *a, price=price, **kw: dict(
            trade_date=TD, items=[dict(symbol=SYM, price=price, pct_chg=(price-10)*10, amount_yi=10)]))
        assert read(SID, CODE) == []
    monkeypatch.setattr(live, "_fetch_live_daily_cached", lambda *a, **kw: {SYM: b.bars_by_sym[SYM][TD]})
    assert read(SID, CODE)[0]["price"] == 10.4


def test_p0_5_timeline_cache_peeks_share_exact_cutoff(db, monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: cn("14:59:59"))
    monkeypatch.setattr(timeline, "load_timeline_state", lambda *a: tick("14:40", price=10.10))
    cache = {}
    monkeypatch.setattr(live, "get_redis_runtime", lambda cfg: SimpleNamespace(
        get_json=lambda key: cache["daily" if "daily" in key else "limits"]))
    for at, expected in (("15:00:01", (10.1, "ACTIVE")), ("14:59:59.100", (10.1, "ACTIVE")),
                         ("14:59:59", (11., "LIMIT_UP")), ("", (10.1, "ACTIVE"))):
        cache.update(daily={"observed_at": f"{DAY}T{at}", "bars": {A: bar(11)}},
                     limits={"fetched_at": at, "limits": {A: SEALED}})
        item = timeline.get_strategy_timeline_payload(db, SID, DAY)["items"][0]
        assert (item["latest_price"], item["status"]) == expected
        assert item["after_trigger_pct"] == (8.91 if expected[0] == 11 else 0)


def test_p0_6_pending_partial_fills_at_open_before_later_low():
    b, _ = tape()
    sym = "300001.SZ"
    b.bars_by_sym[sym] = {
        "01": dict(open=8.9, high=12., low=8.9, close=12., prev_close=10., vol=10),
        "02": dict(open=9.6, high=9.6, low=9.6, close=9.6, prev_close=12., vol=10),
        "03": dict(open=9.3, high=9.4, low=9., close=9.2, prev_close=9.6, vol=10),
    }
    # Earlier closes keep the trailing average below 9.60, leaving only the half-sale queued.
    prior = ["00a", "00b", "00c", "00d"]
    b.dates = prior + b.dates
    b.date_to_idx = {d: i for i, d in enumerate(b.dates)}
    b.bars_by_sym[sym].update({day: dict(close=8., vol=10) for day in prior})
    for low in (9., 8.1):
        b.bars_by_sym[sym]["03"]["low"] = low
        fills = []
        result = simulate_trade_exit_on_bundle(b, sym, "01", 8.9, get_exit_profile("trend_core_dip_v2"),
                                               entry_mode="AUCTION_OPEN", atr_14_pct=2., fills=fills)
        assert fills[0] == ("03", .5, 9.3)
        if low == 8.1:
            assert result["exit_reason"] == "BE_STOP"
            assert fills[1] == ("03", 1., pytest.approx(8.9 * 1.003))
            expected = ((9.3+8.9*1.003)/2 * .9985 / (8.9*1.0015)-1)*100
            assert result["net_ret_pct"] == round(expected, 2)


def test_p1_1_realtime_fetch_can_cross_a_second_but_never_the_close(monkeypatch):
    b = market(SID)
    monkeypatch.setattr(live.Settings, "has_meoz_api_key", lambda self: True)
    for start, finish, size in (("14:40:00.900", "14:40:01.100", 1), ("14:59:59.900", "15:00:00.100", 0)):
        now = datetime.fromisoformat(f"{TD}T{start}")
        completed = datetime.fromisoformat(f"{TD}T{finish}")
        current = [now]
        monkeypatch.setattr(live, "_cst_now", lambda current=current: current[0])

        def read_pool(*args, current=current, completed=completed, finish=finish, **kwargs):
            current[0] = completed
            return dict(trade_date=TD, limits={}, fetched_at=finish[:8])

        monkeypatch.setattr(live, "_fetch_live_limit_pool_cached", read_pool)
        snapshot = dict(observed_at=completed.isoformat(), bars={SYM: b.bars_by_sym[SYM][TD]})
        monkeypatch.setattr(live, "get_redis_runtime", lambda cfg, snap=snapshot: SimpleNamespace(get_json=lambda key: snap))
        updated, _, _ = live.overlay_live_intraday_data(b)
        assert len(ranked_scan(updated, TD, {SID: {}}, {})[SID]) == size
        fixed, _, _ = live.overlay_live_intraday_data(b, now_cn=now)
        assert not fixed.bars_by_date[TD]
        # A timely pool must not block a daily quote completing a moment later.
        monkeypatch.setattr(live, "_fetch_live_limit_pool_cached", lambda *a, start=start, **kw: dict(
            trade_date=TD, limits={}, fetched_at=start[:8]))
        current[0] = now

        def daily(key, current=current, completed=completed, snapshot=snapshot):
            current[0] = completed
            return snapshot

        monkeypatch.setattr(live, "get_redis_runtime", lambda cfg, daily=daily: SimpleNamespace(get_json=daily))
        updated, _, _ = live.overlay_live_intraday_data(b)
        assert len(updated.bars_by_date[TD]) == size
        fixed, _, _ = live.overlay_live_intraday_data(b, now_cn=now)
        assert not fixed.bars_by_date[TD]


def test_p1_2_incomplete_etf_coverage_remains_missing_through_unified_selection(db, monkeypatch):
    inp, end = sector_feed(monkeypatch)
    db.execute("INSERT INTO sector_member_map VALUES (?,'SUPER',?,'医药','',?,'jx')", [end, CODE, SYM])
    for value, expected, bonus in ((None, None, 0.), (.5, 2.5, 2.5), (None, None, 0.)):
        inp["etf_flow_by_date"][inp["dates"][2]][0]["est_net_inflow_yi"] = value
        assert radar.refresh_sector_universe(db) == 6
        row = load_adr007_bundle_extras(db, end, end)["sector_universe_by_date"][end][CODE]
        assert row["etf_net_5d_yi"] == expected
        assert _etf_inflow_for_super(SimpleNamespace(**inp), 4, CODE) == expected
        verdict = evaluate_unified_batch(db, [dict(symbol=SYM, score=50)], trade_date=end, point_in_time=True)[SYM]
        assert verdict.layer2.capital_etf_bonus == bonus
    partial = dict(etf_net_5d_yi=2., has_etf_5d=False)
    single = evaluate_unified_stock(db, SYM, base_score=50, trade_date=end, preloaded_ctx={"sector_ctx": partial})
    assert single.layer2.capital_etf_bonus == 0
    direct = compute_layer2_objective(db, SYM, trade_date=end, sector_row=partial, etf_net_5d_yi=2.)
    assert direct.capital_etf_bonus == 0
