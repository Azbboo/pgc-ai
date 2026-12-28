"""Exercise the normal file publisher and actual off-hours worker branches on private databases."""

import errno
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import duckdb
import pytest
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.us_market import sector_etf_fetcher
from app.domains.cross_market.store import upsert
from app.domains.market import directory_service, sessions
from app.domains.screener import dual_engine_hydrator as dual
from app.domains.screener import snapshot_service as svc
from app.domains.screener.daily_batch import daily_batch, save_batch
from app.infra.oltp_store import DualLayerStorageClient
from app.infra.redis_client import get_redis_runtime
from app.storage import snapshot_publisher as pub
from app.storage.duckdb_client import DuckDBClient

from worker import cross_market_sync as sync
from worker import main, market_ingestor
from worker.config import WorkerSettings

DAY = "2026-12-18"
SAT = datetime(2026, 12, 19, 9, tzinfo=sessions.CN)


@pytest.fixture
def db(tmp_path):
    writer = DuckDBClient(tmp_path / "writer.db", DEFAULT_SCHEMA_PATH)
    yield writer
    writer.close()


@pytest.fixture
def target(tmp_path):
    return tmp_path / "reader.db"


def test_commit_boundaries_and_export(db, tmp_path):
    db.execute("CREATE TABLE sample(i int primary key)")
    start = getattr(db, "publish_generation", None)
    with db.oltp_transaction():
        db.execute("/*comment*/ INSERT INTO sample VALUES (1)")
        db.executemany("INSERT INTO sample VALUES (?)", [(2,), (3,)])
        assert getattr(db, "publish_generation", None) == start
    assert getattr(db, "publish_generation", None) != start
    assert db.publish_generation == start + 1
    db.execute("BEGIN")
    db.execute("UPDATE sample SET i=4 WHERE i=1")
    db.execute("ROLLBACK")
    with pytest.raises(ValueError), db.oltp_transaction():
        db.execute("DELETE FROM sample")
        raise ValueError
    with db.oltp_transaction():
        db.fetch_scalar("SELECT 1")
    db.executemany("INSERT INTO sample VALUES (?)", [])
    db.execute("DELETE FROM sample WHERE i=99")
    db.execute("SET threads=2")
    db.execute("PRAGMA table_info('sample')")
    db.execute("CHECKPOINT")
    csv = tmp_path / "from.csv"
    db.execute(f"COPY (SELECT i+10 FROM sample) TO '{csv}'")
    assert db.publish_generation == start + 1
    db.execute(f"COPY sample FROM '{csv}'")
    db.execute("-- test\nSTART TRANSACTION")
    db.execute("WITH t AS (SELECT 5 i) INSERT INTO sample SELECT * FROM t")
    assert db.execute_returning_one("INSERT INTO sample VALUES (6) RETURNING i") == {"i": 6}
    db.execute("END")
    assert db.publish_generation == start + 3
    db.execute("MERGE INTO sample s USING (VALUES(7)) AS v(i) ON s.i=v.i WHEN NOT MATCHED THEN INSERT VALUES(v.i)")
    assert db.fetch_scalar("INSERT INTO sample VALUES (8) RETURNING i") == 8
    assert db.publish_generation == start + 5
    with pytest.raises(duckdb.Error):
        db.executemany("INSERT INTO sample VALUES (?)", [(9,), (9,)])
    assert db.fetch_scalar("SELECT count(*) FROM sample WHERE i=9") == 1
    assert db.publish_generation == start + 6
    db.execute("INSERT INTO sample VALUES (10); SELECT 1")
    assert db.publish_generation > start + 6
    before = db.publish_generation
    db.execute("BEGIN; INSERT INTO sample VALUES (99); ROLLBACK")
    assert db.publish_generation == before
    save_batch(db, daily_batch(DAY, []), started=100, received=101, is_close=True)
    assert db.publish_generation == before + 1


