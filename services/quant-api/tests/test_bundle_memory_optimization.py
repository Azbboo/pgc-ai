"""Regression tests for PGC-B17 bundle memory optimization (compact rows, eval_days=1, split-track & cache release)."""

from __future__ import annotations

import copy
import json
import threading

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.strategy import lifecycle_service, repository, verification_service
from app.domains.strategy.bundle_loader import apply_dynamic_qfq_to_bars
from app.domains.strategy.compact_rows import (
    AuctionRow,
    BarRow,
    CapitalFlowRow,
    SectorBarRow,
    SectorFlowRow,
    SectorMemberRow,
    ValuationRow,
)
from app.domains.strategy.repository import clear_bundle_cache, load_market_history_bundle
from app.engines.strategy_arena import (
    STRATEGY_CATALOG,
    evaluate_strategy_on_date,
    get_strategy_track,
)
from app.engines.strategy_arena.backtest import backtest_strategy_params
from app.engines.strategy_arena.evolution import (
    SHORT_TERM_SKIP_TABLES,
    TREND_SKIP_TABLES,
    TREND_WINDOW_DAYS,
    track_eval_days,
    track_history_days,
    verification_history_days,
    verification_window,
)
from app.infra import cache_warmup
from app.infra import snapshot_cache as scache
from app.storage.duckdb_client import DuckDBClient
from tests.test_strategy_windows import DATES, SYM, populate

_TD = "2026-12-24"


