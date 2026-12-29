"""Opt-in integration checks. Use disposable servers, never the application URLs."""

import os
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import duckdb
import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError, OperationalError

from app.config import DEFAULT_SCHEMA_PATH, get_settings
from app.domains.account import research_notes, research_receipts, research_shares, theses
from app.domains.admin.cycles import report
from app.domains.monitor import history, preferences
from app.domains.research import jobs, library, memory, queue, spec, workspace
from app.domains.research.response_schemas import ResearchReport
from app.domains.review import personal_trades, plan_facade, plan_versions
from app.domains.us_options.position_receipts import begin_order
from app.domains.us_options.positions_service import close_us_position, create_us_positions
from app.domains.us_options.schemas import UsPositionCloseRequest, UsPositionCreateRequest
from app.infra import research_quota, worker_commands
from app.infra.oltp_store import (
    _OLTP_CONFLICT_KEYS,
    OLTP_TABLES,
    DualLayerStorageClient,
    PostgresOLTPStore,
)
from app.infra.redis_client import RedisRuntime
from app.infra.redis_keys import llm_day_quota_key, llm_hour_quota_key
from app.storage.duckdb_client import DuckDBClient
from tests.test_sector_catalyst_edges import EDGE_CASES, assert_catalyst_edge

BASE = "0011_dual_engine_track"
HEAD = "0038_daily_focus_ai_verdicts"
NOW = datetime(2026, 5, 12, 10)
OWNER = str(uuid4())