def test_health_per_target_writer_and_no_generation(db, target, monkeypatch):
    copy = Mock(wraps=pub.shutil.copy2)
    monkeypatch.setattr(pub.shutil, "copy2", copy)
    publish = pub.publish_duckdb_snapshot
    facade = DualLayerStorageClient(db, Mock())
    assert publish(facade, target) is True
    facade.execute("UPDATE users SET status='active'")
    facade.oltp.execute.assert_called_once()
    assert publish(db, target.resolve()) is True
    assert copy.call_count == 1
    assert not publish(db, db.db_path) and not publish(db, str(db.db_path) + ".wal")
    second = target.with_suffix(".other")
    assert publish(db, second)
    wal = Path(f"{target}.wal")
    for disturb in (lambda: wal.write_bytes(b"x"), target.unlink, lambda: target.write_bytes(b""),
                    lambda: os.replace(second, target)):
        disturb()
        assert publish(db, target) and not wal.exists()
    assert copy.call_count == 6
    db.init_schema()
    assert publish(db, target) and copy.call_count == 7
    legacy = SimpleNamespace(db_path=db.db_path, _lock=db._lock, _conn=db._conn)
    assert publish(legacy, target) and publish(legacy, target) and copy.call_count == 9
    db.close()
    other = DuckDBClient(db.db_path, DEFAULT_SCHEMA_PATH)
    try:
        assert publish(other, target) and copy.call_count == 10
    finally:
        other.close()


@pytest.mark.parametrize("failure", ["checkpoint", "copy2", "file", "directory", "replace", "open"])
def test_failure_retries_even_when_replace_already_visible(db, target, monkeypatch, failure):
    assert pub.publish_duckdb_snapshot(db, target)
    previous = target.stat().st_ino
    with monkeypatch.context() as patch:
        if failure == "checkpoint":
            proxy = Mock(wraps=db._conn)
            proxy.execute.side_effect = RuntimeError("checkpoint")
            patch.setattr(db, "_conn", proxy)
        else:
            error = OSError(errno.EIO, "private failure")
            if failure in ("file", "directory"):
                patch.setattr(pub.os, "fsync", Mock(side_effect=[error] if failure == "file" else [None, error]))
            else:
                patch.setattr(pub.shutil if failure == "copy2" else pub.os, failure, Mock(side_effect=error))
        # Force repair of an otherwise identical target.
        Path(f"{target}.wal").write_bytes(b"x")
        assert main._safe_publish_duckdb(db, str(target)) is False
    assert not list(target.parent.glob(".*.tmp.*"))
    assert (target.stat().st_ino != previous) == (failure in ("directory", "open"))
    current = target.stat().st_ino
    assert main._safe_publish_duckdb(db, str(target)) is True
    assert target.stat().st_ino != current
    repaired = target.stat().st_ino
    assert main._safe_publish_duckdb(db, str(target)) is True
    assert target.stat().st_ino == repaired


def test_serial_copy_and_old_reader(db, target, monkeypatch):
    assert pub.publish_duckdb_snapshot(db, target)
    reader = DuckDBClient(target, DEFAULT_SCHEMA_PATH, read_only=True)
    gate, release, started = threading.Event(), threading.Event(), threading.Event()
    original = pub.os.replace

    def slow(*args):
        gate.set()
        assert release.wait(5)
        original(*args)

    def write():
        started.set()
        return save_batch(db, daily_batch(DAY, []), started=101, received=102, is_close=False)

    monkeypatch.setattr(pub.os, "replace", slow)
    save_batch(db, daily_batch(DAY, []), started=100, received=101, is_close=False)
    sql = "SELECT count(*) FROM market_feed_receipts"
    try:
        with reader._reader() as old, ThreadPoolExecutor(3) as threads:
            assert old.execute(sql).fetchone() == (0,)
            first = threads.submit(pub.publish_duckdb_snapshot, db, target)
            assert gate.wait(5)
            writer = threads.submit(write)
            assert started.wait(5)
            other = threads.submit(pub.publish_duckdb_snapshot, db, target)
            try:
                time.sleep(0.1)
                assert not writer.done() and not other.done()
            finally:
                release.set()
            assert first.result() and writer.result() and other.result()
            assert pub.publish_duckdb_snapshot(db, target)
            reader.check_published_snapshot(force=True)
            assert reader.fetch_scalar(sql) == 2
            assert old.execute(sql).fetchone() == (0,)
    finally:
        reader.close()