def test_compact_rows_dict_compatibility_contract() -> None:
    bar = BarRow(_TD, SYM, "样本股份", 10.0, 10.5, 9.8, 10.2, 10.0, 2.0, 1000.0, 5.0, 1.0)
    expected_initial = {
        "trade_date": _TD, "symbol": SYM, "name": "样本股份",
        "open": 10.0, "high": 10.5, "low": 9.8, "close": 10.2, "raw_close": 10.2,
        "prev_close": 10.0, "pct_chg": 2.0, "vol": 1000.0, "amount_yi": 5.0, "adj_factor": 1.0,
    }
    assert bar == expected_initial
    assert dict(bar) == expected_initial
    assert {**bar} == expected_initial
    assert "raw_close" in bar and "raw_open" not in bar and "qfq_ratio" not in bar
    assert bar.get("qfq_ratio", 1.0) == 1.0

    # Mark unadjusted QFQ: raw_* fields alias OHLC/prev_close with zero extra allocation
    bar.mark_unadjusted_qfq()
    assert bar["qfq_ratio"] == 1.0
    assert bar["raw_open"] == 10.0 and bar["raw_high"] == 10.5 and bar["raw_prev_close"] == 10.0
    assert len(bar) == 18

    # Mutating scaled price must freeze raw_* at original value (identical to plain dict)
    bar["close"] = 5.1
    assert bar["close"] == 5.1 and bar["raw_close"] == 10.2

    # Dynamic extra keys, update, deletion, copy, deepcopy & JSON serialization
    bar["is_volume_projected"] = True
    bar.update(pace_fraction=0.5)
    assert bar["is_volume_projected"] is True and bar["pace_fraction"] == 0.5
    plain = bar.to_dict()
    assert json.loads(json.dumps(plain, ensure_ascii=False)) == plain
    assert json.loads(json.dumps(dict(bar), ensure_ascii=False)) == plain
    shallow = copy.copy(bar)
    deep = copy.deepcopy(bar)
    assert shallow == bar and deep == bar
    del shallow["pace_fraction"]
    assert "pace_fraction" not in shallow and "pace_fraction" in bar
    del shallow["raw_open"]
    assert "raw_open" not in shallow and "raw_open" in bar

    # Verify apply_dynamic_qfq_to_bars produces exact same result on BarRow vs plain dict
    b1 = BarRow("2026-12-23", SYM, "样本", 20.0, 21.0, 19.0, 20.0, 20.0, 0.0, 100.0, 2.0, 1.0)
    b2 = BarRow("2026-12-24", SYM, "样本", 10.0, 10.5, 9.8, 10.2, 10.0, 2.0, 100.0, 1.0, 1.0)
    d1, d2 = b1.to_dict(), b2.to_dict()
    apply_dynamic_qfq_to_bars({SYM: {"2026-12-23": b1, "2026-12-24": b2}}, ["2026-12-23", "2026-12-24"])
    apply_dynamic_qfq_to_bars({SYM: {"2026-12-23": d1, "2026-12-24": d2}}, ["2026-12-23", "2026-12-24"])
    assert b1 == d1 and b2 == d2 and b1["close"] == 10.0 and b1["raw_close"] == 20.0

    # Verify other wide-table compact row classes
    rows_and_dicts = [
        (
            ValuationRow(_TD, SYM, 120.0, 80.0, 150.0, 3.2, 4.1, 1.5, 18.0, 2.1, 3.0, 2.5),
            {"td": _TD, "symbol": SYM, "circ_mv_yi": 120.0, "free_mv_yi": 80.0, "total_mv_yi": 150.0,
             "turnover_rate": 3.2, "turnover_rate_f": 4.1, "volume_ratio": 1.5, "pe_ttm": 18.0,
             "pb": 2.1, "ps_ttm": 3.0, "dv_ratio": 2.5},
        ),
        (
            AuctionRow(_TD, SYM, "样本", 10.3, 3.0, 1.5e8, 1.4e7, 3.0, 5.0, 1.2, 2e7, 8e7, 6e7, 0, 0.5, 0.4),
            {"td": _TD, "symbol": SYM, "name": "样本", "m_price": 10.3, "auc_pct_chg": 3.0,
             "auc_amt": 1.5e8, "auc_vol": 1.4e7, "auc_vol_ratio": 3.0, "auc_to_pre_vol_pct": 5.0,
             "auc_to_pre_auc_vol_ratio": 1.2, "auc_net": 2e7, "auc_buy": 8e7, "auc_sell": 6e7,
             "kp_nuke_flag": 0, "open_bid_pct": 0.5, "auc_turnover_rate": 0.4},
        ),
        (
            CapitalFlowRow(_TD, SYM, 0.6, 0.4, 0.2, 4.5, 12.0, 0.3, 5.0, 0.1, "l2"),
            {"td": _TD, "symbol": SYM, "main_net_yi": 0.6, "super_large_net_yi": 0.4, "large_net_yi": 0.2,
             "main_net_pct": 4.5, "northbound_hold_yi": 12.0, "northbound_net_yi": 0.3,
             "margin_balance_yi": 5.0, "margin_net_buy_yi": 0.1, "source_flags": "l2"},
        ),
        (
            SectorMemberRow(_TD, "SUPER", "SUPER_FIN_PROP", "金融地产", "SUPER_FIN_PROP", SYM, "KPL"),
            {"td": _TD, "level": "SUPER", "sector_code": "SUPER_FIN_PROP", "sector_name": "金融地产",
             "parent_sector_id": "SUPER_FIN_PROP", "symbol": SYM, "source": "KPL"},
        ),
        (
            SectorBarRow(_TD, SYM, "样本", 10.2, 2.0, 5.0),
            {"td": _TD, "symbol": SYM, "name": "样本", "close": 10.2, "pct_chg": 2.0, "amount_yi": 5.0},
        ),
        (
            SectorFlowRow(_TD, SYM, 0.6),
            {"td": _TD, "symbol": SYM, "main_net_yi": 0.6},
        ),
    ]
    for compact, plain_ref in rows_and_dicts:
        assert compact == plain_ref
        assert {**compact} == plain_ref
        assert json.loads(json.dumps(compact.to_dict(), ensure_ascii=False)) == plain_ref
        compact["extra_flag"] = "ok"
        assert compact["extra_flag"] == "ok" and "extra_flag" in compact


