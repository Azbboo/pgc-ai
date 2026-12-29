"""A real close, the independent weekend scan, and post-commit recovery."""

import asyncio
import os
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.review.panoramic import focus_ai_freeze as freeze
from app.infra.oltp_store import DualLayerStorageClient, PostgresOLTPStore
from app.storage.duckdb_client import DuckDBClient

from worker import agent_scheduler
from worker import focus_ai_runner as runner

store = runner.store
DAY = "2026-12-14"
AT = datetime.fromisoformat(DAY + "T17:29:59+08:00")
SYM = "600001.SH"


@pytest.fixture
def db(monkeypatch):
    client = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    monkeypatch.setattr(runner.sessions, "now_cn", lambda: AT)
    yield client
    client.close()


def seed(db):
    db.execute(
        "INSERT INTO market_feed_receipts VALUES ('receipt',?,?,?,true,1,1,0,0,0,'[]')",
        [DAY, AT - timedelta(minutes=60), AT - timedelta(minutes=59)],
    )
    db.execute(
        """INSERT INTO screener_daily_snapshot
       (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
       VALUES (?,?,'金田样本',10,11,10,11,10,10,100,8)""",
        [DAY, SYM],
    )
    db.execute("INSERT INTO market_emotion_daily(trade_date,zt_cnt,up_cnt) VALUES(?,15,100)", [DAY])
    db.execute(
        "INSERT INTO market_pulse_daily VALUES (?,'12-14',3000,1,1,1,10000,50,5,70,4,1,30,60,'发酵','[]')", [DAY]
    )
    db.execute("INSERT INTO daily_valuation(trade_date,symbol,turnover_rate) VALUES(?,?,4)", [DAY, SYM])
    db.execute(
        "INSERT INTO stock_capital_flow_daily(trade_date,symbol,main_net_yi,source_flags) VALUES(?,?,1,'kp')",
        [DAY, SYM],
    )
    db.execute("INSERT INTO limit_pool_history(trade_date,symbol,name) VALUES(?,?,'金田样本')", [DAY, SYM])
    db.execute(
        """INSERT INTO intel_lhb_summary(trade_date,symbol,name,buy_yi,sell_yi,net_yi,updated_at)
                VALUES(?,?,'金田样本',.5,.5,0,?)""",
        [DAY, SYM, DAY + " 09:00:00"],
    )
    for side in ("BUY", "SELL"):
        for i in range(1, 6):
            db.execute(
                """INSERT INTO intel_lhb_seats
                (trade_date,symbol,side,seat_idx,seat_name,buy_yi,sell_yi,net_yi) VALUES (?,?,?,?,?,.1,.1,0)""",
                [DAY, SYM, side, i, f"营业部{i}"],
            )


@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_sample_cutoff_and_paired_seats(db, delta):
    seed(db)
    row = store.enqueue(db, DAY, "AUTO")
    at = AT + timedelta(seconds=delta + 1)
    if delta == 1:
        with pytest.raises(freeze.MissingInputs, match="PAST_CUTOFF"):
            asyncio.run(freeze.freeze(db, row, at, runner.latent_snapshot, Settings()))
    else:
        with freeze.read_snapshot(db) as tx:
            data = asyncio.run(freeze.freeze(tx, row, at, runner.latent_snapshot, Settings()))
        assert len(data["sources"]["seats"]) == 10 and data["trade_date"] == DAY
        assert not db.fetch_scalar("SELECT count(*) FROM agent_runs")
    db.execute("DELETE FROM intel_lhb_seats WHERE seat_idx=4 AND side='SELL'")
    with pytest.raises(freeze.MissingInputs, match="LHB_PARTIAL"):
        freeze.coverage(db, DAY, at)


def test_amount_covers_both_sides_without_assuming_one_sided_trades(db):
    seed(db)
    # Each side lists five different seats. A seller can also have purchased shares.
    db.execute("UPDATE intel_lhb_seats SET seat_name='卖方'||seat_idx WHERE side='SELL'")
    db.execute("UPDATE intel_lhb_summary SET buy_yi=1,sell_yi=1")
    assert len(freeze.coverage(db, DAY, AT)["seats"]) == 10
    db.execute("UPDATE intel_lhb_summary SET buy_yi=1.2")
    with pytest.raises(freeze.MissingInputs, match="LHB_PARTIAL"):
        freeze.coverage(db, DAY, AT)


