"""Fixed cases, authorization, omitted answers, clock boundaries and one-time assessment spending."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.admin.evaluation import load, methods, runs, scoring, suite
from app.domains.monitor.preferences import utcnow
from app.routes.admin_research import router
from app.storage.duckdb_client import DuckDBClient, get_db
from tests.test_research_jobs import authorize, proposal
from tests.test_research_jobs import desk as desk

URL = "/admin/research/evaluations"
QUEUES = "/admin/research/queue"
KEY = "a" * 32


@pytest.fixture
def ops(monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    db.execute("""INSERT INTO users(user_id,username,display_name,password_hash,role) VALUES
                ('ops','ops','ops','disabled','admin'),('member','member','member','disabled','trader')""")
    app = FastAPI()
    app.include_router(router)
    user = SimpleNamespace(user_id="ops", username="ops", role="admin")
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(
        methods,
        "resolve_llm_for_tier",
        lambda tier, **k: ("https://example.invalid", tier + "-evaluation", "fixture-only-placeholder"),
    )
    monkeypatch.setattr(methods.metering, "should_degrade_llm_for_budget", lambda *a, **k: (False, ""))
    sent = []
    monkeypatch.setattr(methods.metering, "record_background_llm_usage", lambda *a, **k: sent.append(k))
    with TestClient(app) as c:
        yield db, c, user, sent
    db.close()


def start(c, a=0, b=1):
    res = c.get(URL)
    assert res.status_code == 200 and "no-store" in res.headers["cache-control"]
    assert "example.invalid" not in res.text and "fixture-only" not in res.text
    catalog = res.json()
    picked = [catalog["methods"][i] for i in (a, b)]
    return {
        "run_id": KEY,
        "version": catalog["docket"]["version"],
        "methods": [{"key": m["key"], "version": m["version"]} for m in picked],
        "confirmed": True,
        "max_calls": 4 * sum(m["mode"] == "platform" for m in picked),
    }


def test_self_contained_rubric_dates_and_rule_independence():
    doc = suite.packet()
    assert len(doc.cases) == 4
    for i, c in enumerate(doc.cases):
        assert all(f.accepted <= c.cutoff for f in c.material)
        prompt = methods.question(c)
        assert not any(p.note in prompt for p in c.checks)
        for q in c.checks:
            for source in q.evidence:
                assert c.material[source - 1].symbol == c.symbol
        verified = scoring.rules(c, True)
        row = scoring.grade(doc, i, 0, response=verified)
        assert all(d.correct and d.traceable for d in row.details)
        for q in c.checks:
            q.expected = "unknown"
            q.evidence = []
        assert verified == scoring.rules(c, True)


def test_rules_no_model_billing_authority_approval_and_replay(ops):
    db, c, user, sent = ops
    body = start(c)
    assert c.post(URL, json={**body, "confirmed": False}).status_code == 422
    assert c.post(URL, json={**body, "version": "f" * 64}).status_code == 409
    assert c.post(URL, json=start(c, 0, 0)).status_code == 422
    first = c.post(URL, json=body)
    assert first.status_code == 201
    reply = first.json()
    assert reply["state"] == "complete" and reply["processed"] == 8
    a, b = reply["scores"]
    assert a["correct"] == 18 and b["correct"] == 20 and b["total"] == 20
    assert a["counters"] == 2 and b["counters"] == 4 and b["facts"] == 8 and b["timely"] == 4
    assert b["cost"] is None and not sent
    assert c.post(URL, json=body).json() == reply
    assert c.get(URL + "/" + KEY).json() == reply
    assert db.fetch_scalar("SELECT COUNT(*) FROM audit_logs WHERE action='research_evaluation.start'") == 1
    assert not runs.run_once(db)
    user.user_id = "member"
    user.role = "trader"
    for path in (URL, URL + "/" + KEY, QUEUES):
        assert c.get(path).status_code == 403
    assert c.post(URL, json=body).status_code == 403
    assert c.post(URL + "/" + KEY + "/cancel").status_code == 403


def test_partial_citations_and_failures_stay_in_denominators(ops, monkeypatch):
    db, c, _, sent = ops
    answers = iter(
        [
            ('{"items":[{"number":1,"verdict":"yes","citations":[200]}]}', 100, 55),
            (None, 0, 0),
            ("禁止出现在结果中的原始回答", 100, 4),
            ('{"items":[]}', 80, 3),
        ]
    )

    async def call(**kwargs):
        assert "fallback_routes" not in kwargs
        return next(answers)

    monkeypatch.setattr(methods, "call_openai_chat_metered", call)
    body = start(c, 2, 1)
    assert c.post(URL, json={**body, "max_calls": 3}).status_code == 422
    assert c.post(URL, json=body).json()["state"] == "queued"
    assert c.post(URL, json=body).json()["state"] == "queued"
    assert c.post(URL, json={**body, "run_id": "b" * 32}).status_code == 409
    for _ in range(4):
        assert runs.run_once(db)
    assert not runs.run_once(db)
    response = c.get(URL + "/" + KEY)
    assert "原始回答" not in response.text and "fixture-only" not in response.text
    data = response.json()
    a, b = data["scores"]
    assert a["omitted"] == 19 and a["correct"] == 1 and a["failed"] == 3
    assert a["total"] == 20 and a["cited"] == 0 and a["facts"] == 1 and a["priced"] == 3 and a["cost"] > 0
    assert b["correct"] == 20 and b["cost"] is None and len(sent) == 3
    assert data["state"] == "complete" and data["failed"] == 3 and data["processed"] == 8


@pytest.mark.parametrize("reason", ["budget", "changed", "permission", "timeout", "expired", "cancelled"])
def test_suspension_and_cancel_stop_further_calls(ops, monkeypatch, reason):
    db, c, _, sent = ops

    async def unexpected(**kwargs):
        pytest.fail("no model request authorized")

    monkeypatch.setattr(methods, "call_openai_chat_metered", unexpected)
    assert c.post(URL, json=start(c, 2, 3)).status_code == 201
    if reason == "budget":
        monkeypatch.setattr(methods.metering, "should_degrade_llm_for_budget", lambda *a, **k: (True, "test"))
    if reason == "changed":
        monkeypatch.setattr(methods, "resolve_llm_for_tier", lambda *a, **k: ("", "", None))
    if reason == "permission":
        db.execute("UPDATE users SET role='trader' WHERE user_id='ops'")
    if reason == "timeout":
        db.execute(
            "UPDATE admin_research_assessments SET state='running',lease_until=?",
            [utcnow() - timedelta(seconds=10)],
        )
    if reason == "expired":
        db.execute("UPDATE admin_research_assessments SET expires_at=?", [utcnow() - timedelta(seconds=10)])
    if reason == "cancelled":
        assert c.post(URL + "/" + KEY + "/cancel").status_code == 200
    else:
        assert runs.run_once(db)
    assert not runs.run_once(db)
    r = runs.get_report(db, KEY)
    assert r.failed == 8 and all(row.issue == reason for row in r.results)
    assert all(s.omitted == 20 for s in r.scores)
    assert (
        not sent and db.fetch_scalar("SELECT COUNT(*) FROM admin_research_assessments WHERE slot_id=1") == 0
    )


def test_queue_health_omits_private_prompts_and_distinguishes_delays(desk):
    db, _, client, _ = desk
    authorize(client, proposal())
    assert load.current(db).ready == 1
    db.execute("UPDATE user_research_jobs SET scheduled_at=?", [utcnow() - timedelta(minutes=6)])
    report = load.current(db)
    assert report.delayed == 1 and report.oldest_seconds >= 360
    assert "600410" not in report.model_dump_json() and "复核资金" not in report.model_dump_json()
    db.execute(
        "UPDATE user_research_jobs SET scheduled_at=?,issue='waiting_close'",
        [utcnow() + timedelta(minutes=1)],
    )
    assert load.current(db).deferred == 1
    db.execute("UPDATE user_research_jobs SET status='failed',issue='inference'")
    assert load.current(db).causes == {"未取得有效回答": 1}
    db.execute(
        "UPDATE user_research_jobs SET status='running',lease_until=?", [utcnow() - timedelta(minutes=1)]
    )
    assert load.current(db).stale == 1
