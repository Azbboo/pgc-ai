"""Portfolio cutoffs, dated archive settlements, and independent performance benchmarks."""

import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.strategy import bundle_loader, performance
from app.domains.strategy.verification_service import compute_shadow_forward_eval
from app.engines.strategy_arena import MarketHistoryBundle, compute_pick_outcome, simulate_dual_track_metrics
from app.infra.snapshot_cache import clear_snapshot_caches
from app.storage.duckdb_client import DuckDBClient

DAYS = [f"2026-11-{day:02d}" for day in (6, 9, 10, 11, 12, 13, 16, 17, 18, 19)]
A, B, C = "600001.SH", "600002.SH", "600003.SH"
MULTI = "vol_breakout"
HUNTER = "auction_hunter"
DAILY = "first_board"
FERMENT = {"emotion_stage": "ferment", "sentiment_temp": 68}


def bundle_for(days, histories):
    return MarketHistoryBundle(
        dates=days, date_to_idx={d: i for i, d in enumerate(days)}, bars_by_sym=histories,
        bars_by_date={d: [h[d] for h in histories.values() if d in h] for d in days},
        pulse_by_date={d: dict(FERMENT) for d in days}, industry_map={},
        limits_by_date={}, hot_by_date={}, lhb_by_date={},
    )


def bar(price, pct=0.):
    return dict(open=price, high=price, low=price, close=price, pct_chg=pct, vol=1000.)


def signal(td, sym, **outcome):
    return dict(trade_date=td, symbol=sym, entry_close=10., rank_idx=1, score=90, grade="A",
                emotion_stage="ferment", industry="银行", **outcome)


def simulate(bundle, picks, strategy=MULTI):
    return simulate_dual_track_metrics(bundle, picks, strategy_id=strategy, max_daily_picks=1)


def test_suspended_first_pick_keeps_slot_through_resumption():
    def evaluate(days):
        stocks = {
            A: {d: bar(10.) for d in days if d in (DAYS[0], DAYS[-1])},
            B: {d: bar(10. if d <= DAYS[1] else 10.5, 5. if d == DAYS[2] else 0.) for d in days},
            C: {d: bar(10.) for d in days},
        }
        bundle = bundle_for(days, stocks)
        picks = [
            signal(td, sym, **compute_pick_outcome(bundle, sym, td, 10., strategy_id=MULTI))
            for td, sym in zip(days, (A, B, C), strict=False)
        ]
        assert picks[1]["next_close_pct"] == 5.
        assert picks[0].get("next_trade_date") == (DAYS[-1] if DAYS[-1] in days else None)
        return simulate(bundle, picks)["equity_curve"]

    before = evaluate(DAYS[:-1])
    assert [p["trade_date"] for p in before] == DAYS[:-1]
    assert [p["picks_count"] for p in before[:3]] == [1, 1, 1]
    assert before[2]["disc_equity_wan"] == 100. and before[2]["raw_return_pct"] == 0.
    after = evaluate(DAYS)
    assert after[:-1] == before


def test_no_closed_trades_still_marks_locked_positions_through_cutoff():
    days = DAYS[:3]
    stock = {days[0]: bar(10.), days[1]: bar(9., -10.), days[2]: bar(8.1, -10.)}
    bundle = bundle_for(days, {A: stock})
    metrics = simulate(bundle, [signal(days[0], A, next_close_pct=-10.)])
    assert metrics["verified_picks"] == metrics["win_rate"] == metrics["avg_close_pct"] == 0
    assert all(stage["count"] == 0 for stage in metrics["stage_matrix"])
    curve = metrics["equity_curve"]
    assert [p["trade_date"] for p in curve] == days
    assert [p["disc_equity_wan"] for p in curve] == [100., 93., 86.7]
    assert [p["day_signal_pct"] for p in curve] == [0., 0., 0.]
    assert metrics["portfolio_final_wan"] == 86.7 and metrics["portfolio_return_pct"] == -13.3
    assert metrics["portfolio_max_dd_pct"] == 13.3
    assert metrics["unconstrained_return_pct"] == -19. and metrics["saved_dd_pct"] == 5.7
    empty = simulate(bundle, [])
    assert empty["equity_curve"] == [] and empty["portfolio_final_wan"] == 100.


