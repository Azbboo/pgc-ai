"""Real PostgreSQL concurrency (explicit disposable instance) and local transactional fallback."""

import copy
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.market import sessions
from app.domains.review.panoramic import focus_ai_store as store
from app.domains.review.panoramic import service
from app.domains.review.panoramic.focus_ai_judge import fallback, judge
from app.domains.review.panoramic.focus_ai_ranker import candidates
from app.domains.review.panoramic.focus_qualification import quota_policy
from app.domains.review.panoramic.offline_fallback import _build_offline_panoramic
from app.infra.oltp_store import DualLayerStorageClient, PostgresOLTPStore
from app.storage.duckdb_client import DuckDBClient
from tests.test_review_briefing_camps import DAY, SYM
from tests.test_review_briefing_camps import db as db

NOW = datetime.fromisoformat(DAY + "T17:45:00+08:00")


@pytest.fixture()
def pg(monkeypatch):
    url = os.environ.get("S66D_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires disposable S66D PostgreSQL 16 database")
    parsed = make_url(url)
    assert parsed.host == "127.0.0.1" and parsed.database == "s66d_empty" and parsed.port != 5432 and not parsed.query
    engine = PostgresOLTPStore(url)
    assert engine.fetch_scalar("select current_database()") == "s66d_empty"
    assert engine.fetch_scalar("show server_version").startswith("16.")
    monkeypatch.setattr(sessions, "now_cn", lambda: NOW)
    try:
        yield engine
    finally:
        for name in ("daily_focus_ai_verdicts", "daily_focus_ai_runs"):
            engine.execute(
                f"DELETE FROM {name} WHERE trade_date=?"
                if name.endswith("runs")
                else f"DELETE FROM {name} WHERE run_id IN (SELECT run_id FROM daily_focus_ai_runs WHERE trade_date=?)",
                [DAY],
            )
        engine._engine.dispose()


def manifest(db, empty=False):
    data = _build_offline_panoramic(db, DAY)
    policy = quota_policy("start", "BULL")
    facts = {SYM: dict(symbol=SYM, name="样本", industry="行业", close=15, pct_chg=4, amount_yi=8, lanes=["C"])}
    return dict(
        trade_date=DAY,
        observed_at=DAY + "T09:29:59Z",
        review=data,
        lines=[],
        rules=store.RULES,
        prompt=store.PROMPT,
        base=dict(
            quota_policy=policy,
            soft_warning_symbols=[],
            hard_blocked_symbols=[],
            blocked_symbols=[],
            avoid_zone=[],
            risk_version=2,
        ),
        pool=candidates({} if empty else facts, policy),
    )


def running(db, kind="AUTO"):
    rid = store.enqueue(db, DAY, kind, "x")["run_id"]
    return store.claim(db, rid)


def test_pg_two_connections_single_claim_and_bad_rows(pg):
    rid = store.enqueue(pg, DAY, "AUTO")["run_id"]
    assert store.enqueue(pg, DAY, "AUTO")["run_id"] == rid
    gate = threading.Barrier(2)

    def contender():
        gate.wait(timeout=3)
        return store.claim(pg, rid)

    with ThreadPoolExecutor(2) as pool:
        grants = list(pool.map(lambda _: contender(), range(2)))
    assert len([g for g in grants if g]) == 1
    with pytest.raises(IntegrityError):
        pg.execute(
            """INSERT INTO daily_focus_ai_runs
           (run_id,trade_date,kind,request_key,agent_run_id,status,created_at,cutoff_at,ruleset_version,prompt_version)
           SELECT 'duplicate',trade_date,kind,request_key,'other','QUEUED',created_at,cutoff_at,ruleset_version,prompt_version
           FROM daily_focus_ai_runs WHERE run_id=?""",
            [rid],
        )
    for tier, rank, verdict in [
        ("A", None, None),
        ("C", 19, None),
        ("RESERVE", 1, None),
        ("A", 1, "REJECT"),
        ("REJECTED", None, None),
    ]:
        with pytest.raises(IntegrityError):
            pg.execute(
                """INSERT INTO daily_focus_ai_verdicts
                (run_id,symbol,name,quant_tier,quant_rank,final_tier,final_rank,ai_verdict)
                VALUES(?,?,'甲','A',1,?,?,?)""",
                [rid, SYM, tier, rank, verdict],
            )
    with pytest.raises(IntegrityError):
        pg.execute("UPDATE daily_focus_ai_runs SET candidate_count=19 WHERE run_id=?", [rid])
    with pytest.raises(HTTPException) as busy:
        store.enqueue(pg, DAY, "MANUAL", "request")
    assert busy.value.status_code == 409


