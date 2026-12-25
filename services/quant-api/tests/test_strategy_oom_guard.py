"""Regression tests for quant-api OOM guard: lightweight strategy queries, single-flight bundle & DuckDB caps."""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.strategy import repository as strategy_repo
from app.domains.strategy.bundle_loader import load_performance_bundle
from app.domains.strategy.lifecycle_service import get_strategy_evolution_payload
from app.domains.strategy.query_service import (
    get_strategy_history_payload,
    get_strategy_performance_payload,
)
from app.domains.strategy.repository import clear_bundle_cache, load_market_history_bundle
from app.domains.strategy.verification_service import sync_and_verify_strategy_arena
from app.domains.strategy.version_params import version_exit
from app.engines.strategy_arena import simulate_dual_track_metrics
from app.storage.duckdb_client import DuckDBClient
from app.storage.seed_loader import seed_database_if_empty
from tests.strategy_evolution_samples import seed_breakout_samples


def test_lightweight_strategy_endpoints_never_load_full_bundle(tmp_path) -> None:
    db_path = tmp_path / "oom_guard.duckdb"
    rw_db = DuckDBClient(db_path, DEFAULT_SCHEMA_PATH)
    seed_database_if_empty(rw_db, force=True)
    seed_breakout_samples(rw_db)
    sync_and_verify_strategy_arena(rw_db, days=30, run_evolution=True, force_rescan=True, hydrate_remote=False)
    rw_db.close()

    clear_bundle_cache()
    ro_db = DuckDBClient(db_path, DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        with patch.object(
            strategy_repo,
            "load_market_history_bundle",
            side_effect=AssertionError("Lightweight read endpoints must not load full MarketHistoryBundle"),
        ):
            hist = get_strategy_history_payload(ro_db, days=25, limit=50)
            evo = get_strategy_evolution_payload(ro_db)
            perf = get_strategy_performance_payload(ro_db, window_days=30)

        assert isinstance(hist["items"], list)
        assert evo["history_days"] > 0
        assert evo["latest_trade_date"]
        assert len(perf["leaderboard"]) > 0
        assert len(perf["equity_series"]) > 0
    finally:
        ro_db.close()


def test_performance_bundle_matches_full_bundle_metrics_exactly(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "perf_parity.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        seed_database_if_empty(db, force=True)
        seed_breakout_samples(db)
        sync_and_verify_strategy_arena(db, days=30, run_evolution=False, force_rescan=True, hydrate_remote=False)

        clear_bundle_cache()
        full_bundle = load_market_history_bundle(db, max_days=60, use_cache=False)
        perf_payload = get_strategy_performance_payload(db, window_days=30)

        # Verify split-trail & T+1 strategies produce bit-for-bit identical metrics vs full bundle
        by_vid = {item["version_id"]: item for item in perf_payload["leaderboard"]}
        assert sum(item["verified_picks"] for item in by_vid.values()) > 0
        for ver in strategy_repo.list_strategy_versions(db, status_filter="ACTIVE"):
            vid = ver["version_id"]
            sid = ver["strategy_id"]
            assert vid in by_vid
            min_td = perf_payload["start_date"]
            rows = db.fetchall_dicts(
                """
                SELECT CAST(p.trade_date AS VARCHAR) AS trade_date, p.symbol, p.name, p.industry, p.rank_idx,
                       p.factors_json, p.score, p.grade, p.entry_close, p.emotion_stage, p.emotion_temp, p.amount_yi, p.sector_zt_count,
                       o.next_open_pct, o.next_high_pct, o.next_close_pct,
                       o.t3_max_pct, o.t3_close_pct, o.t5_max_pct, o.t5_close_pct,
                       o.t10_max_pct, o.t10_close_pct, o.t20_max_pct, o.t20_close_pct,
                       o.max_dd_20d_pct, o.is_big_noodle
                FROM strategy_daily_picks p
                LEFT JOIN strategy_pick_outcomes o
                  ON o.trade_date = p.trade_date AND o.version_id = p.version_id AND o.symbol = p.symbol
                WHERE p.version_id = ? AND p.trade_date >= ?
                ORDER BY p.trade_date ASC, p.rank_idx ASC
                """,
                [vid, min_td],
            )
            for r in rows:
                r["trade_date"] = str(r["trade_date"])[:10]
                # Recompute from the full quotes with the same frozen entry risk inputs.
                r["factors"] = json.loads(r.pop("factors_json"))
            expected = simulate_dual_track_metrics(
                full_bundle,
                rows,
                max_daily_picks=int((ver.get("params") or {}).get("max_daily_picks", 3)),
                strategy_id=sid, version_tag=version_exit(ver),
            )
            actual = by_vid[vid]
            assert actual["verified_picks"] == expected["verified_picks"]
            assert actual["win_rate"] == expected["win_rate"]
            assert actual["portfolio_return_pct"] == expected["portfolio_return_pct"]
            assert actual["avg_close_pct"] == expected["avg_close_pct"]
            assert actual["tp1_hit_rate"] == expected["tp1_hit_rate"]

        # Confirm load_performance_bundle keeps wide tables empty
        lite = load_performance_bundle(db, dates=full_bundle.dates, symbols=set())
        assert lite.valuation_by_date == {}
        assert lite.auction_by_date == {}
        assert lite.symbol_sectors_by_date == {}
    finally:
        db.close()


def test_load_market_history_bundle_single_flight_concurrency(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "single_flight.duckdb", DEFAULT_SCHEMA_PATH)
    try:
        seed_database_if_empty(db, force=True)
        clear_bundle_cache()

        calls = 0
        calls_lock = threading.Lock()
        orig_unlocked = strategy_repo._load_market_history_bundle_unlocked

        def _slow_unlocked(*args, **kwargs):
            nonlocal calls
            with calls_lock:
                calls += 1
            time.sleep(0.06)
            return orig_unlocked(*args, **kwargs)

        with patch.object(strategy_repo, "_load_market_history_bundle_unlocked", side_effect=_slow_unlocked):
            with ThreadPoolExecutor(max_workers=6) as pool:
                futs = [pool.submit(load_market_history_bundle, db, 45, True) for _ in range(6)]
                results = [f.result() for f in futs]

        assert calls == 1
        assert all(b is results[0] for b in results)
    finally:
        clear_bundle_cache()
        db.close()


def test_duckdb_client_applies_memory_limit_and_threads(tmp_path) -> None:
    db = DuckDBClient(tmp_path / "caps.duckdb", DEFAULT_SCHEMA_PATH, memory_limit="256MB", threads=2)
    try:
        mem_setting = str(db.fetch_scalar("SELECT current_setting('memory_limit')"))
        th_setting = int(db.fetch_scalar("SELECT current_setting('threads')"))
        assert "244" in mem_setting or "256" in mem_setting
        assert th_setting == 2
    finally:
        db.close()

    # Invalid / malicious limit string safely falls back to default 512MB
    safe_db = DuckDBClient(tmp_path / "safe_caps.duckdb", DEFAULT_SCHEMA_PATH, memory_limit="1GB; DROP TABLE x", threads=1)
    try:
        assert safe_db._memory_limit == "512MB"
        assert int(safe_db.fetch_scalar("SELECT current_setting('threads')")) == 1
    finally:
        safe_db.close()