def test_single_stop_counts_on_exit_date_without_another_signal():
    entry, stop, following = DAYS[:3]
    histories = {A: {entry: bar(10.), stop: dict(bar(9., -10.), high=9.5)}}
    picks = [signal(entry, A, next_trade_date=stop, next_close_pct=-10.)]
    result = simulate(bundle_for(DAYS[:2], histories), picks)
    curve = result["equity_curve"]
    assert [p["trade_date"] for p in curve] == [entry, stop]
    assert result["verified_picks"] == 1
    assert curve[0]["day_signal_pct"] == 0 and curve[1]["day_signal_pct"] == -10.27
    assert curve[1]["disc_equity_wan"] == result["portfolio_final_wan"] == 92.81
    assert curve[1]["raw_return_pct"] == -10.27
    later = simulate(bundle_for(DAYS[:3], histories), picks + [signal(following, C)])
    assert later["equity_curve"][:2] == curve


def test_shadow_forward_keeps_open_positions_in_its_return():
    entry, end = DAYS[:2]
    bundle = bundle_for([entry, end], {A: {entry: bar(10.), end: bar(9., -10.)}})
    version = {"strategy_id": MULTI, "created_at": entry, "params": {"max_daily_picks": 1}}
    result = compute_shadow_forward_eval(bundle, version, [signal(entry, A)], [])
    assert result["forward_picks"] == 0
    assert result["shadow_return_pct"] == -7. and result["active_return_pct"] == 0.


PREV, FRI, MON, TUE, WED, THU = DAYS[4:]


