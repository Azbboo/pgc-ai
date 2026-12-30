"""Real router, immutable archive corruptions and real PG16 row lock races."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.domains.review.response_schemas import PanoramicReview
from app.routes import deduction
from tests.test_s66d_publication import DAY, NOW, fallback, manifest, running, seed_agent, sessions, store
from tests.test_s66d_publication import db as db
from tests.test_s66d_publication import pg as pg
from tests.test_unified_trading_intel_agent import _make_user
from tests.test_unified_trading_intel_agent import client as client
from tests.test_unified_trading_intel_agent import isolated_db as isolated_db


def publish(db, empty=True, change=None):
    row = running(db)
    m = manifest(db, empty)
    store.bind_input(db, row, m)
    store.publish(
        db, row, m, fallback(m, "" if empty else "CONTENT_REJECTED"), lambda tx: seed_agent(tx, row)
    )
    if change == "old":
        db.execute("UPDATE daily_focus_ai_runs SET ruleset_version='obsolete'")
    elif change == "digest":
        db.execute("UPDATE daily_focus_ai_runs SET input_digest=?", ["a" * 64])
    elif change == "missing":
        db.execute("DELETE FROM daily_focus_ai_verdicts")
    return row, m


@pytest.mark.parametrize("case", ["NOT_PUBLISHED", "UNAVAILABLE", "old", "digest", "missing"])
def test_public_archive_unavailable_on_both_paths(db, monkeypatch, case):
    app = FastAPI()
    app.include_router(deduction.router, prefix="/api/v1")
    app.dependency_overrides[deduction.get_db] = lambda: db
    client = TestClient(app, raise_server_exceptions=False)
    monkeypatch.setattr(sessions, "now_cn", lambda: NOW)
    if case == "UNAVAILABLE":
        monkeypatch.setattr(store, "published", Mock(side_effect=RuntimeError("read failed")))
    elif case != "NOT_PUBLISHED":
        publish(db, case != "missing", case)
    for strict in [False, True]:
        params = dict(trade_date=DAY)
        if strict:
            params["view_as_of"] = NOW.isoformat()
        r = client.get("/api/v1/review/hotmoney-panoramic", params=params)
        assert r.status_code == 200
        data = r.json()
        PanoramicReview.model_validate(data)
        focus = data["focus_watchlist"]
        expected = ("UNARCHIVED" if strict else "NOT_PUBLISHED") if case == "NOT_PUBLISHED" else "UNAVAILABLE"
        assert focus["ai_judge"]["status"] == expected
        assert focus.get("risk_status") == "UNAVAILABLE"
        assert not focus["ai_judge"]["model_invoked"]
        assert not any(focus[t] for t in ("tier_a", "tier_b", "tier_c"))
        assert data["dragon_tiger"]["listed_stocks"] == data["dragon_tiger"]["active_traders"] == []
        assert data["dragon_tiger"]["summary_stats"]["total_stocks"] == 0
        assert len(data["capital_camps"]["camps"]) == 5
        assert data["flow_map"]["theme_nodes"] == []
        assert data["market_regime"]["index_regime"] == "UNKNOWN"
        assert len(data["diffusion_map"]["lenses"]) == 3


def test_verified_empty_and_old_trigger_status(client, isolated_db, monkeypatch):
    db = isolated_db
    monkeypatch.setattr(sessions, "now_cn", lambda: NOW)
    token = _make_user(db, "r1_ops", role="admin")[1]
    db.execute(
        """INSERT OR IGNORE INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        VALUES (?, '600001.SH','样本',10,10,10,10,10,0,100,10)""",
        [DAY],
    )

    def run():
        res = client.post(
            "/api/v1/admin/ops/agent-trigger",
            json=dict(slot_kind="POSTMARKET_1730", trade_date=DAY),
            headers={"Authorization": "Bearer " + token},
        )
        assert res.status_code == 200
        return res.json()

    first = run()
    assert first.get("asynchronous") is True and first["status"] == "QUEUED" and first["reused"] is False
    assert first["picks_count"] is None and run()["reused"]
    row = store.claim(db, first["run_id"])
    assert run()["status"] == "RUNNING" and run()["picks_count"] is None
    m = manifest(db, True)
    store.bind_input(db, row, m)
    store.publish(db, row, m, fallback(m), lambda tx: seed_agent(tx, row))
    done = run()
    assert done["kind"] == "AUTO" and done["run_id"] == first["run_id"]
    assert done["status"] == "COMPLETED" and done["picks_count"] == 0
    p = client.get("/api/v1/review/hotmoney-panoramic", params=dict(trade_date=DAY)).json()
    focus = p["focus_watchlist"]
    assert focus["risk_status"] == "READY" and focus["hard_blocked_symbols"] == []
    judge = focus["ai_judge"]
    assert judge["observed_at"] == m["observed_at"] and not judge["model_invoked"]
    assert judge["observed_at"] < judge["cutoff_at"] < judge["published_at"]


@pytest.mark.parametrize("race", ["older_late", "same_time", "wait_past_cutoff"])
def test_pg_observation_never_regresses(pg, db, race, monkeypatch):
    rid = store.enqueue(pg, DAY, "AUTO")["run_id"]
    db_now = store.CLOCK
    pg.execute(
        f"UPDATE daily_focus_ai_runs SET cutoff_at={db_now}+interval '5 seconds' WHERE run_id=?", [rid]
    )
    earlier = manifest(db) | {"observed_at": DAY + "T09:15:00Z"}
    newer = earlier | {"observed_at": DAY + "T09:25:00Z"}
    assert store.sample(pg, rid, earlier)
    contender = earlier if race == "older_late" else newer | {"gaps": ["DIFFERENT"]}
    locked, waiting, release = (threading.Event() for _ in range(3))
    original = store.find

    def intercept(tx, key, *, lock=False):
        if not lock:
            return original(tx, key, lock=False)
        if locked.is_set():
            waiting.set()
            return original(tx, key, lock=True)
        row = original(tx, key, lock=True)
        locked.set()
        assert release.wait(5)
        return row

    monkeypatch.setattr(store, "find", intercept)
    with ThreadPoolExecutor(max_workers=2) as pool:
        if race == "wait_past_cutoff":
            with store.transaction(pg) as tx:
                tx.execute(
                    f"UPDATE daily_focus_ai_runs SET cutoff_at={db_now}+interval '0.55 seconds' WHERE run_id=?",
                    [rid],
                )
                locked.set()
                future = pool.submit(store.sample, pg, rid, contender)
                assert waiting.wait(3)
                time.sleep(0.68)
                assert not future.done()
        else:
            first = pool.submit(store.sample, pg, rid, newer)
            assert locked.wait(3)
            future = pool.submit(store.sample, pg, rid, contender)
            assert waiting.wait(3)
            time.sleep(0.05)
            assert not future.done()
            release.set()
            assert first.result(timeout=5)
        assert not future.result(timeout=5)
    expected = earlier if race == "wait_past_cutoff" else newer
    assert store.find(pg, rid)["input_digest"] == store.digest(expected)


def test_all_rejected_keeps_invocation_distinct_from_empty_rules(db, monkeypatch):
    monkeypatch.setattr(sessions, "now_cn", lambda: NOW)
    row = running(db)
    m = manifest(db)
    store.bind_input(db, row, m)
    store.mark_call(db, row)
    result = fallback(m)
    result["rows"][0].update(
        ai_verdict="REJECT",
        final_tier="REJECTED",
        final_rank=None,
        decision_code="WEAK_NOISE",
        mainline_role="伪核心杂毛",
        catalyst_grade="WEAK_NOISE",
        verdict_reason="主线承接不足",
        invalidation="等待重新核验",
    )
    store.publish(db, row, m, result, lambda tx: seed_agent(tx, row))
    focus = store.project(db, store.published(db, DAY), public=True)["focus_watchlist"]
    assert focus["ai_judge"].get("model_invoked") is True
    assert len(focus["rejected_items"]) == 1 and not focus["tier_c"]