async def test_pg_waiter_expires_takeover_and_no_double_charge(pg, db):
    row = running(pg)
    rid = row["run_id"]
    data = manifest(db)
    store.bind_input(pg, row, data)
    pg.execute(f"UPDATE daily_focus_ai_runs SET lease_until={store.CLOCK}+interval '0.45 second' WHERE run_id=?", [rid])
    with ThreadPoolExecutor(1) as worker:
        with pg.oltp_transaction() as holder:
            store.find(holder, rid, lock=True)
            result = worker.submit(store.mark_call, pg, row)
            time.sleep(0.15)
            assert not result.done()
            time.sleep(0.45)
        with pytest.raises(store.LostLease):
            result.result(timeout=3)
    assert not store.find(pg, rid)["call_started_at"]
    row2 = store.claim(pg, rid)
    assert row2["claim_no"] == 2
    with pytest.raises(store.LostLease):
        store.mark_call(pg, row)
    assert store.mark_call(pg, row2)
    with pytest.raises(store.LostLease):
        store.mark_call(pg, row2)
    pg.execute(f"UPDATE daily_focus_ai_runs SET lease_until={store.CLOCK} WHERE run_id=?", [rid])
    row3 = store.claim(pg, rid)
    rejected = await judge(pg, row3, data, None)
    assert rejected["status"] == "DEGRADED" and rejected["code"] == "INTERRUPTED_UNKNOWN_OUTCOME"
    assert not rejected["rows"][0].get("ai_verdict")
    with pytest.raises(store.LostLease):
        store.mark_call(pg, row3)


def test_duck_serial_atomic_offline_and_readonly(db, tmp_path):
    row = running(db, "REPLAY")
    data = manifest(db)
    store.bind_input(db, row, data)
    assert not store.claim(db, row["run_id"])
    with pytest.raises(store.LostLease):
        store.mark_call(db, row)
    bad = fallback(data)
    bad["rows"][0]["final_rank"] = 2
    with pytest.raises(ValueError, match="RANK_OR_CAP"):
        store.publish(db, row, data, bad)
    store.publish(db, row, data, fallback(data))
    result = store.poll(db, row["run_id"])
    assert result["offline_only"] and result["result"]["tier_c"][0]["symbol"] == SYM
    assert "09:25" in result["result"]["tier_c"][0]["watch_anchor"]
    assert not store.published(db, DAY)
    file = tmp_path / "cold.duckdb"
    DuckDBClient(str(file), DEFAULT_SCHEMA_PATH).close()
    cold = DuckDBClient(str(file), DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        with pytest.raises(PermissionError):
            store.enqueue(cold, DAY, "REPLAY", "x")
    finally:
        cold.close()


def seed_agent(tx, row):
    tx.execute(
        """INSERT INTO agent_runs(run_id,owner_user_id,market,trade_date,run_kind,status,started_at,finished_at)
        VALUES (?,'','CN_A',?,'SCHEDULED_POSTMARKET','COMPLETED',?,?)""",
        [row["agent_run_id"], DAY, row["cutoff_at"], row["cutoff_at"]],
    )


@pytest.mark.parametrize("empty,code", [(False, ""), (True, ""), (False, "CONTENT_REJECTED")])
def test_pg_publish_atomic_two_readers_and_asof(pg, db, monkeypatch, empty, code):
    data = manifest(db, empty)

    class Cache:
        values = {}

        def get_json(self, key):
            return self.values.get(key)

        def set_json(self, key, value, **kwargs):
            self.values[key] = copy.deepcopy(value)

    monkeypatch.setattr(service, "get_redis_runtime", lambda _: Cache())
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda _: False)
    monkeypatch.setattr(type(db), "snapshot_version", property(lambda _: "ro:fixture"))
    readers = [DualLayerStorageClient(db, pg), DualLayerStorageClient(db, PostgresOLTPStore(pg.database_url))]

    def get(reader, **kwargs):
        return service.get_hotmoney_panoramic_review(reader, DAY, Settings(), projection="public", **kwargs)[
            "focus_watchlist"
        ]

    monkeypatch.setattr(sessions, "now_cn", lambda: NOW.replace(hour=16))
    for reader in readers:
        assert get(reader)["ai_judge"]["status"] == "NOT_PUBLISHED"
    monkeypatch.setattr(sessions, "now_cn", lambda: NOW)
    assert not get(readers[0])["tier_c"]
    row = running(readers[0])
    store.bind_input(readers[0], row, data)
    result = fallback(data, code)
    sentinel = "模型哨兵甲乙"
    if not empty and not code:
        result["rows"][0].update(
            ai_verdict="KEEP",
            requested_tier="C",
            decision_code="QUALIFIED",
            mainline_role="核心观察",
            catalyst_grade="WEAK_NOISE",
            verdict_reason=sentinel,
            invalidation="跌破失效",
        )

    def rollback(tx):
        seed_agent(tx, row)
        raise RuntimeError("crash")

    try:
        with pytest.raises(RuntimeError, match="crash"):
            store.publish(readers[0], row, data, result, rollback)
        assert not pg.fetch_scalar("SELECT count(*) FROM agent_runs WHERE run_id=?", [row["agent_run_id"]])
        assert not store.published(readers[1], DAY)
        store.publish(readers[0], row, data, result, lambda tx: seed_agent(tx, row))
        for reader in readers:
            focus = get(reader)
            assert focus["ai_judge"]["status"] == result["status"]
            assert len(focus["tier_c"]) == int(not empty)
            assert (sentinel in str(focus)) == (not empty and not code)
            assert sentinel not in str(service.get_hotmoney_panoramic_review(reader, DAY, Settings()))
            from app.domains.trading_agent.copilot_bridge import build_unified_daily_review_prompt

            prompt = build_unified_daily_review_prompt(reader, "", DAY, base_system_prompt="复盘")
            assert sentinel not in str(prompt) and "usage_summary_json" not in str(prompt)
        t = NOW.astimezone(UTC)
        assert get(readers[1], view_as_of=t - timedelta(seconds=1))["ai_judge"]["status"] == "UNARCHIVED"
        assert get(readers[1], view_as_of=t)["ai_judge"]["status"] == result["status"]
        assert any("NO_RUN" in k for k in Cache.values) and any(row["run_id"] in k for k in Cache.values)
        assert store.find(pg, row["run_id"])["post_commit_effects_status"] == "PENDING"
        manual = store.enqueue(pg, DAY, "MANUAL", "same")
        assert manual["run_id"] == store.enqueue(pg, DAY, "MANUAL", "same")["run_id"]
        assert manual["agent_run_id"] is None
    finally:
        pg.execute("DELETE FROM agent_runs WHERE run_id=?", [row["agent_run_id"]])
        readers[1].oltp._engine.dispose()