def test_commands_and_failed_ingestion_do_not_starve(db, target, monkeypatch):
    cfg = Settings(_env_file=None)
    ws = WorkerSettings(_env_file=None, DUCKDB_PUBLISH_PATH=str(target))
    stop = Mock()
    now = 0
    calls = []
    times = [100, 301, 302, 601, 602]
    stop.is_set.side_effect = [False] * len(times) + [True]
    stop.wait.return_value = False

    def pop(**kwargs):
        nonlocal now
        now = times.pop(0)
        return {"action": "sync_directory"}

    def publish(*args):
        calls.append(now)
        return pub.publish_duckdb_snapshot(*args)

    for name in ("CallAuctionScheduler", "CrossMarketSync", "UnifiedAgentScheduler", "KolReviewScheduler",
                 "ResearchScheduler", "signal", "repair_misclassified_bse_symbols",
                 "repair_and_retag_local_lhb_seats", "evaluate_all_active_rules_from_latest_snapshot",
                 "evaluate_research_tracking", "check_releases", "evaluate_market_shifts", "run_intraday_timeline_tick"):
        monkeypatch.setattr(main, name, Mock(return_value={}) if name.startswith("repair") else Mock())
    monkeypatch.setattr(main, "time", SimpleNamespace(monotonic=lambda: now, time=lambda: now))
    monkeypatch.setattr(main, "threading", SimpleNamespace(Event=lambda: stop))
    monkeypatch.setattr(main, "_effective_poll_seconds", lambda _: 300)
    monkeypatch.setattr(main, "sync_full_ashare_directory", Mock(side_effect=RuntimeError))
    monkeypatch.setattr(main, "run_market_ingest_once", Mock(side_effect=RuntimeError))
    monkeypatch.setattr(main, "publish_duckdb_snapshot", publish)
    monkeypatch.setattr(get_redis_runtime(cfg), "pop_worker_command", pop)
    main.run_daemon(db, cfg, ws)
    assert calls == [0, 301, 601]


def test_ready_is_not_new_data(db, target, monkeypatch):
    cfg = Settings(_env_file=None, meoz_api_key="offline-fixture")
    rt = get_redis_runtime(cfg)
    events = Mock()
    monkeypatch.setattr(rt, "publish_event", events)
    monkeypatch.setattr(market_ingestor, "ensure_starter_directory", Mock())
    monkeypatch.setattr(market_ingestor, "sync_directory_if_stale", Mock(return_value={}))
    window = dict(synced=True, latest_trade_date=DAY, quotes_observed_at=None, daily_days_fetched=1)
    monkeypatch.setattr(market_ingestor, "ensure_screener_window", Mock(return_value=window))
    assert pub.publish_duckdb_snapshot(db, target) is True
    result = market_ingestor.run_market_ingest_once(db, cfg, publish_path=str(target))
    assert not result["duckdb_published"] and result["duckdb_ready"]
    assert result["publication"] == "up_to_date"
    assert not rt.get_json(market_ingestor.LIVE_SNAPSHOT_META_KEY)["synced"]
    assert all(c.args[0]["type"] == "heartbeat" and c.args[0].get("label") != "行情已更新"
               for c in events.call_args_list)
    record = Mock()
    monkeypatch.setattr(rt, "record_command", record)
    monkeypatch.setattr(main, "classify", lambda *_: ("done", "完成"))
    ws = WorkerSettings(_env_file=None, DUCKDB_PUBLISH_PATH=str(target))
    main._handle_worker_command({"action": "screener_refresh"}, db, cfg, ws)
    assert record.call_args.args[1] == "done" and record.call_args.kwargs["published"] is True


