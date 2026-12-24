"""Threaded regressions for the replica's cursor, publication and SWR boundaries."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.review import seat_holdings_service
from app.domains.strategy import query_service
from app.infra import cache_warmup
from app.infra import snapshot_cache as cache
from app.infra.oltp_store import DualLayerStorageClient
from app.main import create_app
from app.storage import duckdb_client
from app.storage.duckdb_client import DuckDBClient

SELECT = "SELECT name FROM stock_directory"
INSERT = "INSERT INTO stock_directory(symbol, code, name) VALUES ('600123.SH','600123',?)"


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    cache.clear_snapshot_caches()
    monkeypatch.setattr(duckdb_client, "_RO_STAT_POLL_SECONDS", 0)
    monkeypatch.setattr(cache, "is_ashare_intraday_session", lambda: True)
    yield
    cache.clear_snapshot_caches()


@pytest.fixture
def db():
    data = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield data
    data.close()


def publish(path, name):
    incoming = path.with_suffix(".next")
    writer = DuckDBClient(incoming, DEFAULT_SCHEMA_PATH)
    writer.execute(INSERT, [name])
    writer.close()
    incoming.replace(path)


def test_old_queries_overlap_and_keep_their_snapshot_during_replacements(tmp_path):
    path = tmp_path / "public.duckdb"
    publish(path, "initial")
    db = DuckDBClient(path, DEFAULT_SCHEMA_PATH, read_only=True, threads=4)
    initial_version = db.snapshot_version
    started = threading.Barrier(3, timeout=10)
    release = threading.Event()
    publications = []

    def hold(name: str) -> str:
        started.wait()
        assert release.wait(15)
        return name

    db._conn.create_function("hold_read", hold, side_effects=True)
    db.on_snapshot_reload = lambda: publications.append(db.snapshot_version)
    try:
        with ThreadPoolExecutor(max_workers=8) as executor:
            old = [executor.submit(db.fetch_scalar, "SELECT hold_read(name) FROM stock_directory")
                   for _ in range(2)]
            try:
                # Both statements must have reached their SQL function before either is released.
                started.wait()
                for label in ("second", "third", "fourth"):
                    publish(path, label)
                    futures = [executor.submit(read, SELECT) for read in (
                        db.fetchall_dicts, db.fetchall_tuples, db.fetchone_dict, db.fetch_scalar,
                    )]
                    assert [f.result(timeout=5) for f in futures] == [
                        [{"name": label}], [(label,)], {"name": label}, label,
                    ]
                assert len(set(publications + [initial_version])) == 4
            finally:
                release.set()
            assert [r.result(timeout=5) for r in old] == ["initial", "initial"]
            assert not db._active_readers
    finally:
        db.close()


def test_snapshot_switch_swr_is_live_only(tmp_path, monkeypatch):
    path = tmp_path / "market.duckdb"
    publish(path, "one")
    db = DuckDBClient(path, DEFAULT_SCHEMA_PATH, read_only=True)
    entered, release = threading.Event(), threading.Event()
    calls = []

    def load():
        calls.append(db.snapshot_version)
        if len(calls) == 2:
            entered.set()
            assert release.wait(5)
        return db.fetch_scalar(SELECT)

    def read(**opts):
        return cache.snapshot_cache(db, "ro", (), load, **opts)

    try:
        assert read() == "one"
        publish(path, "two")
        try:
            assert read(swr=True) == "one"
            assert entered.wait(2)
            assert all(read(swr=True) == "one" for _ in range(8))
            assert len(calls) == 2
        finally:
            release.set()
        assert read() == "two"
        monkeypatch.setattr(cache, "is_ashare_intraday_session", lambda: False)
        assert read() == "two"
        publish(path, "three")
        assert read(swr=True) == "three"
        assert len(calls) == 4
    finally:
        db.close()


def test_writes_transactions_and_force_refresh(db):
    calls = []

    def read(**options):
        def load():
            calls.append(db.snapshot_version)
            return db.fetch_scalar(SELECT)
        return cache.snapshot_cache(db, "rw", (), load, swr=True, **options)

    assert read() is None
    db.execute(INSERT, ["first"])
    assert read() == read() == "first"
    db.executemany("UPDATE stock_directory SET name=?", [["second"]])
    assert read() == "second"
    db.execute_returning_dicts("UPDATE stock_directory SET name='third' RETURNING name")
    assert read() == "third"
    with pytest.raises(ValueError), db.oltp_transaction():
        db.execute("UPDATE stock_directory SET name='rollback'")
        assert read() == "rollback"
        raise ValueError
    assert read() == "third"
    with db.oltp_transaction():
        db.execute("UPDATE stock_directory SET name='fourth'")
    assert read() == read(force_refresh=True) == "fourth"
    assert len(calls) == 8 and len(set(calls)) == 7
    cache.clear_snapshot_caches()
    assert read() == "fourth" and len(calls) == 9


def test_cold_single_flight_isolation_and_lru(db):
    barrier = threading.Barrier(8)
    calls = []

    def load():
        calls.append(True)
        time.sleep(0.05)
        return {"rows": [1]}

    def read(key):
        return cache.snapshot_cache(db, "cold", (key,), load, max_entries=2)

    def run(_):
        barrier.wait(timeout=5)
        return read("a")

    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(run, range(8)))
    rows[0]["rows"].append(2)
    assert len(calls) == 1 and all(row["rows"] == [1] for row in rows[1:])
    for key in ("b", "a", "c", "a", "b"):
        assert read(key) == {"rows": [1]}
    assert len(calls) == 4


def test_ttl_swr_and_historical_day(db):
    entered, release = threading.Event(), threading.Event()
    calls, workers = [], []

    def load():
        calls.append(1)
        if len(calls) == 2:
            workers.append(threading.current_thread())
            entered.set()
            assert release.wait(5)
        return len(calls)

    def read(**opts):
        return cache.snapshot_cache(db, "ttl", (), load, intraday_ttl_s=0, **opts)

    assert read() == 1
    try:
        assert read(swr=True) == 1
        assert entered.wait(2)
        assert read(swr=True) == 1 and len(calls) == 2
    finally:
        release.set()
    workers[0].join(5)
    assert workers[0].daemon and not workers[0].is_alive()
    assert cache.snapshot_cache(db, "ttl", (), load) == 2
    assert read(trade_date="2025-02-07") == read(trade_date="2025-02-07") == 3


def test_alias_and_transaction_invalidate_dual_reads(db, monkeypatch):
    olap = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH, read_only=True)
    dual = DualLayerStorageClient(olap, db)
    seen = []

    def simulate(db, *, alias_rows, **kwargs):
        seen.append(len(alias_rows))
        return [], {}

    monkeypatch.setattr(seat_holdings_service, "simulate_positions", simulate)
    try:
        for _ in range(2):
            seat_holdings_service._simulate_all_positions(dual)
        assert len(seen) == 1 and seen[0] > 0
        old = dual.snapshot_version
        with dual.oltp_transaction() as tx:
            tx.execute("UPDATE lhb_seat_aliases SET is_active=FALSE")
        assert dual.snapshot_version != old
        seat_holdings_service._simulate_all_positions(dual)
        assert seen[-1] == 0
        old = dual.snapshot_version
        dual.executemany("UPDATE lhb_seat_aliases SET is_active=?", [[True]])
        assert dual.snapshot_version != old
        seat_holdings_service._simulate_all_positions(dual)
        assert seen == [seen[0], 0, seen[0]]
    finally:
        olap.close()


def test_arena_force_and_override(db, monkeypatch):
    calls = []

    def build(*args, **kwargs):
        calls.append(kwargs["refresh"])
        return {"n": len(calls)}

    monkeypatch.setattr(query_service, "_build_arena", build)
    get = query_service.get_strategy_arena_payload
    assert get(db) == get(db) == {"n": 1}
    assert get(db, override_params={"limit": 1}) == {"n": 2}
    assert get(db, refresh=True) == get(db) == {"n": 3}
    assert calls == [False, False, True]


def test_warmup_never_starts_for_memory_or_writable_database(db, monkeypatch):
    monkeypatch.setattr(cache_warmup.threading, "Timer", lambda *a: pytest.fail("unexpected warmup"))
    cache_warmup.schedule_read_cache_warmup(db, None)
    mem = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        cache_warmup.schedule_read_cache_warmup(mem, None)
    finally:
        mem.close()


def test_large_http_payload_is_gzipped():
    client = TestClient(create_app())
    response = client.get("/openapi.json", headers={"Accept-Encoding": "gzip"})
    assert response.status_code == 200 and response.headers["content-encoding"] == "gzip"
    assert len(response.content) > 1024 and "paths" in response.json()


def test_warmup_folds_same_generation_and_repeats_after_reload(tmp_path, monkeypatch):
    path = tmp_path / "warm.duckdb"
    publish(path, "one")
    db = DuckDBClient(path, DEFAULT_SCHEMA_PATH, read_only=True)
    calls, timers = [], []
    real_timer = threading.Timer

    def timer(delay, fn):
        timers.append(real_timer(delay, fn))
        return timers[-1]

    def warm(db, settings, stop):
        calls.append(db.fetch_scalar(SELECT))
        cache_warmup.schedule_read_cache_warmup(db, settings)
        if len(calls) == 1:
            publish(path, "two")
            db._maybe_reload_ro()

    monkeypatch.setattr(cache_warmup, "_warm", warm)
    monkeypatch.setattr(cache_warmup.threading, "Timer", timer)
    db.on_snapshot_reload = lambda: cache_warmup.schedule_read_cache_warmup(db, None)
    try:
        db.on_snapshot_reload()
        db.on_snapshot_reload()
        timers[0].join(5)
        assert len(timers) == 1 and timers[0].daemon and not timers[0].is_alive()
        assert calls == ["one", "two"]
    finally:
        cache_warmup.cancel_read_cache_warmup(db)
        db.close()


def test_performance_as_of_excludes_later_settlements_and_future_days(db):
    db.execute(
        """INSERT INTO strategy_versions
           (version_id,strategy_id,strategy_name,version_tag,params_json,summary_json,created_at)
           VALUES ('v','vol_breakout','样本','v1','{}','{}','2026-12-08')"""
    )
    db.executemany(
        """INSERT INTO strategy_daily_picks(trade_date,version_id,strategy_id,symbol,name,factors_json)
           VALUES (?,'v','vol_breakout','600123.SH','样本','{}')""",
        [["2026-12-09"], ["2026-12-10"], ["2026-12-11"]],
    )
    db.execute(
        """INSERT INTO strategy_pick_outcomes
           (trade_date,version_id,strategy_id,symbol,next_trade_date,next_close_pct,t3_close_pct)
           VALUES ('2026-12-09','v','vol_breakout','600123.SH','2026-12-11',5,33)"""
    )
    score = query_service.get_strategy_performance_payload
    later = score(db, as_of="2026-12-11")
    assert later["leaderboard"][0]["verified_picks"] == 1
    assert later["leaderboard"][0]["avg_t3_pct"] == 0
    earlier = score(db, as_of="2026-12-10")
    assert earlier["end_date"] == "2026-12-10"
    assert earlier["leaderboard"][0]["verified_picks"] == 0


def test_holding_switches_copy_only_the_selected_stock(db, monkeypatch):
    calls = []

    def simulate(*args, **kwargs):
        calls.append(True)
        return [{"symbol": sym, "events": [1]} for sym in ("a", "b")], {"days": 20}

    monkeypatch.setattr(seat_holdings_service, "simulate_positions", simulate)
    read = seat_holdings_service._simulate_all_positions
    first, meta = read(db, symbol="a")
    first[0]["events"].append(2)
    meta["days"] = 1
    assert read(db, symbol="b")[0] == [{"symbol": "b", "events": [1]}]
    assert read(db, symbol="a") == ([{"symbol": "a", "events": [1]}], {"days": 20})
    assert len(read(db)[0]) == 2 and len(calls) == 1