@pytest.fixture
def ledger(monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    pulses = {td: dict(FERMENT) for td in DAYS[4:]}
    pulses[PREV].update(sh_pct=3., cy_pct=2.)
    pulses[FRI].update(sh_pct=-2., cy_pct=4.)
    pulses[MON].update(sh_pct=1., cy_pct=-5.)
    monkeypatch.setattr(bundle_loader, "strategy_inputs", lambda db, dates: ({d: pulses[d] for d in dates}, {}))
    try:
        # An unrelated stock supplies the session calendar. No bars are stored for the picks.
        db.executemany(
            """INSERT INTO screener_daily_snapshot
               (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,amount_yi)
               VALUES (?,'600999.SH','日历样本',10,10,10,10,10,0,2)""", [(td,) for td in pulses],
        )
        yield db, pulses
    finally:
        clear_snapshot_caches()
        db.close()


def save_signal(db, sid, entry, sym, settlement, change):
    if sid == HUNTER:
        db.execute("""INSERT INTO screener_daily_snapshot
                      (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,amount_yi)
                      VALUES (?,?,'竞价样本',10,10,10,10,10,0,2)""", [entry, sym])
    db.execute(
        """INSERT OR IGNORE INTO strategy_versions
           (version_id,strategy_id,strategy_name,version_tag,status,params_json,summary_json,created_at,promoted_at)
           VALUES (?,?,'样本','v2.0','ACTIVE','{"max_daily_picks":1}','{}','2025-01-01','2025-01-01')""", [sid, sid],
    )
    db.execute(
        """INSERT INTO strategy_daily_picks
           (trade_date,version_id,strategy_id,symbol,name,entry_close,score,rank_idx,grade,emotion_stage,factors_json)
           VALUES (?,?,?,?,'样本',10,90,1,'A','ferment','{}')""", [entry, sid, sid, sym],
    )
    db.execute(
        """INSERT INTO strategy_pick_outcomes
           (trade_date,version_id,strategy_id,symbol,next_trade_date,next_close_pct)
           VALUES (?,?,?,?,?,?)""", [entry, sid, sid, sym, settlement, change],
    )


def test_archive_cash_and_signal_change_only_on_actual_settlement(ledger):
    db, _ = ledger
    save_signal(db, MULTI, FRI, A, WED, 5.)
    save_signal(db, MULTI, MON, B, TUE, 10.)

    def report(end):
        clear_snapshot_caches()
        return performance.get_strategy_performance_payload(db, as_of=end)

    before = report(TUE)
    assert before["leaderboard"][0]["verified_picks"] == 1
    up = report(WED)
    assert up["leaderboard"][0]["verified_picks"] == 2
    db.execute("UPDATE strategy_pick_outcomes SET next_close_pct=-5 WHERE symbol=?", [A])
    down = report(WED)
    up_curve = up["equity_series"][0]["points"]
    down_curve = down["equity_series"][0]["points"]
    assert up_curve[:-1] == down_curve[:-1] == before["equity_series"][0]["points"]
    assert [p["trade_date"] for p in up_curve] == [FRI, MON, TUE, WED]
    assert up_curve[0]["day_signal_pct"] == 0.
    assert [p["disc_equity_wan"] for p in up_curve[:3]] == [100.] * 3
    assert up_curve[-1]["day_signal_pct"] == 4.8 and up_curve[-1]["disc_equity_wan"] == 103.36
    assert down_curve[-1]["day_signal_pct"] == -5.2 and down_curve[-1]["disc_equity_wan"] == 96.36
    db.execute("UPDATE strategy_pick_outcomes SET next_trade_date=NULL WHERE symbol=?", [A])
    pending = report(WED)
    assert pending["leaderboard"][0]["verified_picks"] == 1
    pending_curve = pending["equity_series"][0]["points"]
    assert pending_curve[:-1] == up_curve[:-1]
    assert pending_curve[-1]["day_signal_pct"] == 0. and pending_curve[-1]["disc_equity_wan"] == 100.


def _add_thursday_quote(db):
    db.execute(
        """INSERT INTO screener_daily_snapshot
           (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,amount_yi)
           VALUES (?,?,'样本',10,10,10,10,10,0,2)""", [THU, A],
    )
    clear_snapshot_caches()


@pytest.mark.parametrize("change,net,equity", [(5., 4.8, 103.36), (-5., -5.2, 96.36)])
def test_later_quote_cannot_undo_a_recorded_sale(ledger, change, net, equity):
    db, _ = ledger
    save_signal(db, MULTI, FRI, A, WED, change)
    # A confirmed sale has an exit date and net return, independent of a closing observation.
    db.execute("UPDATE strategy_daily_picks SET factors_json=?", ['{"exit_trade_date":"' + WED + '"}'])
    db.execute("UPDATE strategy_pick_outcomes SET outcome_status='COMPLETE', split_trail_ret_pct=?", [net])
    settled = performance.get_strategy_performance_payload(db, as_of=WED)
    prefix = settled["equity_series"][0]["points"]
    assert [p["trade_date"] for p in prefix] == [FRI, MON, TUE, WED]
    assert (prefix[-1]["day_signal_pct"], prefix[-1]["disc_equity_wan"]) == (net, equity)
    assert settled["leaderboard"][0]["verified_picks"] == 1

    before = performance.get_strategy_performance_payload(db, as_of=THU)
    _add_thursday_quote(db)
    after = performance.get_strategy_performance_payload(db, as_of=THU)
    for report in (before, after):
        assert report["leaderboard"][0]["verified_picks"] == 1
        assert report["equity_series"][0]["points"][:-1] == prefix
        assert report["equity_series"][0]["points"][-1]["disc_equity_wan"] == equity


@pytest.mark.parametrize("change,net,equity", [(5., 4.8, 103.36), (-5., -5.2, 96.36)])
def test_ledger_alone_reconstructs_sessions_through_observable_settlement(ledger, change, net, equity):
    db, _ = ledger
    db.execute("DELETE FROM screener_daily_snapshot")
    save_signal(db, MULTI, FRI, A, WED, change)
    pending = performance.get_strategy_performance_payload(db, as_of=TUE)
    assert pending["end_date"] == FRI and pending["leaderboard"][0]["verified_picks"] == 0

    settled = performance.get_strategy_performance_payload(db, as_of=WED)
    assert settled["end_date"] == WED and settled["leaderboard"][0]["verified_picks"] == 1
    prefix = settled["equity_series"][0]["points"]
    assert [p["trade_date"] for p in prefix] == [FRI, MON, TUE, WED]
    assert [p["disc_equity_wan"] for p in prefix] == [100., 100., 100., equity]
    assert [p["day_signal_pct"] for p in prefix] == [0., 0., 0., net]
    assert bundle_loader.load_recent_trade_dates(db, max_days=2, as_of=WED) == [TUE, WED]
    assert performance.get_strategy_performance_payload(db, as_of=THU)["equity_series"][0]["points"] == prefix

    save_signal(db, MULTI, THU, B, None, None)
    clear_snapshot_caches()
    later = performance.get_strategy_performance_payload(db, as_of=THU)
    assert later["end_date"] == THU and later["leaderboard"][0]["verified_picks"] == 1
    assert later["equity_series"][0]["points"][:-1] == prefix

    _add_thursday_quote(db)
    recovered = performance.get_strategy_performance_payload(db, as_of=THU)
    # This archive has only next_close_pct. Once any later bar exists it cannot prove a sale.
    assert recovered["end_date"] == THU and recovered["leaderboard"][0]["verified_picks"] == 0
    curve = recovered["equity_series"][0]["points"]
    assert [p["trade_date"] for p in curve] == [FRI, MON, TUE, WED, THU]
    assert all(p["day_signal_pct"] == 0 and p["disc_equity_wan"] == 100 for p in curve)
    assert db.fetch_scalar("SELECT next_close_pct FROM strategy_pick_outcomes WHERE symbol=?", [A]) == change


@pytest.mark.parametrize("change,net,equity", [(5., 4.8, 103.36), (-5., -5.2, 96.36)])
def test_missing_snapshot_on_settlement_day_does_not_delay_the_exit(ledger, change, net, equity):
    db, _ = ledger
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date IN (?, ?)", [PREV, WED])
    save_signal(db, MULTI, FRI, A, WED, change)
    report = performance.get_strategy_performance_payload(db, as_of=THU)
    assert report["leaderboard"][0]["verified_picks"] == 1
    curve = report["equity_series"][0]["points"]
    assert [p["trade_date"] for p in curve] == [FRI, MON, TUE, WED, THU]
    assert [p["day_signal_pct"] for p in curve] == [0., 0., 0., net, 0.]
    assert [p["disc_equity_wan"] for p in curve] == [100., 100., 100., equity, equity]


def test_covered_ledger_leaves_snapshot_calendar_unchanged(ledger):
    db, _ = ledger
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date = ?", [MON])
    save_signal(db, MULTI, FRI, A, WED, 5.)
    assert bundle_loader.load_recent_trade_dates(db, as_of=WED) == [PREV, FRI, TUE, WED]


def test_only_valid_forward_quotes_through_settlement_override_archive():
    pick = signal(FRI, A, next_trade_date=WED, next_close_pct=5.)
    bars = {FRI: bar(10.), MON: bar(0.)}
    bundle = bundle_for([FRI, MON, TUE, WED], {A: bars})
    assert simulate(bundle, [pick])["avg_close_pct"] == 4.8
    bars[WED] = bar(9., -10.)
    assert simulate(bundle, [pick])["verified_picks"] == 0
    bars[TUE] = dict(bar(9., -10.), high=9.5)
    assert simulate(bundle, [pick])["avg_close_pct"] == -10.27


@pytest.mark.parametrize("invalid_exit", [None, PREV, FRI, DAYS[-1]])
def test_undated_or_out_of_range_archive_cannot_release_the_only_slot(invalid_exit):
    bundle = bundle_for([FRI, MON, TUE, WED], {})
    picks = [
        signal(FRI, A, next_trade_date=invalid_exit, next_close_pct=-5.),
        signal(MON, B, next_trade_date=TUE, next_close_pct=10.),
    ]
    result = simulate(bundle, picks)
    assert result["verified_picks"] == 1
    assert result["avg_close_pct"] == 9.8
    curve = result["equity_curve"]
    assert [p["disc_equity_wan"] for p in curve] == [100.] * 4
    assert [p["raw_return_pct"] for p in curve] == [0.] * 4
    assert [p["day_signal_pct"] for p in curve] == [0., 0., 9.8, 0.]


def test_benchmark_follows_exact_date_and_is_independent_of_strategy_order(ledger, monkeypatch):
    db, pulses = ledger
    pulses[FRI].update(emotion_stage="ebb", sentiment_temp=36)
    for sid in (MULTI, DAILY, HUNTER):
        save_signal(db, sid, FRI, A, MON, 5.)
        save_signal(db, sid, MON, B, TUE, -2.)
    first = performance.get_strategy_performance_payload(db, as_of=MON)
    versions = performance.list_strategy_versions(db)
    monkeypatch.setattr(performance, "list_strategy_versions", lambda db: versions[::-1])
    second = performance.get_strategy_performance_payload(db, as_of=MON)
    assert [s["strategy_id"] for s in first["equity_series"]] != [s["strategy_id"] for s in second["equity_series"]]
    assert first["benchmark_curve"] == second["benchmark_curve"]
    assert [p["trade_date"] for p in first["benchmark_curve"]] == [FRI, MON]
    assert [p["sh_return_pct"] for p in first["benchmark_curve"]] == [-2., -1.02]
    assert [p["cy_return_pct"] for p in first["benchmark_curve"]] == [4., -1.2]
    points = {s["strategy_id"]: s["points"][0] for s in first["equity_series"]}
    assert set(points) == {MULTI, DAILY, HUNTER}
    for p in points.values():
        assert (p["trade_date"], p["sh_return_pct"], p["cy_return_pct"]) == (FRI, -2., 4.)
    assert points[HUNTER]["pos_cap_pct"] == 70 and points[HUNTER]["stage_key"] == "ferment"
    assert first["benchmark_curve"][0]["stage_key"] == "ebb"
    for p in first["benchmark_curve"]:
        assert set(p) == set(points[HUNTER])
        assert p["picks_count"] == p["day_signal_pct"] == p["raw_return_pct"] == p["disc_return_pct"] == 0
        assert p["disc_equity_wan"] == 100.


def test_public_benchmark_spans_disjoint_curves_and_compounds_gap_sessions(ledger):
    db, pulses = ledger
    pulses[TUE].update(sh_pct=99., cy_pct=-99.)
    save_signal(db, DAILY, FRI, A, MON, 5.)
    save_signal(db, MULTI, TUE, B, WED, 5.)
    result = performance.get_strategy_performance_payload(db, as_of=WED)
    curve = result["benchmark_curve"]
    assert [p["trade_date"] for p in curve] == [FRI, MON, TUE, WED]
    assert [p["sh_return_pct"] for p in curve] == [-2., -1.02, 48.47, 48.47]
    assert [p["cy_return_pct"] for p in curve] == [4., -1.2, -50.6, -50.6]
    multi, = (s["points"] for s in result["equity_series"] if s["strategy_id"] == MULTI)
    assert (multi[0]["sh_return_pct"], multi[0]["cy_return_pct"]) == (50., -50.)


def test_equal_length_curves_cannot_select_a_strategy_as_the_benchmark(ledger, monkeypatch):
    db, _ = ledger
    save_signal(db, HUNTER, FRI, A, MON, 5.)
    save_signal(db, DAILY, FRI, B, MON, -3.)
    save_signal(db, MULTI, MON, C, None, None)
    versions = performance.list_strategy_versions(db)
    for order in (versions, versions[::-1], versions[1:] + versions[:1]):
        monkeypatch.setattr(performance, "list_strategy_versions", lambda db, order=order: order)
        result = performance.get_strategy_performance_payload(db, as_of=MON)
        assert {s["strategy_id"]: len(s["points"]) for s in result["equity_series"]} == {
            HUNTER: 2, DAILY: 1, MULTI: 1,
        }
        curve = result["benchmark_curve"]
        assert [p["trade_date"] for p in curve] == [FRI, MON]
        assert [p["sh_return_pct"] for p in curve] == [-2., -1.02]
        assert all(p["picks_count"] == 0 and p["disc_equity_wan"] == 100. for p in curve)
        if order == versions:
            original = curve
        else:
            assert curve == original


def test_incomplete_holding_window_is_not_a_time_exit():
    entry, next_day, cutoff = DAYS[:3]
    histories = {A: {entry: bar(10.), next_day: bar(10.5, 5.), cutoff: bar(10.4, -0.95)}}
    pick = signal(entry, A, next_trade_date=next_day, next_close_pct=5.)
    result = simulate(bundle_for(DAYS[:3], histories), [pick])
    assert result["verified_picks"] == 0
    assert [p["day_signal_pct"] for p in result["equity_curve"]] == [0.] * 3
    assert [p["disc_equity_wan"] for p in result["equity_curve"]] == [100., 103.5, 102.8]