def test_normalized_contents_keep_order_and_real_time(db):
    row = dict(trade_date=DAY, subtheme_code="x", top_members_json='[{"a":1,"b":2},{}]',
               updated_at="2026-12-18 06:00:00")
    upsert(db, "subtheme_daily_pulse", [row])
    before = db.snapshot_version
    row["top_members_json"] = '[{"b":2.0, "a":1},{}]'
    upsert(db, "subtheme_daily_pulse", [row])
    assert db.snapshot_version == before
    row["top_members_json"] = '[{},{"b":2, "a":1}]'
    upsert(db, "subtheme_daily_pulse", [row])
    assert db.snapshot_version != before
    before = db.snapshot_version
    row["updated_at"] = "2026-12-18 07:05:00"
    upsert(db, "subtheme_daily_pulse", [row])
    assert db.snapshot_version != before


def test_saturday_real_poll(db, target, monkeypatch):
    cfg = Settings(_env_file=None, meoz_api_key="offline-fixture")
    db.execute("""INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,prev_close,close,pct_chg,vol,amount_yi)
        VALUES (?, '002268.SZ','样本',10,11,9,10,10,1,100,2)""", [DAY])
    db.execute("INSERT INTO limit_pool_history(trade_date,symbol,name,limit_type) VALUES (?,'002268.SZ','样本','u')", [DAY])
    db.execute("INSERT INTO sector_universe_daily(trade_date,level,sector_code,parent_sector_id) VALUES (?,'CONCEPT','x','lag1-v1:')", [DAY])
    db.execute("INSERT INTO sector_member_map(trade_date,level,sector_code,symbol) VALUES (?,'CONCEPT','x','002268.SZ')", [DAY])
    db.execute("INSERT INTO stock_fundamental_risk(as_of_date,symbol,roe_pct) VALUES (?,'002268.SZ',1)", [DAY])
    adapter = Mock()
    for name in dir(dual.MeoZAdapter):
        if name.startswith("fetch_"):
            getattr(adapter, name).return_value = []
    value = 10
    etf = dual.CURATED_SECTOR_ETFS[0][0]
    def fixture(name, **kw):
        if name == "indexdaily":
            return [dict(tradedate=DAY, close=10, pct_chg=value if kw["params"]["symbols"] == "000001.SH" else 1)]
        return []

    adapter.query.side_effect = fixture
    adapter.fetch_etf_daily.return_value = [dict(symbol=etf, close=2)]
    for method in ("fetch_etf_share_size", "fetch_level2_money_flow", "fetch_margin_detail", "fetch_northbound_holding"):
        getattr(adapter, method).return_value = []
    monkeypatch.setattr(svc, "get_recent_real_trade_dates", lambda **kw: [DAY])
    monkeypatch.setattr(svc, "get_meoz_adapter", lambda _: adapter)
    monkeypatch.setattr(svc, "_cst_now", lambda: at)
    monkeypatch.setattr(sessions, "now_cn", lambda: at)
    monkeypatch.setattr(directory_service, "get_meoz_adapter", lambda cfg: adapter)
    monkeypatch.setattr(sync, "sync_sector_history", sector_etf_fetcher.sync_sector_history)
    monkeypatch.setattr(sector_etf_fetcher, "fetch_sector_history", lambda *a, **kw: [
        dict(trade_date="2026-12-17", symbol="SMH", close=25, updated_at=at.astimezone(UTC).replace(tzinfo=None))
    ])
    scheduler = sync.CrossMarketSync(db, cfg)
    counts = dict(checkpoint=0, copy=0, bytes=0, fsync=0)
    original = pub.shutil.copy2
    fsync = pub.os.fsync

    class Connection:
        def __init__(self, conn):
            self.conn = conn

        def __getattr__(self, name):
            return getattr(self.conn, name)

        def execute(self, sql, *args):
            counts["checkpoint"] += int(sql == "CHECKPOINT")
            return self.conn.execute(sql, *args)

    def copy(src, dst):
        counts["copy"] += 1
        counts["bytes"] += src.stat().st_size
        return original(src, dst)

    def flush(fd):
        counts["fsync"] += 1
        fsync(fd)

    monkeypatch.setattr(db, "_conn", Connection(db._conn))
    monkeypatch.setattr(pub.shutil, "copy2", copy)
    monkeypatch.setattr(pub.os, "fsync", flush)
    logs = []
    for n in range(15):
        at = SAT + timedelta(minutes=n * 5)
        if n == 13:
            value = 11
        then = time.perf_counter()
        prior = counts.copy()
        sync.sync_missing(db, cfg, at, scheduler.stop)
        scheduler._refresh(at)
        result = market_ingestor.run_market_ingest_once(db, cfg, publish_path=str(target))
        logs.append(dict(round=n, generation=getattr(db, "publish_generation", None), **{k: v - prior[k] for k, v in counts.items()},
                         ms=round(1000 * (time.perf_counter() - then), 2),
                         wal=Path(f"{db.db_path}.wal").stat().st_size if Path(f"{db.db_path}.wal").exists() else 0,
                         changes=dict(getattr(db, "publish_changes", {})), wide=result["window"]["dual_engine_wide"]))
        if n in (0, 13, 14):
            with duckdb.connect(str(target), read_only=True) as reader:
                assert reader.execute("SELECT pct_chg FROM index_benchmark_daily WHERE symbol='000001.SH'").fetchone() == (value,)
    print("S66A_R2", json.dumps(logs))
    assert db.fetch_scalar("SELECT count(*) FROM subtheme_daily_pulse") == 18
    assert db.fetch_scalar("SELECT count(*) FROM etf_daily_flow WHERE share_wan IS NULL") == 1
    assert [r["copy"] for r in logs] == [1] + [0] * 12 + [1, 0]
    for row in logs[1:13] + logs[14:]:
        assert not any(row[k] for k in counts)
        assert not any(row["wide"].values())


