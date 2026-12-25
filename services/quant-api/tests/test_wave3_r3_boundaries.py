"""R3 adversarial checks use only the public R2 interfaces in both source archives."""
import json
from datetime import datetime

import pytest

from app.domains.market import sessions
from app.domains.market.regime_router import INDICES
from app.domains.strategy import live_intraday_service as live
from app.domains.strategy import performance, query_service
from app.domains.strategy.bundle_loader import apply_dynamic_qfq_to_bars
from app.engines.sector_resonance import compute_sector_universe_series
from app.engines.strategy_arena import (
    compute_pick_outcome,
    get_exit_profile,
    simulate_dual_track_metrics,
    simulate_trade_exit_on_bundle,
)
from app.engines.strategy_arena.registry import ranked_scan
from tests.test_global_portfolio import fixture
from tests.test_strategy_dna_v2 import SYM, TD, market
from tests.test_strategy_tracking import db as db

VOL = "vol_breakout"
DIP = "trend_core_dip_v2"


def test_p0_1a_sector_history_never_sees_same_day_fund_shares():
    days = [f"2026-11-{i:02}" for i in range(1, 8)]
    groups = {code: {"sector_name": code, "members": {f"600{i*5+j:03}.SH" for j in range(1, 6)}}
              for i, code in enumerate(("A", "B", "C", "SUPER_PHARMA"))}
    bars = [dict(symbol=s, name=s, amount_yi=4, pct_chg=2) for g in groups.values() for s in g["members"]]
    flows = {day: [dict(super_sector_id=code, est_net_inflow_yi=0.) for code in groups] for day in days}

    def scan():
        return compute_sector_universe_series(
            dates=days, level="SUPER", sector_defs=groups, bars_by_date={day: bars for day in days},
            limits_by_date={}, industry_map={}, etf_flow_by_date=flows,
        )

    flows[days[-1]][-1]["est_net_inflow_yi"] = -1.
    before = scan()
    assert len(before) == 28
    flows[days[-1]][-1]["est_net_inflow_yi"] = 1.
    assert scan() == before
    assert not any(r["has_etf_5d"] for r in before[:20])
    assert all(r["has_etf_5d"] for r in before[-4:])
    flows[days[-2]][-1]["est_net_inflow_yi"] = None
    last = {r["sector_code"]: r for r in scan()[-4:]}
    assert not last["SUPER_PHARMA"]["has_etf_5d"] and last["A"]["has_etf_5d"]


def tape():
    b, picks, _ = fixture()
    b.pulse_by_date = {d: dict(emotion_stage="start", sentiment_temp=50) for d in b.dates}
    for p in picks:
        p.update(grade="S", entry_close=10., emotion_stage="start")
    return b, picks


def test_p0_1b_delayed_breakouts_use_each_orders_own_print_and_exit_clock():
    b, picks = tape()
    later, closing = picks[:2]
    quotes = b.bars_by_sym[later["symbol"]]
    quotes["01"].update(close=10.40, high=10.40)
    for day in b.dates[1:]:
        quotes[day].update(open=11.23, high=11.23, low=11.23, close=11.23, prev_close=10.40 if day == "02" else 11.23)
    for marker in (dict(entry_mode="NEXT_OPEN"), dict(entry_mode="CLOSE", factors={"published_through": "01"})):
        p = dict(later, strategy_id=VOL, entry_close=10.4, **marker)
        card = simulate_dual_track_metrics(b, [p], strategy_id=VOL, max_daily_picks=1)
        assert [x["trade_date"] for x in card["equity_curve"]] == ["02", "03", "04"]
        assert card["portfolio_return_pct"] <= 0 and card["unconstrained_return_pct"] <= 0
        assert card["verified_picks"] == 0
        # A closing order remains at T even beside a next-open order.
        other = dict(closing, strategy_id=VOL, entry_mode="CLOSE")
        mixed = simulate_dual_track_metrics(b, [p, other], strategy_id=VOL, max_daily_picks=1)
        assert [x["picks_count"] for x in mixed["equity_curve"][:2]] == [1, 1]


def mock_feed(monkeypatch, day, at):
    now = datetime.fromisoformat(day+"T"+at+":00+08:00")
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    monkeypatch.setattr(live, "_cst_now", lambda: now)
    monkeypatch.setattr(live.Settings, "has_meoz_api_key", lambda self: True)
    monkeypatch.setattr(live, "_fetch_live_limit_pool_cached", lambda *a, **kw: dict(trade_date=day, limits={}))
    monkeypatch.setattr(live, "_fetch_live_daily_cached", lambda *a, **kw: {})
    return now


def test_p0_2a_limits_only_and_explicit_today_cannot_fall_back_to_final_candles(db, monkeypatch):
    now = mock_feed(monkeypatch, TD, "14:40")
    b = market(VOL)
    monkeypatch.setattr(query_service, "_ensure_arena_ready", lambda *a: b)
    assert len(ranked_scan(b, TD, {VOL: {}}, {})[VOL]) == 1
    for price in (10.40, 10.20):
        b.bars_by_sym[SYM][TD].update(close=price, pct_chg=(price-10)*10)
        for target in (None, TD):
            eff, _, _ = live.overlay_live_intraday_data(b, now_cn=now, target_trade_date=target)
            assert not eff.bars_by_date.get(TD) and TD not in eff.bars_by_sym[SYM]
            assert not ranked_scan(eff, TD, {VOL: {}}, {})[VOL]
        assert not query_service.get_strategy_arena_payload(db, VOL, trade_date=TD, refresh=True)["items"]
        assert b.bars_by_date[TD][0]["close"] == price