@pytest.mark.parametrize("downgrade", [True, False])
def test_real_pg_ledger_and_pick_rollback(pg, db, downgrade):
    from app.domains.trading_agent.brief_records import publish_scheduled
    from app.domains.trading_agent.funnel_engine import apply_focus

    row = running(pg)
    data = manifest(db)
    store.bind_input(pg, row, data)
    rid = row["agent_run_id"]
    result = fallback(data, "NO_KEY")
    pick = dict(
        pick_id="pk_" + rid,
        market="CN_A",
        catalyst_id="",
        symbol=SYM,
        name="样本",
        industry="行业",
        style_mode="short_mainline",
        grade="S",
        composite_score=91,
        quant_score=90,
        catalyst_score=70,
        conviction_summary="观察",
        bull_points=[],
        risk_counterpoints=[],
        quant_facts={"price": 15},
        strike_low=14,
        strike_high=15,
        stop_price=13,
        target_price=18,
        rr_ratio=2,
        atlas_track_key="",
        atlas_part_id="",
        arbitration_rule_id="",
        auto_sync_eligible=True,
    )
    if downgrade:
        result["status"] = "COMPLETED"
        result["rows"][0].update(
            ai_verdict="REJECT",
            decision_code="WEAK_NOISE",
            mainline_role="伪核心杂毛",
            catalyst_grade="WEAK_NOISE",
            verdict_reason="没有独立证据",
            invalidation="等待核实",
            final_tier="REJECTED",
            final_rank=None,
        )
    apply_focus([pick], result["rows"], row["run_id"])
    funnel = dict(
        picks=[pick],
        market_gate=dict(emotion_stage="发酵"),
        context=dict(slot_kind="POSTMARKET_1730"),
        catalysts=[],
        report={},
        brief_title="收盘",
        brief_summary="核实",
        engine_mode="量化规则视图",
        model_tier="ENGINE_B",
    )

    def save(tx):
        publish_scheduled(tx, row, funnel, demo=False)

    def fail(tx):
        save(tx)
        raise RuntimeError("power loss")

    tables = ("agent_decision_ledger", "agent_daily_briefs", "intel_agent_picks", "agent_runs")

    def counts():
        return [pg.fetch_scalar(f"SELECT count(*) FROM {table} WHERE run_id=?", [rid]) for table in tables]

    try:
        with pytest.raises(RuntimeError, match="power loss"):
            store.publish(pg, row, data, result, fail)
        assert counts() == [0] * 4 and not store.published(pg, DAY)
        store.publish(pg, row, data, result, save)
        assert counts() == [int(not downgrade), 1, 1, 1]
        assert pg.fetch_scalar("SELECT grade FROM intel_agent_picks WHERE run_id=?", [rid]) == (
            "B" if downgrade else "S"
        )
        assert store.published(pg, DAY)["run_id"] == row["run_id"]
    finally:
        for table in tables:
            pg.execute(f"DELETE FROM {table} WHERE run_id=?", [rid])