def test_incomplete_never_publishes_and_weekend_queue_survives(db, monkeypatch):
    run = store.enqueue(db, DAY, "AUTO")
    mocked = AsyncMock(side_effect=AssertionError("no model"))
    monkeypatch.setattr(runner, "judge", mocked)
    for hour, expected in [(18, "WAIT_INPUTS"), (20, "FAILED")]:
        now = AT.replace(hour=hour)
        assert asyncio.run(runner.process(db, None, run["run_id"], now)) == expected
    assert not store.published(db, DAY)
    replay = store.enqueue(db, DAY, "REPLAY", "x")
    saturday = AT + timedelta(days=5)
    scheduler = agent_scheduler.UnifiedAgentScheduler(db, Settings())
    assert scheduler.tick_once(saturday) == []
    assert store.find(db, replay["run_id"])["status"] == "FAILED"
    mocked.assert_not_awaited()


def test_pg_atomic_freeze_empty_close_and_resumable_sync(db, monkeypatch):
    url = os.environ.get("S66D_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires disposable PostgreSQL 16 database")
    from sqlalchemy.engine import make_url

    parsed = make_url(url)
    assert parsed.database == "s66d_empty" and parsed.host == "127.0.0.1" and parsed.port != 5432 and not parsed.query
    pg = PostgresOLTPStore(url)
    dual = DualLayerStorageClient(db, pg)
    assert pg.fetch_scalar("select current_database()") == "s66d_empty"
    seed(db)
    row = store.enqueue(dual, DAY, "AUTO")
    try:
        with freeze.read_snapshot(dual) as tx:
            data = asyncio.run(freeze.freeze(tx, row, AT, runner.latent_snapshot, Settings()))
        assert not data["pool"]
        owner = store.claim(dual, row["run_id"])
        store.bind_input(dual, owner, data)
        # Expire the lease before the worker has issued any call.
        pg.execute(f"UPDATE daily_focus_ai_runs SET lease_until={store.CLOCK} WHERE run_id=?", [row["run_id"]])
        now = AT.replace(hour=18)
        monkeypatch.setattr(runner.sessions, "now_cn", lambda: now)
        monkeypatch.setattr(runner.slot_effects, "current_close", lambda *args: True)
        sync = Mock(side_effect=[RuntimeError("after commit"), {"users_failed": 0}])
        monkeypatch.setattr(runner, "sync_active_users_after_postmarket", sync)
        with pytest.raises(RuntimeError, match="after commit"):
            asyncio.run(runner.process(dual, Settings(), row["run_id"], now))
        before = store.find(dual, row["run_id"])
        assert before["published_at"] and before["post_commit_effects_status"] == "PENDING"
        assert before["candidate_count"] == 0 and not before["call_started_at"]
        assert pg.fetch_scalar("SELECT count(*) FROM agent_daily_briefs WHERE run_id=?", [row["agent_run_id"]]) == 1
        for _ in range(2):
            asyncio.run(runner.drain(dual, None, now))
        after = store.find(dual, row["run_id"])
        assert after.pop("post_commit_effects_status") == "DONE"
        before.pop("post_commit_effects_status")
        assert after == before and sync.call_count == 2
        replay = store.enqueue(dual, DAY, "REPLAY", "offline")
        asyncio.run(runner.drain(dual, None, now + timedelta(days=5)))
        assert store.poll(dual, replay["run_id"])["result"]["tier_a"] == []
        assert store.published(dual, DAY)["run_id"] == row["run_id"]
    finally:
        for table in ("agent_daily_briefs", "intel_agent_picks", "intel_agent_catalysts", "agent_runs"):
            pg.execute("DELETE FROM " + table + " WHERE run_id=?", [row["agent_run_id"]])
        pg.execute("DELETE FROM daily_focus_ai_runs WHERE trade_date=?", [DAY])
        pg._engine.dispose()