def test_explicit_transaction_excludes_other_writer(db, target):
    db.execute("CREATE TABLE tx_rows(i INT)")
    entered = threading.Event()

    def independent_write():
        entered.set()
        db.execute("INSERT INTO tx_rows VALUES (2)")

    with ThreadPoolExecutor(1) as pool:
        db.execute("BEGIN")
        db.execute("INSERT INTO tx_rows VALUES (1)")
        other = pool.submit(independent_write)
        try:
            assert entered.wait(5)
            time.sleep(0.05)
            assert not other.done()
            assert not pub.publish_duckdb_snapshot(db, target)
        finally:
            db.execute("ROLLBACK")
        other.result(timeout=5)
    assert db.fetchall_tuples("SELECT * FROM tx_rows") == [(2,)]
    before = db.publish_generation
    assert not db.execute_returning_dicts("DELETE FROM tx_rows WHERE FALSE RETURNING i")
    assert db.fetch_scalar("DELETE FROM tx_rows WHERE FALSE") == 0
    assert db.publish_generation == before
    assert db.fetchall_tuples("INSERT INTO tx_rows VALUES (0), (3) RETURNING i") == [(0,), (3,)]
    assert db.publish_generation == before + 1
    assert pub.publish_duckdb_snapshot(db, target)
    with duckdb.connect(str(target), read_only=True) as reader:
        assert reader.execute("SELECT sum(i) FROM tx_rows").fetchone() == (5,)


def test_retry_after_failed_copy_and_historical_correction(db, target, monkeypatch):
    row = dict(symbol="SMH", trade_date=DAY, close=9.0)
    upsert(db, "us_sector_etf_daily", [row])
    assert pub.publish_duckdb_snapshot(db, target)
    previous = target.stat().st_ino
    upsert(db, "us_sector_etf_daily", [dict(row, updated_at="2026-12-20 12:00")])
    assert pub.publish_duckdb_snapshot(db, target)
    assert target.stat().st_ino == previous
    upsert(db, "us_sector_etf_daily", [dict(row, close=10.01)])
    with monkeypatch.context() as patch:
        patch.setattr(pub.shutil, "copy2", Mock(side_effect=OSError(errno.ENOSPC, "test")))
        assert not main._safe_publish_duckdb(db, str(target))
    assert target.stat().st_ino == previous
    assert pub.publish_duckdb_snapshot(db, target)
    with duckdb.connect(str(target), read_only=True) as reader:
        assert reader.execute("SELECT close FROM us_sector_etf_daily").fetchone() == (10.01,)


