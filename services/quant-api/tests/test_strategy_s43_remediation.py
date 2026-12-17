"""Intraday cache identity, version isolation, and tradable exits."""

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
    evaluate_strategy_on_date,
    get_exit_profile,
    get_strategy_guide,
    simulate_dual_track_metrics,
    simulate_trade_exit_on_bundle,
)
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
        b.lhb_by_date[TD] = {SYM: {"seat_profile": "机构", "net_yi": 1}}
    elif sid == "broken_board_rebound":
        b.limits_by_date[BEFORE] = {SYM: {**SEALED, "limit_times": 2}}
        b.bars_by_sym[SYM][TD].update(open=10.2)
    fields = ("valuation_by_date", "sector_universe_by_date", "symbol_sectors_by_date")
    previous = {key: getattr(b, key).pop(TD) for key in fields}
    intraday(monkeypatch, {SYM: b.bars_by_sym[SYM][TD]}, b.limits_by_date.get(TD, {}))
    raw, _, _ = live.overlay_live_intraday_data(b, settings=SETTINGS, now_cn=OPEN)
    baseline, = picks(raw, sid)
    for key in fields:
        getattr(b, key)[PREV] = previous[key]
    with_fallback, status, _ = live.overlay_live_intraday_data(b, settings=SETTINGS, now_cn=OPEN)
    assert status["volume_pace_fraction"] == .28
    for key in fields:
        assert TD not in getattr(b, key) and getattr(with_fallback, key)[TD] == previous[key]
    assert picks(with_fallback, sid) == [baseline]


def test_outer_and_inner_cache_change_with_same_minute_volume_then_pace(monkeypatch, db):
    b = market()
    raw = {SYM: dict(b.bars_by_sym[SYM][TD], vol=45, amount_yi=3)}
    intraday(monkeypatch, raw, {})
    now = [OPEN]
    monkeypatch.setattr(query.sessions, "now_cn", lambda: now[0])
    monkeypatch.setattr(query, "is_ashare_intraday_session", lambda _: True)
    monkeypatch.setattr(query, "_ensure_arena_ready", lambda *args: b)
    monkeypatch.setattr(query, "arena_timeline", lambda *args: {})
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
    assert picks(b, sid, max_tight_ratio=1.15)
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


def test_live_and_historical_auction_rollback_do_not_add_v2_gates(db):
    repository.ensure_default_strategy_versions(db)
    sid = "r09_anti_nuke"
    db.execute("UPDATE strategy_versions SET status='ARCHIVED' WHERE strategy_id=?", [sid])
    db.execute("UPDATE strategy_versions SET status='ACTIVE' WHERE version_id=?", [sid + "@v1.0"])
    params = load_active_auction_params(db)[sid]
    assert params == LEGACY_V1_PARAMS[sid]
    b = market(sid)
    b.limits_by_date[PREV] = {SYM: {**SEALED, "is_break": True}}
    b.auction_by_date[TD][SYM].update(auc_to_pre_vol_pct=1.6, open_bid_pct=-.4)
    assert not picks(b, sid)
    assert evaluate_strategy_on_date(b, sid, params, TD)[0]["score"] == 69.9


@pytest.mark.parametrize("locked_days", [1, 6])
def test_locked_time_exit_waits_for_first_sellable_open_or_stays_pending(locked_days):
    b = market()
    profile = get_exit_profile("vol_breakout")
    assert profile.max_hold == 8
    entry = DAYS[0]
    b.dates = DAYS[:8 + locked_days]
    bars = b.bars_by_sym[SYM]
    for d in b.dates[8:]:
        bars[d].update(open=9., high=9., low=9., close=9., pct_chg=-10.)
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