@pytest.fixture
def pg(tmp_path, monkeypatch):
    target = os.getenv("PGC_TEST_POSTGRES_URL")
    if not target:
        pytest.skip("set PGC_TEST_POSTGRES_URL for PG16 integration")
    # A separate search path per test allows parallel workers and repeated runs.
    url = make_url(target).set(drivername="postgresql+psycopg")
    schema = "gov_" + uuid4().hex
    admin = create_engine(url)
    with admin.begin() as conn:
        assert conn.dialect.server_version_info[0] == 16
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
    scoped = url.update_query_dict({"options": "-csearch_path=" + schema})
    store = PostgresOLTPStore(scoped.render_as_string(hide_password=False))
    try:
        monkeypatch.setattr(get_settings(), "database_url", store.database_url)
        cfg = Config()
        cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
        command.upgrade(cfg, "head")
        path = tmp_path / "market.duckdb"
        with duckdb.connect(str(path)) as conn:
            conn.execute(DEFAULT_SCHEMA_PATH.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO stock_directory(symbol,code,name) VALUES ('600410.SH','600410','样本')")
            conn.execute("CREATE TABLE quotes AS SELECT 12 AS price")
        olap = DuckDBClient(path, DEFAULT_SCHEMA_PATH, read_only=True)
        try:
            yield DualLayerStorageClient(olap, store), cfg
        finally:
            olap.close()
    finally:
        store.close()
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


@pytest.fixture
def db(pg):
    return pg[0]


def test_migrations_and_conflict_keys(pg):
    db, cfg = pg
    store = db.oltp

    def tables():
        return {
            t
            for (t,) in store.fetchall_tuples(
                "SELECT table_name FROM information_schema.tables WHERE table_schema=current_schema()"
            )
        }

    assert db.read_only and db.fetch_scalar("SELECT price FROM quotes") == 12
    assert len(OLTP_TABLES) == 85
    assert set(_OLTP_CONFLICT_KEYS) == OLTP_TABLES <= tables()
    assert store.fetch_scalar("SELECT version_num FROM alembic_version") == HEAD
    inspector = inspect(store._engine)
    for table, keys in _OLTP_CONFLICT_KEYS.items():
        assert tuple(inspector.get_pk_constraint(table)["constrained_columns"]) == keys, table
    command.downgrade(cfg, BASE)
    assert store.fetch_scalar("SELECT version_num FROM alembic_version") == BASE
    removed = OLTP_TABLES - tables()
    assert len(removed) == 38
    # Simulate an interrupted installation with nullable columns and actual old rows.
    store.execute("ALTER TABLE user_risk_book ADD COLUMN revision BIGINT")
    store.execute(
        "INSERT INTO user_risk_book(user_id,slots_json,trade_logs_json) VALUES (?, '[]', '[]')", [OWNER]
    )
    store.execute("ALTER TABLE us_option_positions ADD COLUMN entry_note VARCHAR(512)")
    store.execute(
        """INSERT INTO us_option_positions
        (position_id,user_id,underlying,contract_symbol,option_type,strike,expiration,side,entry_price)
        VALUES ('old',?,'SPY','SPY270115C00600000','CALL',600,'2027-01-15','BUY',1)""",
        [OWNER],
    )
    command.upgrade(cfg, "head")
    assert OLTP_TABLES <= tables()
    assert store.fetch_scalar("SELECT version_num FROM alembic_version") == HEAD
    assert db.fetch_scalar("SELECT revision FROM user_risk_book") == 0
    assert db.fetch_scalar("SELECT entry_note FROM us_option_positions") == ""
    inspector.clear_cache()
    for table, name in [("user_risk_book", "revision"), ("us_option_positions", "entry_note")]:
        assert not next(c for c in inspector.get_columns(table) if c["name"] == name)["nullable"]
    indexes = {i["name"]: i for i in inspector.get_indexes("user_research_notes")}
    assert indexes["ix_research_notes_owner"]["column_names"] == ["user_id", "created_at"]
    share = indexes["ix_research_notes_direct_share"]
    assert share["unique"] and "IS NOT NULL" in share["dialect_options"]["postgresql_where"]
    for table in removed:
        columns = inspector.get_columns(table)
        local = db.olap.fetchall_tuples(
            "SELECT column_name,is_nullable='YES' FROM information_schema.columns WHERE table_name=? ORDER BY ordinal_position",
            [table],
        )
        assert [(column["name"], column["nullable"]) for column in columns] == local, table
        for column in columns:
            if column["name"] == "user_id":
                assert column["type"].length == 64


def test_books_savepoints_and_row_locks(db):
    for table, suffix, params in [
        ("user_trade_journal", "account,seq", ["actual", 1]),
        ("user_us_journal", "book_id,seq", ["broker", 1]),
        ("user_capital_events", "revision", [1]),
    ]:
        sql = f"INSERT OR REPLACE INTO {table} (user_id,{suffix},payload) VALUES (?,{'?,' * len(params)}?)"
        for payload in ("first", "second"):
            db.execute(sql, [OWNER, *params, payload])
        assert db.fetchall_tuples(f"SELECT payload FROM {table} WHERE user_id=?", [OWNER]) == [("second",)]
    lock = "SELECT payload FROM user_capital_events WHERE user_id=? FOR UPDATE"
    with db.oltp_transaction() as tx:
        assert tx.fetch_scalar(lock, [OWNER]) == "second"
        with pytest.raises(OperationalError) as exc:
            db.fetch_scalar(lock + " NOWAIT", [OWNER])
        assert exc.value.orig.sqlstate == "55P03"
        with pytest.raises(IntegrityError), tx.oltp_transaction() as inner:
            inner.execute("DELETE FROM user_us_journal")
            inner.execute(
                "INSERT INTO user_capital_events(user_id,revision,payload) VALUES (?,0,'bad')", [OWNER]
            )
        assert tx.fetch_scalar("SELECT count(*) FROM user_us_journal") == 1
        with tx.oltp_transaction() as inner:
            inner.execute("UPDATE user_capital_events SET payload='committed'")
    assert db.fetch_scalar(lock + " NOWAIT", [OWNER]) == "committed"
    with pytest.raises(ValueError), db.oltp_transaction() as tx:
        with tx.oltp_transaction() as inner:
            inner.execute("DELETE FROM user_trade_journal")
        raise ValueError
    assert db.fetch_scalar("SELECT count(*) FROM user_trade_journal") == 1


def test_us_position_receipt_and_close(db):
    request = UsPositionCreateRequest(
        request_id=uuid4().hex,
        underlying="SPY",
        occ_symbol="SPY270115C00600000",
        contracts=1,
        entry_price=2,
        review_note="open",
    )
    standalone = request.model_copy(update={"request_id": uuid4().hex})
    ids, ok = begin_order(db, OWNER, standalone, NOW)
    assert ok and begin_order(db, OWNER, standalone, NOW) == (ids, False)
    pid = create_us_positions(db, OWNER, request)["position_id"]
    assert create_us_positions(db, OWNER, request)["position_id"] == pid
    assert db.fetch_scalar("SELECT count(*) FROM us_option_positions") == 1
    close = UsPositionCloseRequest(exit_price=3, review_note="exit")
    assert close_us_position(db, OWNER, pid, close)["status"] == "CLOSED"
    assert db.fetch_scalar("SELECT entry_note FROM us_option_positions") == "open"
    with pytest.raises(HTTPException) as exc:
        close_us_position(db, OWNER, pid, close)
    assert exc.value.status_code == 409


def _member(db, uid, name):
    db.execute(
        "INSERT INTO users(user_id,username,display_name,password_hash) VALUES (?,?,?,'unused')",
        [uid, name, name],
    )


def test_addressed_notes_and_read_receipts(db):
    _member(db, OWNER, "author")
    _member(db, "reader", "member")
    _member(db, "other", "another")
    draft = theses.NoteDraft(symbol="600410.SH", title="测试", thesis="核验")
    first = research_notes.create_note(db, OWNER, draft)["notes"][0]["id"]
    second = research_notes.create_note(db, OWNER, draft)["notes"][0]["id"]
    request = research_shares.ShareRequest(
        scope="members",
        members=["member"],
        draft=research_shares.ShareDraft(title="公开标题", summary="限定分享"),
    )
    research_shares.change(db, OWNER, first, request)
    (shared,) = research_shares.visible(db, "reader", audience="direct")
    assert shared["share_title"] == "公开标题"
    assert not research_shares.visible(db, "other")
    assert db.fetchall_tuples(
        """SELECT note_id,check_read_count FROM user_research_notes
        WHERE ?=ANY(direct_members) AND ?=ANY(direct_handles)""",
        ["reader", "member"],
    ) == [(first, 0)]
    with pytest.raises(IntegrityError):
        db.execute(
            "UPDATE user_research_notes SET direct_share_id=? WHERE note_id=?", [shared["share_id"], second]
        )
    research_shares.change(db, OWNER, first, research_shares.ShareRequest(draft=None))
    assert not research_shares.visible(db, "reader")
    research_notes.set_tracking(db, OWNER, first, research_notes.TrackRequest(active=True))
    db.execute(
        """UPDATE user_research_notes SET track_status='updated',track_evidence='核对',
                  track_date=?,check_count=2 WHERE note_id=?""",
        [NOW.date(), first],
    )
    updates = research_receipts.pending(db, OWNER, count_only=False)
    assert updates.total == 1
    receipt = research_receipts.Receipt(observations=updates.items)
    assert research_receipts.acknowledge(db, "other", receipt) == {"affected": 0}
    assert research_receipts.acknowledge(db, OWNER, receipt) == {"affected": 1}
    assert research_receipts.acknowledge(db, OWNER, receipt) == {"affected": 0}


def test_research_lifecycle(db):
    _member(db, OWNER, "author")
    key = uuid4().hex
    memory.apply(db, OWNER, memory.Statement(key=key, category="plan", content="观察"))
    memory.apply(db, OWNER, memory.Action(key=key, revision=1, action="delete", confirmed=True))
    assert memory.entries(db, OWNER) == []
    assert db.fetch_scalar("SELECT memory_id FROM user_issued_memory_keys WHERE user_id=?", [OWNER]) == key
    with pytest.raises(HTTPException) as exc:
        memory.apply(db, OWNER, memory.Statement(key=key, category="plan", content="重复"))
    assert exc.value.status_code == 409
    material = library.Material(key=key, title="资料", kind="text", body="待核实", confirmed=True)
    assert library.save(db, OWNER, material)["revision"] == 1
    scope = spec.Scope(
        symbols=["600410.SH"], question="核验资料", materials=[library.Ref(key=key, revision=1)]
    )
    expires = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    task = spec.Task(scope=scope, expires=expires)
    ticket = jobs.estimate(db, OWNER, task)["ticket"]
    submit = spec.Submit(key=key, proposal=task, ticket=ticket, confirmed=True)
    assert jobs.submit(db, OWNER, submit)["revision"] == 1
    assert jobs.submit(db, OWNER, submit)["revision"] == 1
    assert queue.run_once(db)
    assert not queue.run_once(db)
    details = workspace.details(db, OWNER, key)
    assert details["finished"] == 1 and details["spent"] == 0
    assert [b["status"] for b in details["bills"]] == ["delivered"]
    payload = workspace.report(db, OWNER, key)
    assert ResearchReport.model_validate(payload).model_dump(mode="json", exclude_unset=True) == payload
    assert payload["evidence"]["materials"][0]["excerpt"] == "待核实"
    (alert,) = history.inbox(db, OWNER, "CN_A", "unread", None)["items"]
    action = history.AlertAction(market="CN_A", action="useful", event_ids=[alert["id"]])
    assert history.handle_alerts(db, OWNER, action) == {"affected": 1}
    assert history.handle_alerts(db, OWNER, action) == {"affected": 0}
    assert (
        db.fetch_scalar("SELECT action FROM user_alert_actions WHERE event_id=?", [alert["id"]]) == "useful"
    )


def test_link_confirmed_plan_and_capture_fill(db):
    _member(db, OWNER, "member")
    db.execute(
        """INSERT INTO user_risk_book(user_id,slots_json,trade_logs_json)
        VALUES (?, '[{"symbol":"600410.SH","trig":10}]', '[]')""",
        [OWNER],
    )
    (slot,) = plan_facade.legacy_plans(db, OWNER)
    key = uuid4().hex
    event = plan_versions.ChangePlan(
        event={
            "plan_id": key,
            "revision": 0,
            "confirmed": True,
            "action": "save",
            "origin": slot["id"],
            "origin_version": slot["version"],
            "share_origin": True,
            "terms": {
                "symbol": slot["symbol"],
                "goal": "验证需求",
                "invalidation": "订单取消",
                "primary": 0,
                "scenarios": [{"label": "观察", "conditions": ["公告"], "response": "核对"}],
            },
        }
    )
    plan_facade.commit_plan(db, OWNER, event)
    (confirmed,) = plan_facade.journal_plans(db, OWNER)
    assert confirmed["shared_entries"][0]["id"] == "slot:0"
    assert db.fetch_scalar("SELECT count(*) FROM user_plan_measures WHERE plan_id=?", [key]) == 1
    change = personal_trades.ChangeRequest(
        account="actual",
        revision=0,
        event={
            "kind": "fill",
            "symbol": slot["symbol"],
            "at": "2024-01-10T10:00",
            "name": "样本",
            "side": "buy",
            "price": "10",
            "quantity": 100,
            "fee": "0",
            "plan": confirmed["id"],
            "plan_version": confirmed["version"],
        },
    )
    personal_trades.load_journal(db, OWNER, "actual", change)
    book = personal_trades.load_journal(db, OWNER, "actual")
    assert book["cost"] == 1000 and book["fills"][0]["plan_snapshot"]["book"]["revision"] == 1
    assert not personal_trades.load_journal(db, OWNER, "paper")["fills"]
    policy = preferences.PreferenceChange(market="CN_A", revision=0, action="quiet", minutes=15)
    assert preferences.change_preferences(db, OWNER, policy)["revision"] == 1
    with pytest.raises(HTTPException) as stale:
        preferences.change_preferences(db, OWNER, policy)
    assert stale.value.status_code == 409


def test_member_cycles_alerts_and_plans(db):
    db.execute(
        "INSERT INTO users(user_id,username,display_name,password_hash) VALUES (?,'member','研究员','unused')",
        [OWNER],
    )
    db.execute("INSERT INTO user_plan_versions VALUES (?,'plan',1,'600410.SH','create','{}',?)", [OWNER, NOW])
    db.execute(
        """INSERT INTO user_plan_measures(user_id,plan_id,revision,generation,confirmed_at,recorded_at)
        VALUES (?,'plan',1,1,?,?)""",
        [OWNER, NOW, NOW],
    )
    db.execute("INSERT INTO user_alert_preferences VALUES (?,'CN_A',1,'{}',?)", [OWNER, NOW])
    db.execute(
        """INSERT INTO user_alert_history
        (user_id,market,event_id,fingerprint,symbol,priority,payload,first_at,last_at,hits)
        VALUES (?,'CN_A','e','f','600410.SH',1,'{}',?,?,3)""",
        [OWNER, NOW, NOW],
    )
    db.execute(
        """INSERT INTO user_alert_actions
        SELECT user_id,market,'a',event_id,symbol,'useful',last_at,hits,payload,NULL,?
        FROM user_alert_history WHERE user_id=?""",
        [NOW, OWNER],
    )
    db.execute("UPDATE user_alert_history SET feedback='useful' WHERE user_id=?", [OWNER])
    week = report(db, 1, NOW).weeks[0]
    assert (week.active, week.planned, week.confirmations, week.delivered, week.merged, week.useful) == (
        1,
        1,
        1,
        1,
        2,
        1,
    )
    assert db.fetch_scalar("SELECT hits FROM user_alert_actions") == 3
    assert db.fetch_scalar("SELECT revision FROM user_alert_preferences") == 1


@pytest.fixture
def redis():
    target = os.getenv("PGC_TEST_REDIS_URL")
    if not target:
        pytest.skip("set PGC_TEST_REDIS_URL for Redis 7 integration")
    rt = RedisRuntime(target)
    try:
        assert rt._sync_client.info("server")["redis_version"].startswith("7.")
        yield rt, rt._sync_client
    finally:
        rt.close()


def test_real_quota_receipts_and_expired_windows(redis):
    rt, client = redis
    owner = uuid4().hex
    hour, day = llm_hour_quota_key(owner), llm_day_quota_key(owner)
    try:
        for _ in range(2):
            assert research_quota.adjust(rt, owner, "a", "hold", 3, 4, 5) == "held"
        assert client.mget(hour, day) == ["3", "3"]
        assert research_quota.adjust(rt, owner, "b", "hold", 2, 4, 5) == "hour"
        assert research_quota.adjust(rt, owner, "b", "hold", 3, 10, 5) == "day"
        assert client.pexpiretime(hour) > 0
        client.pexpireat(hour, 1)
        assert client.get(hour) is None
        client.set(hour, 4, ex=60)
        for _ in range(2):
            assert research_quota.adjust(rt, owner, "a", "release", 3) == "released"
        assert client.mget(hour, day) == ["4", "0"]
        assert research_quota.adjust(rt, owner, "a", "hold", 1, 10, 10) == "released"
    finally:
        client.delete(hour, day, f"pgc:quota:research:{owner}:a", f"pgc:quota:research:{owner}:b")


def test_real_worker_queue_and_receipts(redis, monkeypatch):
    rt, client = redis
    prefix = "gov:" + uuid4().hex + ":"
    for name in ("QUEUE", "PREFIX", "RECENT", "WORKER_COMMANDS_CHANNEL"):
        monkeypatch.setattr(worker_commands, name, prefix + name)
    monkeypatch.setattr(worker_commands, "LIMIT", 1)
    try:
        cmd = worker_commands.dispatch(rt, "full_sync", {"detail": "private"})
        with pytest.raises(worker_commands.CommandUnavailable, match="排满"):
            worker_commands.dispatch(rt, "sync_directory")
        history = rt.command_history()
        assert history.shared and len(history.items) == 1
        assert history.items[0].state == "queued" and "private" not in history.model_dump_json()
        assert rt.pop_worker_command(0) == cmd
        assert rt.pop_worker_command(0) is None
        assert rt.record_command(cmd, "running", "执行中") and rt.record_command(cmd, "done", "已结束")
        (receipt,) = rt.command_history().items
        assert receipt.state == "done" and receipt.started_at and receipt.finished_at
        assert client.ttl(worker_commands.PREFIX + cmd["command_id"]) > 0
    finally:
        for key in client.scan_iter(match=prefix + "*"):
            client.delete(key)


def test_public_news_corrections_keep_the_original_clock(db, monkeypatch):
    from tests.test_public_news_versions import assert_public_versions

    assert_public_versions(db, monkeypatch)


@pytest.fixture
def news_writer(db, tmp_path):
    olap = DuckDBClient(tmp_path / "writer.duckdb", DEFAULT_SCHEMA_PATH)
    writer = DualLayerStorageClient(olap, PostgresOLTPStore(db.oltp.database_url))
    try:
        assert db.read_only and not writer.read_only
        before = sha256(db.db_path.read_bytes()).digest()
        yield writer
        assert sha256(db.db_path.read_bytes()).digest() == before
    finally:
        writer.close()


def test_pg_corrected_feed_and_sector_links(news_writer, monkeypatch):
    from tests.test_news_version_reconciliation import assert_corrected_search

    assert_corrected_search(news_writer, monkeypatch)


def test_pg_first_trusted_clock_seen_by_reader(db, news_writer, monkeypatch):
    from tests.test_news_version_reconciliation import assert_clock_repair

    assert_clock_repair(news_writer, monkeypatch, first_reader=db)


def test_pg_reader_first_correction_recovered_by_worker(db, news_writer, monkeypatch):
    from tests.test_news_version_reconciliation import assert_worker_recovery

    assert_worker_recovery(news_writer, db, monkeypatch)


async def test_pg_low_score_withdrawal_before_reconfirmation(db, news_writer, monkeypatch):
    from tests.test_news_version_reconciliation import assert_withdrawn_order

    await assert_withdrawn_order(news_writer, db, monkeypatch)


@pytest.mark.parametrize("mode", ["flip", "high", "local", "internal", "local_low", "match"])
async def test_pg_standalone_intraday_copy(db, news_writer, monkeypatch, mode):
    from tests.test_news_version_reconciliation import assert_intraday_copy

    await assert_intraday_copy(news_writer, db, monkeypatch, mode)


@pytest.mark.parametrize("mode", EDGE_CASES)
async def test_pg_sector_catalyst_edges(db, news_writer, monkeypatch, mode):
    await assert_catalyst_edge(news_writer, db, monkeypatch, mode)
