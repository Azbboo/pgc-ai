"""Intraday cache identity, version isolation, and tradable exits."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from threading import Event
from types import SimpleNamespace

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.auction.active_params import load_active_auction_params
from app.domains.strategy import live_intraday_service as live
from app.domains.strategy import query_service as query
from app.domains.strategy import repository
from app.engines.strategy_arena import (
    LEGACY_V1_PARAMS,
    STRATEGY_BY_ID,
    evaluate_strategy_on_date,
    get_exit_profile,
    get_strategy_guide,
    simulate_dual_track_metrics,
    simulate_trade_exit_on_bundle,
)
from app.engines.strategy_arena.exit_simulator import simulate_multiday_slot_portfolio
from app.engines.strategy_arena.upgrades import LEGACY_V2_PARAMS
from app.storage.duckdb_client import DuckDBClient
from tests.test_strategy_dna_v2 import AUCTIONS, BEFORE, DAILY, DAYS, PREV, SEALED, SYM, TD, market, picks

OPEN = datetime.fromisoformat(TD + "T10:00")
SETTINGS = SimpleNamespace(has_meoz_api_key=lambda: True)


@pytest.fixture
def db():
    store = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        yield store
    finally:
        store.close()


def intraday(monkeypatch, raw, limits):
    monkeypatch.setattr(live, "is_ashare_intraday_session", lambda *args: True)
    monkeypatch.setattr(live, "_fetch_live_daily_cached", lambda *args, **kwargs: raw)
    monkeypatch.setattr(live, "_fetch_live_limit_pool_cached",
                        lambda *args, **kwargs: {"limits": limits, "fetched_at": "10:00:00"})


@pytest.mark.parametrize("sid", ["auction_hunter", "first_board", "hotmoney_resonance", "broken_board_rebound"])
def test_original_strategies_ignore_synthetic_sector_and_valuation_at_ten(monkeypatch, sid):
    b = market(sid)
    b.capital_flow_by_date.clear()
    if sid == "first_board":
        b.industry_map["同行"] = "银行"
        b.limits_by_date[TD] = {SYM: {**SEALED, "name": "测试股份", "amount_yi": 10., "fd_amount_yi": 2.,
                                      "first_time": "09:45"}, "同行": {**SEALED, "limit_times": 2}}
    elif sid == "hotmoney_resonance":
        b.lhb_by_date[PREV] = {SYM: {"seat_profile": "机构", "net_yi": 1}}
    elif sid == "broken_board_rebound":
        b.limits_by_date[BEFORE] = {SYM: {**SEALED, "limit_times": 2}}
        b.bars_by_sym[SYM][TD].update(open=10.2)
    fields = ("valuation_by_date", "sector_universe_by_date", "symbol_sectors_by_date")
    previous = {key: getattr(b, key).pop(TD) for key in fields}
    intraday(monkeypatch, {SYM: b.bars_by_sym[SYM][TD]}, b.limits_by_date.get(TD, {}))
    raw, _, _ = live.overlay_live_intraday_data(b, settings=SETTINGS, now_cn=OPEN)
    params = (LEGACY_V2_PARAMS.get(sid) or LEGACY_V1_PARAMS[sid]) if sid != "first_board" else {}
    baseline, = evaluate_strategy_on_date(raw, sid, params, TD)
    for key in fields:
        getattr(b, key)[PREV] = previous[key]
    with_fallback, status, _ = live.overlay_live_intraday_data(b, settings=SETTINGS, now_cn=OPEN)
    assert status["volume_pace_fraction"] == .28
    for key in fields:
        assert TD not in getattr(b, key) and getattr(with_fallback, key)[TD] == previous[key]
    assert evaluate_strategy_on_date(with_fallback, sid, params, TD) == [baseline]


def test_outer_and_inner_cache_change_with_same_minute_volume_then_pace(monkeypatch, db):
    b = market()
    raw = {SYM: dict(b.bars_by_sym[SYM][TD], vol=45, amount_yi=3)}
    intraday(monkeypatch, raw, {})
    now = [OPEN]
    monkeypatch.setattr(query.sessions, "now_cn", lambda: now[0])
    monkeypatch.setattr(query, "is_ashare_intraday_session", lambda _: True)
    monkeypatch.setattr(query, "_ensure_arena_ready", lambda *args: b)
    monkeypatch.setattr(query, "arena_timeline", lambda *args, **kwargs: {})
    monkeypatch.setattr(query.tracking, "observations", lambda *args: [])
    calls = []
    scan = query._scan_strategies

    def record(bundle, *args, **kwargs):
        calls.append(bundle.bars_by_sym[SYM][TD]["vol"])
        return scan(bundle, *args, **kwargs)

    monkeypatch.setattr(query, "_scan_strategies", record)

    def load():
        return query.get_strategy_arena_payload(db, "vol_breakout", settings=SETTINGS)

    first = load()
    assert first["items"] and load()["items"] == first["items"] and len(calls) == 1
    raw[SYM]["vol"] = 120
    second = load()
    assert not second["items"] and len(calls) == 2
    assert first["live_status"]["bars_fingerprint"] != second["live_status"]["bars_fingerprint"]
    now[0] = OPEN.replace(minute=1)
    third = load()
    assert len(calls) == 3 and calls[-1] < calls[-2]
    assert third["live_status"]["bars_fingerprint"] == second["live_status"]["bars_fingerprint"]
    assert third["live_status"]["volume_pace_fraction"] != second["live_status"]["volume_pace_fraction"]


def test_inst_breakout_needs_ten_prior_bars_for_contraction():
    sid = "inst_vcp_breakout"
    b = market(sid)
    b.bars_by_sym[SYM] = {d: b.bars_by_sym[SYM][d] for d in DAYS[-8:]}
    assert not picks(b, sid)
    assert not picks(b, sid, max_tight_ratio=1.15)
    assert evaluate_strategy_on_date(b, sid, LEGACY_V1_PARAMS[sid], TD)


def seed(db, tag):
    db.execute(
        """INSERT INTO strategy_versions
        (version_id,strategy_id,strategy_name,version_tag,status,params_json,summary_json,created_at)
        VALUES (?,'vol_breakout','放量突破',?,'ACTIVE','{}','{}',CURRENT_TIMESTAMP)""",
        [f"vol_breakout@{tag}", tag],
    )


def test_activation_before_transaction_is_rechecked(db, monkeypatch):
    seed(db, "v1.0")
    transaction = db.oltp_transaction

    @contextmanager
    def activate_before_lock():
        with transaction() as tx:
            tx.execute("UPDATE strategy_versions SET status='ARCHIVED'")
            seed(tx, "v1.1")
        with transaction() as tx:
            yield tx

    monkeypatch.setattr(db, "oltp_transaction", activate_before_lock)
    result = repository.ensure_default_strategy_versions(db)
    assert [(v["version_tag"], v["status"]) for v in result if v["strategy_id"] == "vol_breakout"
            and v["status"] == "ACTIVE"] == [("v1.1", "ACTIVE")]


def test_transaction_serializes_manual_activation_during_seed(db, monkeypatch):
    seed(db, "v1.0")
    selected, trying, finished = Event(), Event(), Event()
    read = db.fetchall_dicts

    def delayed_read(sql, *args, **kwargs):
        rows = read(sql, *args, **kwargs)
        if "SELECT version_id, strategy_id, status FROM strategy_versions" in sql:
            selected.set()
            assert trying.wait(5) and not finished.wait(.05)
        return rows

    def activate():
        assert selected.wait(5)
        trying.set()
        with db.oltp_transaction() as tx:
            tx.execute("UPDATE strategy_versions SET status='ARCHIVED' WHERE strategy_id='vol_breakout'")
            seed(tx, "v1.1")
        finished.set()

    monkeypatch.setattr(db, "fetchall_dicts", delayed_read)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(activate)
        repository.ensure_default_strategy_versions(db)
        result.result(timeout=5)
    assert db.fetchall_tuples("""SELECT version_tag FROM strategy_versions
                                 WHERE strategy_id='vol_breakout' AND status='ACTIVE'""") == [("v1.1",)]
    assert not db.fetchall_tuples("""SELECT strategy_id FROM strategy_versions WHERE status='ACTIVE'
                                    GROUP BY strategy_id HAVING count(*) > 1""")


def test_rolled_back_breakout_retains_v1_score_levels_and_guide():
    sid = "vol_breakout"
    b = market(sid)
    b.bars_by_sym[SYM][TD]["high"] = 10.65
    assert not evaluate_strategy_on_date(b, sid, {}, TD)
    params = deepcopy(LEGACY_V1_PARAMS[sid])
    hit, = evaluate_strategy_on_date(b, sid, params, TD)
    assert hit["score"] == 92.0 and hit["grade"] == "S" and "dna_tag" not in hit["factors"]
    assert not evaluate_strategy_on_date(b, sid, {**params, "min_close_pos": .78}, TD)
    assert query._scan_strategies(b, {sid: {"params": params}}, TD, strategy_ids={sid})[sid] == [hit]
    assert params == LEGACY_V1_PARAMS[sid]
    guide = get_strategy_guide(sid, params)
    assert "18个交易日" in guide["exit_discipline"] and "涨10%" in guide["exit_discipline"]
    assert "20日线" not in guide["core_logic"] and "收盘位置" not in str(guide["thresholds"])
    assert "1.5 ~ 3.5" in str(guide["thresholds"])
    assert "8个交易日" in get_strategy_guide(sid)["exit_discipline"]


@pytest.mark.parametrize("sid", DAILY + AUCTIONS)
def test_version_profiles_and_guides_follow_rolled_back_params(sid):
    v1 = get_exit_profile(sid, "v1.0")
    if sid == "first_board_pullback":
        assert (v1.max_hold, v1.tp1_pct, v1.trail_ma) == (9, .08, "ma5")
    elif sid in ("mainline_leader_dip", "vol_breakout"):
        assert (v1.max_hold, v1.tp1_pct, v1.trail_ma) == (18, .1, "ma10")
    elif sid in DAILY[4:]:
        assert (v1.max_hold, v1.tp1_pct, v1.trail_ma) == (25, .12, "ma20")
    else:
        assert v1.mode == "t1_close"
    guide = get_strategy_guide(sid, LEGACY_V1_PARAMS[sid])
    assert guide == get_strategy_guide(sid, version_tag="v1.0")
    assert "近20日冲高回落占比上限" not in str(guide["thresholds"])
    assert get_exit_profile(sid, "v2.0") == get_exit_profile(sid)
    assert simulate_dual_track_metrics(market(sid), [], strategy_id=sid, version_tag="v1.0")["exit_mode_label"] == v1.label


def test_retired_auction_uses_stable_defaults_while_old_rules_remain_replayable(db):
    repository.ensure_default_strategy_versions(db)
    sid = "r09_anti_nuke"
    # A stale v1 row must not change the independent radar at cutover.
    db.execute("""INSERT INTO strategy_versions
        (version_id,strategy_id,strategy_name,version_tag,status,params_json,summary_json)
        VALUES (?,?,?,'v1.0','ACTIVE',?,'{}')""", [sid + "@v1.0", sid, sid, json.dumps(LEGACY_V1_PARAMS[sid])])
    params = load_active_auction_params(db)[sid]
    assert params == STRATEGY_BY_ID[sid]["default_params"]
    b = market(sid)
    b.limits_by_date[PREV] = {SYM: {**SEALED, "is_break": True}}
    b.auction_by_date[TD][SYM].update(auc_to_pre_vol_pct=1.6, open_bid_pct=-.4)
    assert not picks(b, sid) and not evaluate_strategy_on_date(b, sid, params, TD)
    assert evaluate_strategy_on_date(b, sid, LEGACY_V1_PARAMS[sid], TD)[0]["score"] == 69.9


@pytest.mark.parametrize("locked_days", [1, 6])
def test_locked_time_exit_waits_for_first_sellable_open_or_stays_pending(locked_days):
    b = market()
    profile = get_exit_profile("vol_breakout")
    assert profile.max_hold == 8
    entry = DAYS[0]
    b.dates = DAYS[:8 + locked_days]
    bars = b.bars_by_sym[SYM]
    # Stay above the weak-close threshold until the time exit comes due.
    for d in b.dates[1:8]:
        bars[d].update(close=10.1, pct_chg=1.)
    # Isolate a time exit from the higher-priority intraday stop.
    bars[b.dates[7]].update(high=10.6, close=10.6)
    px = 10.6
    for d in b.dates[8:]:
        prior = px
        px = round(prior * .9, 2)
        bars[d].update(open=px, high=px, low=px, close=px, prev_close=prior, pct_chg=-10.)
    assert simulate_trade_exit_on_bundle(b, SYM, entry, 10, profile) is None
    pending = [{"symbol": SYM, "trade_date": entry, "entry_close": 10, "next_close_pct": 0}]
    assert simulate_dual_track_metrics(b, pending, strategy_id="vol_breakout")["verified_picks"] == 0
    sell_day = DAYS[len(b.dates)]
    b.dates.append(sell_day)
    bars[sell_day].update(open=8.8, high=9.2, low=8.7, close=9., pct_chg=0.)
    settled = simulate_trade_exit_on_bundle(b, SYM, entry, 10, profile, one_way_cost=0)
    assert settled["net_ret_pct"] == -12 and settled["exit_reason"] == "TIME"
    assert settled["exit_trade_date"] == sell_day and settled["exit_date_idx"] == 8 + locked_days
    assert settled["hold_days"] == 8 + locked_days


def test_lost_active_slot_cancels_stale_promotion(db, monkeypatch):
    seed(db, "v1.0")
    update = db.execute_returning_one

    def activate_before_archive(sql, params):
        assert params == ["vol_breakout@v1.0"]
        db.execute("UPDATE strategy_versions SET status='ARCHIVED' WHERE strategy_id='vol_breakout'")
        seed(db, "v1.1")
        return update(sql, params)

    monkeypatch.setattr(db, "execute_returning_one", activate_before_archive)
    for _ in range(2):
        rows = repository.ensure_default_strategy_versions(db)
        assert [v["version_tag"] for v in rows if v["strategy_id"] == "vol_breakout" and v["status"] == "ACTIVE"] == ["v1.1"]


@pytest.mark.parametrize("sid,score", [
    ("mainline_leader_dip", 99.), ("weak_to_strong", 78.), ("first_board_pullback", 99.),
    ("sector_resonance_trend", 93.7), ("inst_vcp_breakout", 95.3), ("trend_core_dip_v2", 85.5),
    ("consumer_dividend_rotation", 96.5),
])
def test_archived_daily_scores_match_before_s43(sid, score):
    b = market(sid)
    if sid == "consumer_dividend_rotation":
        b.symbol_sectors_by_date[TD][SYM][0]["sector_code"] = "SUPER_CONSUMER"
        b.sector_universe_by_date[TD] = {"SUPER:SUPER_CONSUMER": {"lifecycle_stage": "EMERGING"}}
    hit, = evaluate_strategy_on_date(b, sid, LEGACY_V1_PARAMS[sid], TD)
    assert hit["score"] == score and "dna_score" not in hit["factors"]


@pytest.mark.parametrize("threshold", [1.15, 1.2, 1.5])
def test_explicit_contraction_limit_requires_ten_prior_bars_even_if_relaxed(threshold):
    sid = "inst_vcp_breakout"
    b = market(sid)
    bars = b.bars_by_sym[SYM]
    b.bars_by_sym[SYM] = {d: bars[d] for d in DAYS[-10:]}  # nine prior bars plus the signal
    assert not picks(b, sid, max_tight_ratio=threshold)
    assert evaluate_strategy_on_date(b, sid, LEGACY_V1_PARAMS[sid], TD)
    b.bars_by_sym[SYM][DAYS[-11]] = bars[DAYS[-11]]
    hit, = picks(b, sid, max_tight_ratio=threshold)
    assert hit["factors"]["tight_ratio"] < 1


def _signal(day, sym, rank, next_pct):
    return dict(trade_date=day, symbol=sym, entry_close=10., rank_idx=rank, score=85-rank, grade="A",
                emotion_stage="ferment", emotion_temp=68, next_open_pct=0., next_high_pct=next_pct,
                next_close_pct=next_pct, industry="银行")


def test_locked_rank_one_keeps_its_slot_before_and_after_later_unlock():
    b = market()
    other = "600002.SH"
    entry, following = DAYS[:2]
    b.dates = DAYS[:9]
    b.date_to_idx = {d: i for i, d in enumerate(b.dates)}
    b.pulse_by_date = {d: {"emotion_stage": "ferment", "sentiment_temp": 68} for d in b.dates}
    first = {d: b.bars_by_sym[SYM][d] for d in b.dates}
    second = {d: dict(bar, symbol=other) for d, bar in first.items()}
    b.bars_by_sym = {SYM: first, other: second}
    b.bars_by_date = {d: [first[d], second[d]] for d in b.dates}
    for d in b.dates[1:]:
        second[d].update(open=10.5, high=10.5, low=10.5, close=10.5, pct_chg=5. if d == following else 0.)
    # The follow-up signal bought at 10.50 hits its stop. The 10.00 entry survives until day 8.
    second[DAYS[3]]["low"] = 9.60
    for day in DAYS[4:8]:
        first[day].update(close=10.1, pct_chg=1.)
    first[DAYS[8]].update(open=9., high=9., low=9., close=9., pct_chg=-10.)
    signals = [_signal(entry, SYM, 1, 0.), _signal(entry, other, 2, 5.), _signal(following, other, 1, 0.)]

    def simulate():
        return simulate_dual_track_metrics(b, signals, strategy_id="vol_breakout", max_daily_picks=1)

    before = simulate()
    curve = before["equity_curve"]
    assert before["verified_picks"] == 2 and sum(s["count"] for s in before["stage_matrix"]) == 2
    assert [d["trade_date"] for d in curve] == DAYS[:9]
    assert [d["picks_count"] for d in curve] == [2, 1] + [0] * 7
    assert curve[0]["pos_cap_pct"] == 70
    assert [d["disc_equity_wan"] for d in curve] == [100.] * 4 + [100.7] * 4 + [93.]
    assert [d["raw_return_pct"] for d in curve] == [0.] * 4 + [1.] * 4 + [-10.]
    assert all(d["day_signal_pct"] == 0 for d in curve[:2])
    assert curve[3]["day_signal_pct"] < 0

    signals[0]["next_close_pct"] = None
    assert simulate()["equity_curve"] == curve
    signals[0]["next_close_pct"] = 0.
    unlock = DAYS[9]
    b.dates.append(unlock)
    b.date_to_idx[unlock] = 9
    first[unlock] = dict(first[DAYS[8]], trade_date=unlock, open=8.8, high=9.2, low=8.7, close=9., pct_chg=0.)
    second[unlock] = dict(second[DAYS[8]], trade_date=unlock)
    b.bars_by_date[unlock] = [first[unlock], second[unlock]]
    after = simulate()
    assert after["verified_picks"] == 3 and sum(s["count"] for s in after["stage_matrix"]) == 3
    assert after["avg_close_pct"] < before["avg_close_pct"]
    assert after["equity_curve"][:-1] == curve
    assert after["equity_curve"][-1]["trade_date"] == unlock
    assert after["equity_curve"][-1]["raw_return_pct"] == -12.26


@pytest.mark.parametrize("source", ["emotion", "pulse", "first_pick", "unknown"])
def test_auction_cap_never_uses_the_current_closing_pulse(source):
    b = market()
    day = DAYS[0] if source in ("first_pick", "unknown") else DAYS[2]
    signal = _signal(day, SYM, 1, 10.)
    if source == "unknown":
        signal.pop("emotion_stage")
    b.pulse_by_date[day] = {"emotion_stage": "start", "sentiment_temp": 55}
    if source == "emotion":
        b.emotion_by_date[DAYS[1]] = {"emotion_stage": "ferment", "emotion_score": 68}
        b.pulse_by_date[DAYS[1]] = {"emotion_stage": "ebb", "sentiment_temp": 39}
    elif source == "pulse":
        b.pulse_by_date[DAYS[1]] = {"emotion_stage": "ferment", "sentiment_temp": 68}

    def simulate():
        return simulate_dual_track_metrics(b, [signal], strategy_id="auction_hunter", cost_pct=0)["equity_curve"][0]

    original = simulate()
    assert original["pos_cap_pct"] == (0 if source == "unknown" else 70)
    assert original["disc_equity_wan"] == 100.  # no next-session settlement on the entry date
    curve = simulate_dual_track_metrics(b, [signal], strategy_id="auction_hunter", cost_pct=0)["equity_curve"]
    assert curve[1]["disc_equity_wan"] == (100. if source == "unknown" else 103.5)
    b.pulse_by_date[day].update(emotion_stage="ebb", sentiment_temp=39)
    b.emotion_by_date[day] = {"emotion_stage": "ebb", "emotion_score": 39}
    assert simulate() == original


def test_unsettled_position_keeps_industry_slot_and_marks_to_market():
    b = market()
    first, second, last = DAYS[:3]
    b.pulse_by_date = {d: {"emotion_stage": "ferment", "sentiment_temp": 68} for d in DAYS[:3]}
    b.bars_by_sym[SYM][second]["close"] = 9.
    b.bars_by_sym[SYM][last]["close"] = 8.
    other = "600002.SH"
    b.bars_by_sym[other] = {second: {"close": 10., "vol": 100}, last: {"close": 11., "vol": 100}}
    signals = {
        first: [dict(_signal(first, SYM, 1, None), exit_trade_date=None, exit_net_ret_pct=None)],
        second: [dict(_signal(second, other, 1, 10.), exit_trade_date=None, exit_net_ret_pct=None)],
    }
    curve = simulate_multiday_slot_portfolio(
        b, DAYS[:3], signals, max_slots=2, max_per_industry=1,
    )["equity_curve"]
    # Only the unconstrained portfolio can buy the second bank at 47.5, earning 4.75.
    assert [d["disc_equity_wan"] for d in curve] == [100., 95., 90.]
    assert [d["raw_return_pct"] for d in curve] == [0., -5., -5.25]
    assert all(d["day_signal_pct"] == 0 for d in curve)