@pytest.mark.parametrize("operation", ["open", "fsync", "close"])
@pytest.mark.parametrize("code", [errno.ENOTSUP, errno.EINVAL, errno.ENOSYS])
def test_r1_03_directory_failure_never_confirms(db, target, monkeypatch, operation, code, caplog):
    now = 0
    settings = WorkerSettings(_env_file=None, DUCKDB_PUBLISH_PATH=str(target))
    schedule = main.Schedule(settings, pub.publish_duckdb_snapshot, lambda: now)
    original = getattr(pub.os, operation)
    error = OSError(code, "directory")
    calls = 0

    def fault(*args):
        nonlocal calls
        calls += 1
        if operation == "fsync" and calls == 1:
            return original(*args)
        if operation == "close":
            original(*args)
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(pub.os, operation, fault)
        result = schedule.publish(db, str(target))
    assert result == "failed" and target.exists()
    assert str(code) in caplog.text and not schedule.due()
    assert not list(target.parent.glob(".*.tmp.*"))
    now = 300
    assert schedule.due() and schedule.publish(db, str(target)) == "copied"
    assert schedule.publish(db, str(target)) == "up_to_date"


def test_r1_04_successful_commands_share_enospc_cooldown(db, target, monkeypatch):
    cfg = Settings(_env_file=None)
    settings = WorkerSettings(_env_file=None, DUCKDB_PUBLISH_PATH=str(target))
    runtime = Mock()
    attempts = []
    now = 0

    def clock():
        return now

    schedule = main.Schedule(settings, pub.publish_duckdb_snapshot, clock)
    assert schedule.ready(db, str(target))
    db.execute("CREATE TABLE unpublished AS SELECT 1 AS i")

    def fail(*args):
        attempts.append(now)
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(main, "time", SimpleNamespace(monotonic=clock))
    monkeypatch.setattr(main, "get_redis_runtime", lambda _: runtime)
    monkeypatch.setattr(main, "sync_full_ashare_directory", Mock(return_value={"synced": True}))
    with monkeypatch.context() as patch:
        patch.setattr(pub.shutil, "copy2", fail)
        for instant in (300, 301, 302, 303, 599):
            now = instant
            main._handle_worker_command({"action": "sync_directory"}, db, cfg, settings)
            assert runtime.record_command.call_args.kwargs["published"] is False
            if schedule.due():
                schedule.publish(db, str(target))
    assert attempts == [300]
    runtime.publish_event.assert_not_called()
    assert not schedule.due()
    assert schedule.ready(db, str(target.with_suffix(".other")))
    assert not schedule.due()
    now = 600
    assert schedule.due() and schedule.publish(db, str(target)) == "copied"
    assert pub.publish_snapshot_result(db, target) == "up_to_date"
    with duckdb.connect(str(target), read_only=True) as reader:
        assert reader.execute("SELECT i FROM unpublished").fetchone() == (1,)


def test_r2_11_path_recovery(db, target):
    link = target.parent / "parent"
    link.symlink_to(target.parent)
    path = str(link / target.name)
    ws = WorkerSettings(_env_file=None, DUCKDB_PUBLISH_PATH=path)
    now = 0
    schedule = main.Schedule(ws, pub.publish_duckdb_snapshot, lambda: now)
    assert schedule.ready(db, path)
    db.execute("CREATE TABLE pending AS SELECT 1 AS i")
    link.unlink()
    link.symlink_to(link)
    now = 301
    try:
        result = schedule.publish(db, path)
    except (RuntimeError, OSError):
        result = "escaped"
    assert result == "failed" and not schedule.due() and schedule.ready(db, str(target.with_suffix(".other")))
    link.unlink()
    link.symlink_to(target.parent)
    assert schedule.publish(db, path) == "not_due"
    now = 601
    assert schedule.due() and schedule.publish(db, path) == "copied"
