"""Causal windows, missing data, version integrity and cross-account isolation."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.routes.strategy_lab import router
from app.storage.duckdb_client import DuckDBClient, get_db

CLAUSE = {"field": "pct", "op": "gt", "value": 1}
STUDY = {
    "start": "2026-11-02", "end": "2026-11-04", "cost_bps": 12, "daily_limit": 2,
    "groups": [{"clauses": [CLAUSE]}],
}
ROOT = "/lab/studies"
KEY = "a" * 32


@pytest.fixture
def desk():
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    for d, name, price, previous in [
        (2, "甲", 102, 100), (3, "甲", 51, 51), (4, "甲", 53, 51), (5, "甲", 50, 53),
        (2, "乙", 105, 100), (4, "乙", 104, 105), (5, "乙", 105, 104),
    ]:
        db.execute(
            """INSERT INTO screener_daily_snapshot
               VALUES (?,?,?,?,?,?,?,?,?,100,8,1)""",
            [f"2026-11-0{d}", "600001.SH" if name == "甲" else "600002.SH", name, price, price, price, price,
             previous, (price / previous - 1) * 100],
        )
    user = SimpleNamespace(user_id="one")
    api = FastAPI()
    api.include_router(router)
    api.dependency_overrides[get_db] = lambda: db
    api.dependency_overrides[get_current_user] = lambda: user
    with TestClient(api) as client:
        yield client, user, db
    db.close()


def test_guest_cannot_run_studies(desk):
    client, _, _ = desk
    client.app.dependency_overrides.pop(get_current_user)
    assert client.post("/lab/run", json=STUDY).status_code == 401


def test_no_lookahead_no_gap_hopping_and_reference_price_adjustment(desk):
    client, _, db = desk
    result = client.post("/lab/run", json=STUDY).json()
    assert result["summary"] == {
        "samples": 1, "days": 3, "average": -0.12, "worst": -0.12, "positive": 0, "waiting": 1, "missing": 1,
    }
    assert [r["matched"] for r in result["days"]] == [1, 0, 2]
    db.execute("UPDATE screener_daily_snapshot SET close=999 WHERE trade_date='2026-11-05'")
    assert result == client.post("/lab/run", json=STUDY).json()
    absent = [{"clauses": [{**CLAUSE, "field": "flow"}]}]
    assert client.post("/lab/run", json={**STUDY, "groups": absent}).json()["days"][0]["covered"] == 0
    either = client.post("/lab/run", json={**STUDY, "groups": absent + STUDY["groups"]}).json()["days"]
    assert (either[0]["covered"], either[0]["matched"]) == (1, 1)
    assert client.post("/lab/run", json={**STUDY, "rank": "other"}).status_code == 422
    assert client.post("/lab/run", json={**STUDY, "groups": []}).status_code == 422
    assert client.post("/lab/run", json={**STUDY, "end": "2026-11-08"}).status_code == 422


def test_original_snapshot_replay_archive_and_conflicts(desk):
    client, user, db = desk
    result = client.post("/lab/run", json=STUDY).json()
    save = {"experiment_id": KEY, "label": "放量试验", "study": STUDY, "revision": 0, "digest": result["digest"]}
    assert client.post(ROOT, json={**save, "study": {**STUDY, "horizon": 5}}).status_code == 409
    assert client.post(ROOT, json=save).json()["revision"] == 1
    assert client.post(ROOT, json=save).status_code == 409
    assert "no-store" in client.get(ROOT).headers["cache-control"]
    db.execute("UPDATE screener_daily_snapshot SET pct_chg=-9 WHERE trade_date='2026-11-02'")
    assert client.post(ROOT, json={**save, "revision": 1}).status_code == 409
    archive = {"experiment_id": KEY, "revision": 1, "action": "archive"}
    assert client.post(ROOT, json=archive).json()["archived"]
    assert not client.post(ROOT, json={**archive, "action": "restore", "revision": 2}).json()["archived"]
    assert [r["revision"] for r in client.get(ROOT + "?key=" + KEY).json()] == [3, 2, 1]
    first = ROOT + "/" + KEY + "?revision=1"
    assert client.get(first).json()["result"] == result
    user.user_id = "someone"
    assert client.get(first).status_code == 404
    assert client.get(ROOT).json() == []
    assert client.post(ROOT, json=archive).status_code == 409
    user.user_id = "user-demo-trader"
    assert client.post(ROOT, json=save).status_code == 403
    assert client.get(ROOT).status_code == 403


def test_personal_ranking_off_by_default_and_revocable(desk):
    client, user, _ = desk
    path = "/lab/ranking"
    assert client.get(path).json() == {"enabled": False, "revision": 0, "exclusions": []}
    body = {"enabled": True, "revision": 0, "exclusions": ["行业甲", "行业甲"]}
    assert client.put(path, json=body).json()["exclusions"] == ["行业甲"]
    assert client.put(path, json=body).status_code == 409
    user.user_id = "another"
    assert not client.get(path).json()["enabled"]
    user.user_id = "one"
    assert client.put(path, json={**body, "revision": 1, "enabled": False}).json()["exclusions"] == []
    user.user_id = "user-demo-trader"
    assert client.put(path, json=body).status_code == 403


def test_missing_market_session_is_not_skipped_and_weekends_do_not_create_sessions(desk):
    client, _, db = desk
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date='2026-11-03'")
    db.execute(
        """INSERT INTO screener_daily_snapshot
           SELECT '2026-11-07', * EXCLUDE(trade_date) FROM screener_daily_snapshot
           WHERE trade_date='2026-11-04'"""
    )
    assert "2026-11-07" not in client.get("/lab/days").json()
    for horizon in (1, 3):
        result = client.post("/lab/run", json={**STUDY, "horizon": horizon}).json()
        assert result["missing_days"] == ["2026-11-03"]
        assert result["summary"]["waiting"] == 1
        assert result["summary"]["missing"] == 2
        assert all(p["change"] is None for p in result["days"][-1]["picks"])


def test_volume_and_flow_cannot_depend_on_invalid_turnover_or_nonfinite_ingest(desk):
    client, _, db = desk
    db.execute(
        """INSERT INTO stock_capital_flow_daily(trade_date,symbol,main_net_yi)
           SELECT trade_date,symbol,amount_yi*10 FROM screener_daily_snapshot"""
    )
    flow = {**STUDY, "groups":[{"clauses":[{**CLAUSE,"field":"flow"}]}]}
    result = client.post("/lab/run", json=flow).json()
    assert all(row["covered"] == 0 for row in result["days"])
    db.execute("UPDATE screener_daily_snapshot SET vol='Infinity' WHERE trade_date='2026-11-05'")
    assert "2026-11-05" not in client.get("/lab/days").json()


def test_same_field_bounds_apply_only_within_one_group(desk):
    client, _, _ = desk
    ceiling = {**CLAUSE, "op": "lte"}
    conflict = {**STUDY, "groups": [{"clauses": [ceiling, CLAUSE]}]}
    assert client.post("/lab/run", json=conflict).status_code == 422
    exact = {**STUDY, "groups": [{"clauses": [ceiling, {**CLAUSE, "op": "gte"}]}]}
    assert client.post("/lab/run", json=exact).status_code == 200
    either = {**STUDY, "groups": [*STUDY["groups"], {"clauses": [ceiling]}]}
    assert client.post("/lab/run", json=either).status_code == 200