def test_ensure_arena_ready_uses_eval_days_one_and_isolates_cache_keys(tmp_path, monkeypatch) -> None:
    db = DuckDBClient(tmp_path / "arena_cache.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        populate(db)
        clear_bundle_cache()
        calls: list[dict] = []
        orig = repository.load_market_history_bundle

        def spy(*args, **kwargs):
            calls.append(kwargs)
            return orig(*args, **kwargs)

        monkeypatch.setattr(verification_service, "load_market_history_bundle", spy)
        b_one = verification_service._ensure_arena_ready(db)
        assert calls[-1]["eval_days"] == 1
        assert len(b_one.dates) == 70
        assert len(b_one.evaluation_dates) == 1
        assert set(b_one.auction_by_date) == {DATES[-1]}
        assert set(b_one.capital_flow_by_date) == {DATES[-1]}
        assert set(b_one.valuation_by_date) == set(DATES[-3:])

        # Different eval_days & skip_tables must not collide in _last_bundle_cache
        b_full = load_market_history_bundle(db, max_days=70, use_cache=True, initialize=False, eval_days=None)
        assert b_full is not b_one
        assert len(b_full.auction_by_date) == 70

        b_trend = load_market_history_bundle(
            db, max_days=70, use_cache=True, initialize=False, eval_days=45, skip_tables=TREND_SKIP_TABLES,
        )
        assert b_trend is not b_full
        assert b_trend.auction_by_date == {} and b_trend.lhb_by_date == {}

        # use_cache=False must evict stale cache and never pin a new bundle in global cache
        b_uncached = load_market_history_bundle(
            db, max_days=70, use_cache=False, initialize=False, eval_days=1,
        )
        assert b_uncached.dates and repository._last_bundle_cache is None
    finally:
        clear_bundle_cache()
        db.close()


def test_split_track_loading_matches_full_bundle_across_all_17_strategies(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "split_parity.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        populate(db)
        # Enrich positive samples for both short-term and trend/structure tracks
        td_120 = DATES[-120]
        td_last = DATES[-1]
        db.execute("UPDATE screener_daily_snapshot SET vol=160 WHERE trade_date IN (?, ?) AND symbol=?", [td_120, td_last, SYM])
        db.execute("UPDATE screener_daily_snapshot SET high=11 WHERE trade_date IN (?, ?) AND symbol=?", [DATES[-121], DATES[-2], SYM])
        db.execute("UPDATE daily_auction SET auc_to_pre_vol_pct=5, open_bid_pct=.5 WHERE trade_date IN (?, ?)", [td_120, td_last])
        db.execute("UPDATE index_benchmark_daily SET close=3100 WHERE trade_date=?", [DATES[-140]])
        db.execute("DELETE FROM theme_kpl_members")
        # Add a breakout_pullback_vcp platform ending at DATES[-20] on a second symbol
        vcp_sym = "600002.SH"
        base_idx = len(DATES) - 82
        for i in range(60):
            d = DATES[base_idx + i]
            low = 9.4 if i < 2 else (9.75 if i < 30 else 9.85)
            high = 10.0 if i < 30 else 9.95
            vol = 120.0 if i < 30 else 80.0
            db.execute(
                "UPDATE screener_daily_snapshot SET open=9.8, high=?, low=?, close=9.9, prev_close=9.9, pct_chg=0.1, vol=?, amount_yi=8 WHERE trade_date=? AND symbol=?",
                [high, low, vol, d, vcp_sym],
            )
        db.execute(
            "UPDATE screener_daily_snapshot SET open=10.0, high=10.4, low=9.99, close=10.35, prev_close=9.9, pct_chg=4.55, vol=200, amount_yi=8 WHERE trade_date=? AND symbol=?",
            [DATES[base_idx + 60], vcp_sym],
        )
        db.execute(
            "UPDATE screener_daily_snapshot SET open=10.0, high=10.25, low=9.9, close=10.2, prev_close=10.35, pct_chg=-1.45, vol=100, amount_yi=8 WHERE trade_date=? AND symbol=?",
            [DATES[base_idx + 61], vcp_sym],
        )

        days = 45
        full = load_market_history_bundle(
            db, max_days=verification_history_days(days), use_cache=False, eval_days=TREND_WINDOW_DAYS, as_of=td_last,
        )
        b_short = load_market_history_bundle(
            db, max_days=track_history_days("SHORT_TERM", days), use_cache=False,
            eval_days=track_eval_days("SHORT_TERM", days), skip_tables=SHORT_TERM_SKIP_TABLES, as_of=td_last,
        )
        b_trend = load_market_history_bundle(
            db, max_days=track_history_days("TREND_ROTATION", days), use_cache=False,
            eval_days=track_eval_days("TREND_ROTATION", days), skip_tables=TREND_SKIP_TABLES, as_of=td_last,
        )
        b_api = load_market_history_bundle(db, max_days=70, use_cache=False, eval_days=1, as_of=td_last)

        assert b_trend.auction_by_date == {} and b_trend.hot_by_date == {} and b_trend.lhb_by_date == {}
        assert len(STRATEGY_CATALOG) == 17

        hit_tracks: set[str] = set()
        for spec in STRATEGY_CATALOG:
            sid = spec["strategy_id"]
            track = get_strategy_track(sid)
            params = spec["default_params"]
            # Latest-day API scan parity
            assert evaluate_strategy_on_date(b_api, sid, params, td_last, limit=48) == evaluate_strategy_on_date(
                full, sid, params, td_last, limit=48
            ), f"API latest-day drift for {sid}"
            # Full evaluation window + backtest settlement parity
            full_win = verification_window(full, sid, days)
            track_bundle = b_trend if track == "TREND_ROTATION" else b_short
            track_win = verification_window(track_bundle, sid, days)
            expected_picks, expected_metrics = backtest_strategy_params(full_win, sid, params)
            actual_picks, actual_metrics = backtest_strategy_params(track_win, sid, params)
            assert actual_picks == expected_picks, f"Worker picks drift for {sid}"
            assert actual_metrics == expected_metrics, f"Worker metrics drift for {sid}"
            if actual_picks:
                hit_tracks.add(track)
        assert hit_tracks == {"SHORT_TERM", "TREND_ROTATION"}

        # End-to-end sync_and_verify_strategy_arena leaves _last_bundle_cache cleanly released
        res = verification_service.sync_and_verify_strategy_arena(
            db, days=days, run_evolution=False, force_rescan=True, hydrate_remote=False,
        )
        assert res["ok"] is True and res["strategies_verified"] == 17
        assert repository._last_bundle_cache is None
    finally:
        clear_bundle_cache()
        db.close()


def test_snapshot_reload_and_rescan_release_caches(tmp_path) -> None:
    db_path = tmp_path / "reload_release.duckdb"
    rw = DuckDBClient(db_path, DEFAULT_SCHEMA_PATH)
    try:
        populate(rw)
        repository.ensure_default_strategy_versions(rw)
        # Prime cache then verify rescan_single_strategy_version & _rescan_or_enqueue_version release it
        load_market_history_bundle(rw, max_days=70, use_cache=True, initialize=False, eval_days=1)
        assert repository._last_bundle_cache is not None
        ver = next(v for v in repository.list_strategy_versions(rw, "ACTIVE") if v["strategy_id"] == "consumer_dividend_rotation")
        out = verification_service.rescan_single_strategy_version(rw, ver["version_id"])
        assert out["ok"] is True and repository._last_bundle_cache is None

        load_market_history_bundle(rw, max_days=70, use_cache=True, initialize=False, eval_days=1)
        assert repository._last_bundle_cache is not None
        lifecycle_service._rescan_or_enqueue_version(rw, ver["version_id"], force_rescan=False)
        assert repository._last_bundle_cache is None
    finally:
        rw.close()

    # Verify cache_warmup._warm releases prior _last_bundle_cache before warming, and
    # snapshot_cache evicts prior generation max_entries=1 shared_inputs before recompute.
    ro = DuckDBClient(db_path, DEFAULT_SCHEMA_PATH, read_only=True)
    scache.clear_snapshot_caches()
    try:
        load_market_history_bundle(ro, max_days=70, use_cache=True, initialize=False, eval_days=1)
        assert repository._last_bundle_cache is not None
        stop = threading.Event()
        stop.set()  # return right after pre-warm cache release
        cache_warmup._warm(ro, Settings(meoz_api_key=""), stop)
        assert repository._last_bundle_cache is None

        # Verify shared_inputs (max_entries=1, swr=False) evicts prior snapshot gen before compute
        seen_cache_sizes: list[int] = []

        def build_shared():
            seen_cache_sizes.append(sum(1 for k in scache._cache if k[0] == "shared_test"))
            return {"gen": ro.snapshot_version}

        v1 = scache.snapshot_cache(ro, "shared_test", (), build_shared, swr=False, max_entries=1)
        orig_sig = ro._snapshot_sig
        ro._snapshot_sig = (orig_sig[0], orig_sig[1] + 1, orig_sig[2]) if orig_sig else (1, 2, 3)
        v2 = scache.snapshot_cache(ro, "shared_test", (), build_shared, swr=False, max_entries=1)
        assert v1 != v2
        assert seen_cache_sizes == [0, 0]
    finally:
        clear_bundle_cache()
        scache.clear_snapshot_caches()
        ro.close()
