"""Compare actual on-disk receipts to the worker's one shared, batch-scoped message."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import duckdb
import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.market import marks, sessions
from app.domains.overview import freshness
from app.domains.screener import daily_batch
from app.domains.screener import snapshot_service as svc
from app.storage.duckdb_client import DuckDBClient
from app.storage.snapshot_publisher import publish_duckdb_snapshot, publish_snapshot_result

DAY = "2026-12-17"
NOW = datetime(2026, 12, 17, 10, 30, tzinfo=sessions.CN)
A, B = "600001.SH", "600002.SH"
KEY = f"pgc:screener:last_sync:{DAY}"
MARKET = "pgc:market:snapshot:latest"

@pytest.fixture
def desk(tmp_path, monkeypatch):
    db = DuckDBClient(tmp_path / "source", DEFAULT_SCHEMA_PATH)
    cfg = Settings(_env_file=None, meoz_api_key="offline-fixture")
    rt = svc.get_redis_runtime(cfg)
    monkeypatch.setattr(sessions, "now_cn", lambda: NOW)
    monkeypatch.setattr(svc, "_last_today_sync_meta", {})
    monkeypatch.setattr(svc, "_cst_now", lambda: NOW)
    monkeypatch.setattr(svc, "get_recent_real_trade_dates", lambda **kw: [DAY])
    monkeypatch.setattr(svc, "_should_refresh_latest_td", lambda *args: (True, False))
    monkeypatch.setattr(svc, "time", Mock(time=Mock(return_value=NOW.timestamp())))
    for name in ("hydrate_unified_emotion_daily", "hydrate_daily_valuation", "hydrate_daily_auction",
                 "hydrate_theme_daily_flow", "hydrate_theme_kpl_members", "hydrate_dual_engine_wide_tables"):
        monkeypatch.setattr(svc, name, Mock(return_value={}))
    adapter = Mock()
    monkeypatch.setattr(svc, "get_meoz_adapter", lambda _: adapter)

    def batch(symbols, price=10):
        rows = [dict(symbol=s, tradedate=DAY, close=price, vol=100) for s in symbols]
        adapter.query.side_effect = lambda name, **kw: rows if name == "daily" else []
        return svc.ensure_screener_window(db, settings=cfg)

    yield db, cfg, rt, batch
    db.close()

@pytest.mark.parametrize("case", ["null", "future", "wrong", "settled", "settled_legacy", "future_pool", "backfill"])
def test_no_auxiliary_upgrade(desk, case):
    db, cfg, rt, _ = desk
    os.utime(db.db_path, (NOW.timestamp(), NOW.timestamp()))
    meta = dict(trade_date=DAY, updated_at=NOW.isoformat(), synced=True, daily_days_fetched=1, quotes_observed_at=None)
    if case == "future":
        meta["quotes_observed_at"] = (NOW + timedelta(seconds=1)).isoformat()
    if case == "wrong":
        meta["quotes_observed_at"] = (NOW - timedelta(days=1)).isoformat()
    if case == "backfill":
        meta.update(trade_date="2026-12-16", quotes_observed_at=NOW.isoformat())
    if case == "future_pool":
        os.utime(db.db_path, (1, 1))
        rt.set_json(f"pgc:strategy:live_limit_pool:v2:{DAY}", {"fetched_at": "10:30:01"})
    elif case.startswith("settled"):
        if case == "settled":
            rt.set_json(MARKET, {**meta, "synced": False})
        rt.set_json(KEY, dict(trade_date=DAY, ts=NOW.timestamp(), is_settled_final=True))
    else:
        rt.set_json(MARKET, meta)
    assert freshness.intraday_freshness(db, cfg).status == "stale"

def test_same_second_and_partial_batch_even_across_reader_reload(desk, monkeypatch, tmp_path):
    db, _, rt, batch = desk
    target, ids = tmp_path / "reader", iter(["z", "a", "b"])
    monkeypatch.setattr(daily_batch, "uuid4", lambda: next(ids))
    batch([A, B])
    first = rt.get_json(KEY)
    assert publish_duckdb_snapshot(db, target)
    reader = DuckDBClient(target, DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        assert set(marks.verified_marks(reader, [A, B], NOW)) == {A, B}
        batch([B], 20)
        second = rt.get_json(KEY)
        assert not marks.verified_marks(reader, [A, B], NOW)
        assert second["receipt_count"] == 2 and second["verified_symbols"] == [B]
        assert publish_duckdb_snapshot(db, target)
        reader.check_published_snapshot(force=True)
        verified = marks.verified_marks(reader, [A, B], NOW)
        assert list(verified) == [B] and verified[B]["price"] == 20
        assert not marks.verified_marks(reader, [B], NOW + timedelta(seconds=181))
        for invalid in (first, {**second, "receipt_id": "missing"}, {**second, "ts": NOW.timestamp() - 1},
                        {**second, "verified_symbols": [A]}, {**second, "receipt_id": None},
                        {**second, "quotes_observed_at": None}, {**second, "is_closed_final": True}):
            rt.set_json(KEY, invalid)
            assert not marks.verified_marks(reader, [A, B], NOW)
        result = batch([])
        assert result["receipt_id"] == "b" and result["accepted"] == 0 and result["latest_requested"]
        assert publish_duckdb_snapshot(db, target)
        reader.check_published_snapshot(force=True)
        rt.set_json(KEY, second)
        assert not marks.verified_marks(reader, [A, B], NOW)
    finally:
        reader.close()

def test_request_response_and_missing_receipt(desk, monkeypatch):
    db, cfg, rt, batch = desk
    later = NOW + timedelta(seconds=600)
    monkeypatch.setattr(svc, "time", Mock(time=Mock(side_effect=[NOW.timestamp(), later.timestamp()])))
    result, meta = batch([A]), rt.get_json(KEY)
    assert meta["ts"] == NOW.timestamp()
    assert result["quotes_observed_at"] == later.astimezone(UTC).isoformat()
    assert not marks.verified_marks(db, [A], NOW)
    assert not marks.verified_marks(db, [A], later)
    assert freshness.intraday_freshness(db, cfg).status == "stale"
    db.execute("DELETE FROM market_feed_receipts")
    rt.set_json(KEY, {**meta, "quotes_observed_at": NOW.isoformat()})
    assert not marks.verified_marks(db, [A], NOW)
    rt.set_json(KEY, dict(ts=NOW.timestamp(), trade_date=DAY, verified_symbols=[A], is_closed_final=False))
    assert marks.verified_marks(db, [A], NOW)[A]["price"] == 10

def test_late_older_receipt_and_new_failure_barrier(desk):
    db, cfg, rt, batch = desk
    batch([A])
    valid = rt.get_json(KEY)
    old = NOW.timestamp() - 90
    daily_batch.save_batch(db, daily_batch.daily_batch(DAY, []), started=old, received=old + 2, is_close=False)
    assert not marks.verified_marks(db, [A], NOW)
    rt.set_json(MARKET, dict(synced=False, latest_requested=True, accepted=0, trade_date=DAY,
                             quotes_observed_at=None, updated_at=NOW.isoformat()))
    rt.set_json(KEY, valid)
    assert freshness.intraday_freshness(db, cfg).status == "stale"
    # Publication of a new, valid batch restores evidence even with a later physical file timestamp.
    batch([B], 20)
    rt.delete_key(MARKET)
    assert set(marks.verified_marks(db, [A, B], NOW)) == {B}
    assert freshness.intraday_freshness(db, cfg).status == "live"

def test_history_only_does_not_refresh_latest(desk, monkeypatch):
    db, _, rt, batch = desk
    batch([A])
    before = rt.get_json(KEY)
    monkeypatch.setattr(svc, "_should_refresh_latest_td", lambda *args: (False, False))
    monkeypatch.setattr(svc, "get_recent_real_trade_dates", lambda **kw: ["2026-12-16", DAY])
    result = batch([A], 22)
    assert result.get("latest_requested") is False
    assert result["reason"] == "history_only" and result["quotes_observed_at"] is None
    assert rt.get_json(KEY) == before
    assert db.fetch_scalar("SELECT count(*) FROM market_feed_receipts WHERE trade_date=?", [DAY]) == 1

def published(desk, tmp_path):
    db, target = desk[0], tmp_path / "snapshot"
    db.execute("CREATE TABLE x(i INT PRIMARY KEY); INSERT INTO x VALUES (1)")
    assert publish_snapshot_result(db, target) == "copied"
    return db, target

@pytest.mark.parametrize("export", [False, True])
@pytest.mark.parametrize("change", ["INSERT INTO x VALUES(2)", "UPDATE x SET i=3", "DELETE FROM x"])
def test_r1_01_nested_writes_are_visible(desk, tmp_path, change, export):
    db, target = published(desk, tmp_path)
    generation = db.publish_generation
    sql = f"WITH delta AS (/* inner */ {change} RETURNING i) SELECT 0 FROM delta"
    if export:
        sql = f"COPY ({sql}) TO '{tmp_path}/data.csv'"
    db.execute("BEGIN")
    db.fetchall_tuples(sql)
    db.execute("ROLLBACK")
    assert db.publish_generation == generation
    assert db.fetchall_tuples(sql) == [(int(export),)]
    rows = db.fetchall_tuples("SELECT i FROM x ORDER BY i")
    assert rows != [(1,)]
    assert publish_snapshot_result(db, target) == "copied"
    assert db.publish_generation == generation + 1
    with duckdb.connect(str(target), read_only=True) as reader:
        assert reader.execute("SELECT i FROM x ORDER BY i").fetchall() == rows
    assert publish_snapshot_result(db, target) == "up_to_date"

@pytest.mark.parametrize("case", ["alias", "comment", "literal", "no_change", "script_abort", "step_abort"])
def test_r1_02_no_phantom_publication(desk, tmp_path, case):
    db, target = desk[0], tmp_path / "snapshot"
    db.execute("CREATE TABLE x(i INT PRIMARY KEY); CREATE SEQUENCE test_seq")
    assert publish_snapshot_result(db, target) == "copied"
    generation = db.publish_generation
    if case == "script_abort":
        with pytest.raises(duckdb.ConstraintException):
            db.execute("BEGIN; INSERT INTO x VALUES(1); INSERT INTO x VALUES(1); COMMIT")
    elif case == "step_abort":
        db.execute("BEGIN")
        db.execute("INSERT INTO x VALUES(400)")
        with pytest.raises(duckdb.ConstraintException):
            db.execute("INSERT INTO x VALUES(400)")
        db.execute("COMMIT")
    else:
        db.execute({"alias": "SELECT 1 AS query", "comment": "SELECT 42 /* nextval */",
                    "literal": "SELECT 'query(), nextval(), INSERT INTO x VALUES (3)'",
                    "no_change": "UPDATE x SET i=0 WHERE false; SELECT ';'; SELECT 1"}[case])
    assert db.fetch_scalar("SELECT count(*) FROM x") == 0
    assert db.publish_generation == generation
    assert publish_snapshot_result(db, target) == "up_to_date"
    assert db.fetch_scalar("SELECT nextval /* real function */ ('test_seq')") == 1
    assert publish_snapshot_result(db, target) == "copied"
    with pytest.raises(duckdb.ConstraintException):
        db.execute("INSERT INTO x VALUES(2); BEGIN; INSERT INTO x VALUES(2); COMMIT")
    assert publish_snapshot_result(db, target) == "copied"
    with duckdb.connect(str(target), read_only=True) as reader:
        assert reader.execute("SELECT i FROM x").fetchall() == [(2,)]
    assert db.fetch_scalar("UPDATE x SET i=3 WHERE false; SELECT ?", [8]) == 8
    assert publish_snapshot_result(db, target) == "up_to_date"

@pytest.fixture
def ingestion(desk, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "quant-worker"))
    from worker import market_ingestor

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return NOW.astimezone(tz)

    monkeypatch.setattr(market_ingestor, "datetime", Clock)
    monkeypatch.setattr(market_ingestor, "ensure_starter_directory", Mock())
    monkeypatch.setattr(market_ingestor, "sync_directory_if_stale", Mock(return_value={}))
    return market_ingestor

@pytest.mark.parametrize("case", ["empty", "recovered", "exception", "upstream"])
def test_r1_05_wide_updates_latest_observation(desk, ingestion, tmp_path, case, monkeypatch):
    db, cfg, rt, _ = desk
    adapter, path = svc.get_meoz_adapter(None), str(tmp_path / "published")
    rows = [dict(symbol=A, tradedate=DAY, close=10, vol=100)]
    adapter.query.side_effect = lambda name, **kw: rows if name == "daily" and case != "recovered" else []
    ingestion.run_market_ingest_once(db, cfg, publish_path=path)
    assert freshness.intraday_freshness(db, cfg).status == ("stale" if case == "recovered" else "live")
    notify = Mock()
    monkeypatch.setattr(rt, "publish_event", notify)

    def respond(name, **kwargs):
        if name != "daily":
            return []
        if case == "exception":
            raise RuntimeError("unavailable")
        if case == "upstream":
            raise svc.MeoZError("unavailable")
        return rows if case == "recovered" else []

    adapter.query.side_effect = respond
    if case == "exception":
        with pytest.raises(RuntimeError):
            ingestion.run_wide_backfill_once(db, cfg, publish_path=path)
        assert not any(c.args[0]["type"] == "snapshot_updated" for c in notify.call_args_list)
    else:
        result = ingestion.run_wide_backfill_once(db, cfg, publish_path=path)
        assert result["duckdb_published"]
        assert rt.get_json(MARKET)["receipt_id"] == result["window"]["receipt_id"]
        assert sum(c.args[0]["type"] == "snapshot_updated" for c in notify.call_args_list) == 1
    assert freshness.intraday_freshness(db, cfg).status == ("live" if case == "recovered" else "stale")
    assert bool(marks.verified_marks(db, [A], NOW)) == (case == "recovered")
    if case == "recovered":
        assert rt.get_json(MARKET)["receipt_id"] == rt.get_json(KEY)["receipt_id"]
        before = rt.get_json(MARKET)
        monkeypatch.setattr(svc, "_should_refresh_latest_td", lambda *a: (False, False))
        monkeypatch.setattr(svc, "get_recent_real_trade_dates", lambda **kw: ["2026-12-16", DAY])
        ingestion.run_market_ingest_once(db, cfg, publish_path=path)
        assert rt.get_json(MARKET) == before

@pytest.mark.parametrize("key,fields", [
    (MARKET, {"latest_requested": False, "reason": "history_only", "accepted": 0}),
    (MARKET, {"receipt_count": 2}), (MARKET, {"receipt_id": "x"}),
    (MARKET, {"responded_at": NOW.timestamp()-600}), (MARKET, {"verified_symbols": []}),
    (MARKET, {"reason": "upstream_error"}), (MARKET, {"accepted": 0}),
    (KEY, {"receipt_count": 2, "accepted": 0, "verified_symbols": []}),
    (KEY, {"verified_symbols": [A]}), (KEY, {"latest_requested": False}),
    (MARKET, {"quotes_observed_at": NOW.isoformat(), "responded_at": NOW.timestamp()-60}),
    (MARKET, {"quotes_observed_at": NOW.isoformat(), "requested_at": NOW.timestamp()+1}),
    (MARKET, {"quotes_observed_at": NOW.isoformat(), "verified_symbols": []}),
])
def test_r1_06_mixed_metadata_is_not_legacy(desk, key, fields):
    db, cfg, rt, _ = desk
    os.utime(db.db_path, (NOW.timestamp(), NOW.timestamp()))
    rt.set_json(key, dict(trade_date=DAY, synced=True, ts=NOW.timestamp(), updated_at=NOW.isoformat(),
                          daily_days_fetched=1, **fields))
    assert freshness.intraday_freshness(db, cfg).status == "stale"

def test_r1_06_heartbeat_cannot_invent_missing_response(desk, ingestion):
    db, cfg, rt, _ = desk
    window = dict(synced=True, latest_trade_date=DAY, latest_requested=True, daily_days_fetched=1,
                  receipt_count=3, accepted=1, requested_at=NOW.timestamp()-660, responded_at=NOW.timestamp()-600,
                  receipt_id="current")
    ingestion._heartbeat(cfg, window, "up_to_date", NOW)
    assert rt.get_json(MARKET)["quotes_observed_at"] is None
    assert rt.get_json(MARKET)["synced"] is False
    assert freshness.intraday_freshness(db, cfg).status == "stale"

def test_r1_07_missing_receipts_cannot_fall_through_to_another_file(desk, tmp_path, monkeypatch):
    db, _, rt, batch = desk
    target = tmp_path / "legacy"
    with duckdb.connect(str(target)) as legacy:
        legacy.execute("""CREATE TABLE screener_daily_snapshot AS
            SELECT ?::DATE trade_date, ? symbol, 'old' AS name,10.0 AS close,0 AS pct_chg,1 AS vol""", [DAY, A])
    batch([A], 20)
    batch([B], 30)
    rt.set_json(KEY, dict(ts=NOW.timestamp(), trade_date=DAY, is_closed_final=False, verified_symbols=[A]))
    reader = DuckDBClient(target, DEFAULT_SCHEMA_PATH, read_only=True)
    started, release = threading.Event(), threading.Event()
    query = reader.fetchall_dicts

    def intercept(sql, args):
        try:
            return query(sql, args)
        except duckdb.CatalogException:
            started.set()
            assert release.wait(5)
            raise

    try:
        assert marks.verified_marks(reader, [A], NOW)[A]["price"] == 10
        monkeypatch.setattr(reader, "fetchall_dicts", intercept)
        with ThreadPoolExecutor(1) as threads:
            pending = threads.submit(marks.verified_marks, reader, [A], NOW)
            try:
                assert started.wait(5)
                assert publish_duckdb_snapshot(db, target)
                reader.check_published_snapshot(force=True)
                assert reader.fetch_scalar("SELECT count(*) FROM market_feed_receipts") == 2
            finally:
                release.set()
            assert pending.result(timeout=5) == {}
        assert marks.verified_marks(reader, [A], NOW) == {}
    finally:
        reader.close()

def test_r1_05_freshness_observes_the_later_committed_receipt(desk):
    db, cfg, rt, batch = desk
    empty = batch([])
    failure = dict(trade_date=DAY, receipt_id=empty["receipt_id"], receipt_count=1,
                   synced=False, quotes_observed_at=None, accepted=0, latest_requested=True)
    rt.set_json(MARKET, failure)
    batch([A])
    # A reader may observe the newer daily metadata before the matching heartbeat.
    assert freshness.intraday_freshness(db, cfg).status == "live"
    rt.set_json(MARKET, {**failure, "receipt_count": 3})
    assert freshness.intraday_freshness(db, cfg).status == "stale"
    rt.set_json(MARKET, {**failure, "receipt_count": 2})
    assert freshness.intraday_freshness(db, cfg).status == "stale"

@pytest.mark.parametrize("sql", [
    "WITH q(update) AS (VALUES(1)) SELECT * FROM q", "WITH q(merge) AS (VALUES(1)) SELECT * FROM q",
    "SELECT sum(merge) FROM (SELECT 1 AS merge)", "SELECT sum(update) FROM (SELECT 1 AS update)",
    "SELECT sum(insert) FROM (SELECT 1 AS insert)", "SELECT count(delete) FROM (SELECT 1 AS delete)",
    "WITH q AS (UPDATE x SET i=2 WHERE false RETURNING *) SELECT * FROM q",
    "WITH q AS (UPDATE x SET i=2 WHERE i>5 RETURNING *) SELECT count(*) FROM q",
    "UPDATE x SET i=0 WHERE i=?",
])
def test_r2_02_no_phantom_dml(desk, tmp_path, sql):
    db, target = published(desk, tmp_path)
    before = db.publish_generation
    if "?" in sql:
        db.executemany(sql, [(2,), (3,)])
    else:
        db.fetchall_tuples(sql)
    assert db.publish_generation == before
    assert publish_snapshot_result(db, target) == "up_to_date"
    assert db.fetchall_tuples("WITH q AS (UPDATE x SET i=2 RETURNING *) SELECT * FROM q WHERE false") == []
    assert publish_snapshot_result(db, target) == "copied"
    db.executemany("UPDATE x SET i=8 WHERE i=?", [(2,), (3,)])
    assert publish_snapshot_result(db, target) == "copied"
    with duckdb.connect(str(target), read_only=True) as reader:
        assert reader.execute("SELECT * FROM x").fetchall() == [(8,)]

@pytest.mark.parametrize("sql", ["SELECT * FROM cause", "SELECT q()",
                                 "INSERT INTO vals(k) VALUES (1) ON CONFLICT DO NOTHING"])
def test_r2_13_implicit_sequence(desk, tmp_path, sql):
    db, target = desk[0], tmp_path / "snapshot"
    db.execute("""CREATE SEQUENCE sq; CREATE VIEW cause AS SELECT nextval('sq') AS n;
               CREATE MACRO q() AS nextval('sq');
               CREATE TABLE vals(k INT PRIMARY KEY,c BIGINT DEFAULT nextval('sq')); INSERT INTO vals(k) VALUES(1)""")
    assert publish_snapshot_result(db, target) == "copied"
    before = db.publish_generation
    result = db.fetchall_tuples(sql)
    assert result == ([(0,)] if "INSERT" in sql else [(2,)])
    assert db.publish_generation == before + 1
    assert publish_snapshot_result(db, target) == "copied"
    state = "SELECT last_value FROM duckdb_sequences() WHERE sequence_name='sq'"
    with duckdb.connect(str(target), read_only=True) as reader:
        assert reader.execute(state).fetchone() == (2,)
    db.execute("BEGIN; SELECT * FROM cause; ROLLBACK")
    assert publish_snapshot_result(db, target) == "up_to_date"
    db.close()
    with duckdb.connect(str(db.db_path), read_only=True) as reopened:
        assert reopened.execute(state).fetchone() == (2,)

@pytest.mark.parametrize("keys", ["market", "none", "screener", "both"])
def test_r2_05_published_failure_overrides_stale_cache(desk, ingestion, tmp_path, monkeypatch, keys):
    db, cfg, rt, _ = desk
    target, adapter = tmp_path / "reader", svc.get_meoz_adapter(None)
    rows = [dict(symbol=A, tradedate=DAY, close=10, vol=100)]
    adapter.query.side_effect = lambda name, **kw: rows if name == "daily" else []
    ingestion.run_market_ingest_once(db, cfg, publish_path=str(target))
    old = {key: rt.get_json(key) for key in (MARKET, KEY)}
    rows.clear()
    with monkeypatch.context() as patch:
        patch.setattr(rt, "set_json", Mock(return_value=False))
        result = ingestion.run_wide_backfill_once(db, cfg, publish_path=str(target))
        assert result["duckdb_published"] and not result["market_shared"]
    for key, name in [(MARKET, "market"), (KEY, "screener")]:
        if keys in ("both", name):
            rt.set_json(key, old[key])
        else:
            rt.delete_key(key)
    os.utime(target, (NOW.timestamp(), NOW.timestamp()))
    reader = DuckDBClient(target, DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        assert freshness.intraday_freshness(reader, cfg).status == "stale"
        rows.append(dict(symbol=B, tradedate=DAY, close=11, vol=100))
        ingestion.run_market_ingest_once(db, cfg, publish_path=str(target), publish_duckdb=False)
        assert reader.fetch_scalar("SELECT count(*) FROM market_feed_receipts") == 2
        assert freshness.intraday_freshness(reader, cfg).status == "live"
    finally:
        reader.close()

@pytest.mark.parametrize("fields", [
    {"publication": "failed"}, {"duckdb_ready": False}, {"is_closed_final": True},
    {"submitted": 0, "quotes_observed_at": NOW.isoformat()},
    {"submitted": 0, "accepted": 1, "quotes_observed_at": NOW.isoformat()},
    {"submitted": 1, "accepted": 2, "quotes_observed_at": NOW.isoformat()},
    {"updated_at": (NOW + timedelta(seconds=600)).isoformat()}, {"synced": False},
])
def test_r2_06_mixed_or_future_legacy(desk, fields):
    db, cfg, rt, _ = desk
    legacy = dict(trade_date=DAY, updated_at=NOW.isoformat(), synced=True, daily_days_fetched=1)
    rt.set_json(MARKET, {**legacy, **fields})
    if fields.get("synced") is False:
        rt.set_json(KEY, dict(trade_date=DAY, ts=NOW.timestamp()-30))
    assert freshness.intraday_freshness(db, cfg).status == "stale"
    rt.set_json(MARKET, {**legacy, "publication": "failed", "quotes_observed_at": NOW.isoformat()})
    assert freshness.intraday_freshness(db, cfg).status == "live"
    rt.set_json(MARKET, {**legacy, "updated_at": (NOW - timedelta(seconds=10)).isoformat(), "synced": False})
    rt.set_json(KEY, dict(trade_date=DAY, ts=NOW.timestamp()))
    assert freshness.intraday_freshness(db, cfg).status == "live"

def test_r2_06_screener_denied_sync(desk):
    db, cfg, rt, _ = desk
    rt.set_json(KEY, dict(trade_date=DAY, synced=False, ts=NOW.timestamp(), accepted=1, receipt_id="a",
                          receipt_count=1, quotes_observed_at=NOW.isoformat(), verified_symbols=[A]))
    assert freshness.intraday_freshness(db, cfg).status == "stale"

@pytest.mark.parametrize("partial", [{"publication": "failed"}, {"duckdb_ready": True},
                                     {"submitted": 0, "accepted": 1, "quotes_observed_at": NOW.isoformat()}])
def test_r2_06_heartbeat_requires_evidence(desk, ingestion, partial):
    db, cfg, rt, _ = desk
    window = dict(synced=True, latest_trade_date=DAY, daily_days_fetched=1)
    ingestion._heartbeat(cfg, {**window, **partial}, "failed", NOW)
    assert rt.get_json(MARKET)["synced"] is False
    assert freshness.intraday_freshness(db, cfg).status == "stale"
    ingestion._heartbeat(cfg, {**window, "quotes_observed_at": NOW.isoformat()}, "failed", NOW)
    assert rt.get_json(MARKET)["synced"] is True
    assert freshness.intraday_freshness(db, cfg).status == "live"

@pytest.mark.parametrize("api", ["execute", "fetchall_tuples", "transaction"])
def test_r3_01_outer_write(desk, tmp_path, api):
    db, target = published(desk, tmp_path)
    g = db.publish_generation
    prefix = "WITH a AS (UPDATE x SET i=i+2 WHERE false RETURNING *) "
    sql = prefix + "INSERT INTO x VALUES(99)"
    if api == "transaction":
        db.execute("BEGIN")
        db.execute(sql)
        assert db.publish_generation == g
        db.execute("COMMIT")
    else:
        assert getattr(db, api)(sql) == (None if api == "execute" else [(1,)])
    assert db.publish_generation == g + 1 and publish_snapshot_result(db, target) == "copied"
    assert db.fetchall_tuples(prefix + "INSERT INTO x SELECT 7 WHERE false") == [(0,)]
    assert db.fetchall_tuples(prefix + "INSERT OR IGNORE INTO x VALUES(1) RETURNING i") == []
    assert publish_snapshot_result(db, target) == "up_to_date"
    assert db.fetchall_tuples(prefix + "INSERT INTO x VALUES(0) RETURNING i") == [(0,)]
    assert publish_snapshot_result(db, target) == "copied"
    assert db.fetch_scalar("WITH a AS (DELETE FROM x WHERE i=1 RETURNING *) INSERT INTO x SELECT 7 WHERE false") == 0
    assert publish_snapshot_result(db, target) == "copied"
    db.close()
    for path in (db.db_path, target):
        with duckdb.connect(str(path), read_only=True) as reader:
            assert reader.execute("SELECT i FROM x ORDER BY i").fetchall() == [(0,), (99,)]

@pytest.mark.parametrize("sql", ["INSERT OR IGNORE INTO x VALUES(?)", "INSERT INTO x SELECT ? WHERE false",
                                 "INSERT INTO x VALUES(?) ON CONFLICT DO NOTHING",
                                 "INSERT INTO x VALUES(?) ON CONFLICT DO NOTHING RETURNING i"])
def test_r3_02_zero_batch(desk, tmp_path, sql):
    db, target = published(desk, tmp_path)
    db.executemany(sql, [(1,), (1,)])
    assert publish_snapshot_result(db, target) == "up_to_date"
    db.executemany("INSERT OR IGNORE INTO x VALUES(?)", [(2,), (1,)])
    assert publish_snapshot_result(db, target) == "copied"
    db.execute("CREATE SEQUENCE sq; CREATE TABLE z(k INT PRIMARY KEY,v BIGINT DEFAULT nextval('sq')); INSERT INTO z(k) VALUES(1)")
    assert publish_snapshot_result(db, target) == "copied"
    db.executemany("INSERT OR IGNORE INTO z(k) VALUES(?)", [(1,), (1,)])
    assert publish_snapshot_result(db, target) == "copied"
    with duckdb.connect(str(target), read_only=True) as reader:
        assert reader.execute("SELECT last_value FROM duckdb_sequences() WHERE sequence_name='sq'").fetchone() == (3,)