def test_p0_3a_later_adjustment_never_changes_realized_opening_loss():
    b, picks = tape()
    sym = picks[0]["symbol"]
    b.bars_by_sym = {sym: {"01": dict(open=12.14, close=12.27, high=12.27, low=12.14, prev_close=12, vol=100),
                           "02": dict(open=12., close=11.69, high=12., low=11.69, prev_close=12.27, vol=100)}}
    b.auction_by_date = {"01": {sym: {"m_price": 12.14}}}

    def measured():
        apply_dynamic_qfq_to_bars(b.bars_by_sym, b.dates)
        result = compute_pick_outcome(b, sym, "01", 0, strategy_id="r08_weak_to_strong", entry_mode="AUCTION_OPEN")
        assert result["exit_trade_date"] == "02"
        return result["split_trail_ret_pct"], result["is_big_noodle"]

    original = measured()
    assert original == (-4.00, True)
    b.bars_by_sym[sym]["03"] = dict(open=11.55, close=11.64, high=11.64, low=11.54, prev_close=11.54, vol=100)
    assert measured() == original


def test_p1_a_after_close_refresh_cannot_rewind_the_market(db, monkeypatch):
    days = [f"2026-11-{i:02d}" for i in range(1, 26)]
    day = days[-1]
    mock_feed(monkeypatch, day, "15:30")
    db.executemany("INSERT INTO screener_daily_snapshot VALUES (?, '600001.SH','样本',10,10,10,10,10,0,100,2,1)",
                   [(d,) for d in days])
    db.executemany("INSERT INTO index_benchmark_daily(trade_date,symbol,close) VALUES (?,?,?)",
                   [(d, s, 105 if d == day else 100) for d in days for s in INDICES])
    db.executemany("INSERT INTO market_emotion_daily(trade_date,zt_cnt,emotion_stage,emotion_score) VALUES (?,?,?,?)",
                   [(d, 45, "climax", 80) if d == day else (d, 20, "start", 55) for d in days])
    for refresh in (False, True, False):
        payload = query_service.get_strategy_arena_payload(db, VOL, refresh=refresh)
        regime = payload["market_regime"]
        assert regime["trade_date"] == day and payload["emotion"]["stage_key"] == "climax"
        assert regime["gross_cap"] == pytest.approx(.7366, abs=.0001)


def test_p1_b_promoted_shadow_still_belongs_to_its_historical_leaderboard(db):
    vid = VOL + "@shadow-123"
    db.execute("""INSERT INTO strategy_versions (version_id, strategy_id, strategy_name, version_tag, status,
               params_json,summary_json,created_at,promoted_at)
               VALUES (?,?,'样本','v2.2-影','SHADOW','{}','{}','2026-12-10',NULL)""", [vid, VOL])
    for day in ("2026-12-09", "2026-12-23", "2026-12-24"):
        db.execute("INSERT INTO screener_daily_snapshot VALUES (?,?,'样本',10,10,10,10,10,0,100,2,1)", [day, SYM])
    db.execute("""INSERT INTO strategy_daily_picks(trade_date,version_id,strategy_id,symbol,name,rank_idx,
               score,grade,entry_close,factors_json) VALUES ('2026-12-23',?,?,?,'样本',1,90,'S',10,'{}')""",
               [vid, VOL, SYM])

    def status(day):
        payload = performance.get_strategy_performance_payload(db, as_of=day)
        return [x["status"] for x in payload["leaderboard"] if x["version_id"] == vid]

    assert status("2026-12-23") == ["SHADOW"]
    summary = {"activation_windows": [{"from": "2026-12-24T01:00:00Z", "to": None}]}
    db.execute("UPDATE strategy_versions SET status='ACTIVE',promoted_at='2026-12-24 01:00',summary_json=? WHERE version_id=?",
               [json.dumps(summary), vid])
    assert status("2026-12-24") == ["ACTIVE"]
    assert status("2026-12-23") == ["SHADOW"]
    assert not status("2026-12-09")


def test_p1_c_first_locked_or_suspended_stop_survives_a_rebound():
    for volume in (100, 0):
        b, picks = tape()
        sym = picks[0]["symbol"]
        bars = b.bars_by_sym[sym]
        bars["02"].update(open=9., high=9., low=9., close=9., prev_close=10., pct_chg=-10., vol=volume)
        bars["03"].update(open=9.6, high=9.8, low=9.5, close=9.7, prev_close=9.)
        fills = []
        exit_order = simulate_trade_exit_on_bundle(b, sym, "01", 10., get_exit_profile(DIP), atr_14_pct=2., fills=fills)
        assert exit_order and exit_order["exit_reason"] == "HARD_STOP"
        assert fills == [("03", 1., 9.6)]


def test_p1_3a_short_histories_cannot_consume_single_strategy_slots():
    b, picks = tape()
    p = picks[0]
    b.bars_by_sym[p["symbol"]]["01"].update(close=10.24)
    b.bars_by_sym[p["symbol"]]["02"].update(close=10.65)
    for flag in (dict(insufficient_history=True), dict(factors={"insufficient_history": True})):
        card = simulate_dual_track_metrics(b, [dict(p, **flag)], strategy_id=DIP, max_daily_picks=3)
        assert card["portfolio_return_pct"] == card["unconstrained_return_pct"] == 0
        assert not any(x["picks_count"] for x in card["equity_curve"])
