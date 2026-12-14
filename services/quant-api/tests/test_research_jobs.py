"""User authority, dated evidence, idempotent settlement, communication and failure boundaries."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_current_user
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.account.theses import Preferences, set_preferences
from app.domains.copilot.metering_policy import invalidate_ai_metering_policy_cache
from app.domains.membership.plans_service import ensure_default_membership_plans
from app.domains.monitor.preferences import stamp, utcnow
from app.domains.research import billing, interpret, library, memory, queue, workspace
from app.infra.redis_client import RedisRuntime, reset_redis_runtime
from app.infra.redis_keys import llm_day_quota_key, llm_hour_quota_key
from app.infra.research_quota import adjust
from app.routes.research_jobs import router
from app.storage.duckdb_client import DuckDBClient, get_db

ROOT = "/user/research/jobs"
A = "a" * 32
B = "b" * 32
C = "c" * 32
STOCK = "600410.SH"
OWNER = "alpha"


@pytest.fixture()
def desk(monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    for uid in [OWNER, "bravo"]:
        db.execute(
            "INSERT INTO users(user_id,username,display_name,password_hash) VALUES (?,?,?,?)",
            [uid, uid, uid, "unused"],
        )
    rt = RedisRuntime("")
    invalidate_ai_metering_policy_cache()
    reset_redis_runtime(rt)
    ensure_default_membership_plans(db)
    for i, price in [(2, 101), (3, 97), (4, 99), (5, 100), (6, 400)]:
        day = f"2025-06-0{i}"
        db.execute(
            """INSERT INTO screener_daily_snapshot VALUES (?,?,?,?,?,?,?,?,?,100,8,1)""",
            [day, STOCK, "甲", price, price, price, price, 100, price - 100],
        )
    db.execute(
        """INSERT INTO stock_capital_flow_daily (trade_date,symbol,main_net_yi) VALUES ('2025-06-05',?,-3)""",
        [STOCK],
    )
    user = SimpleNamespace(user_id=OWNER)
    api = FastAPI()
    api.include_router(router)
    api.dependency_overrides[get_current_user] = lambda: user
    api.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr(
        billing,
        "route",
        lambda db, owner, scope: (
            None if scope.provider == "rules" else billing.Route("local", "unittest", "unused")
        ),
    )

    async def simulate(**kwargs):
        return (
            '{"conclusion":"待核验","reasons":["量价"],"counter":["动能减弱"],"missing":[],"citations":[1]}',
            150,
            90,
        )

    monkeypatch.setattr(interpret, "call_openai_chat_metered", simulate)
    with TestClient(api) as client:
        yield db, rt, client, user
    reset_redis_runtime(None)
    invalidate_ai_metering_policy_cache()
    db.close()


def proposal(provider="rules", **override):
    return {
        "scope": {"symbols": [STOCK], "question": "复核资金与趋势", "depth": "deep", "provider": provider},
        "budget": 50,
        "expires": (datetime.now(UTC) + timedelta(days=3)).isoformat(),
        **override,
    }


def authorize(c, body, key=A, revision=0):
    preview = c.post(ROOT + "/estimate", json=body)
    assert preview.is_success, preview.status_code
    quote = preview.json()
    assert not quote["issue"], quote["issue"]
    submit = {
        "key": key,
        "revision": revision,
        "ticket": quote["ticket"],
        "proposal": body,
        "confirmed": True,
    }
    reply = c.post(ROOT, json=submit)
    assert reply.is_success, reply.status_code
    return reply.json()


def control(c, row, action):
    r = c.post(
        ROOT + "/control",
        json={"key": row["key"], "revision": row["revision"], "action": action, "confirmed": True},
    )
    assert r.is_success
    return r.json()


def used(rt):
    return tuple(rt.get_quota_usage(k(OWNER))[0] for k in [llm_hour_quota_key, llm_day_quota_key])


def test_offline_report_immutable_source_and_control(desk):
    db, rt, c, user = desk
    body = proposal(frequency="hourly", limit=2)
    assert (
        c.post(ROOT, json={"key": A, "ticket": "0" * 64, "proposal": body, "confirmed": False}).status_code
        == 422
    )
    row = authorize(c, body)
    assert authorize(c, body) == row and len(c.get(ROOT).json()) == 1
    paused = control(c, row, "pause")
    assert not queue.run_once(db)
    modified = authorize(c, {**body, "notify": "silent"}, key=A, revision=paused["revision"])
    assert modified["status"] == "queued"
    assert queue.run_once(db)
    detail = c.get(ROOT + "/" + A)
    assert "no-store" in detail.headers["cache-control"]
    assert detail.json()["finished"] == 1 and detail.json()["status"] == "queued"
    assert detail.json()["bills"][0]["settled"] == 0 and used(rt) == (0, 0)
    assert db.fetch_scalar("SELECT COUNT(*) FROM ai_usage_events") == 0
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_alert_history") == 0
    item = c.get(f"{ROOT}/{A}/reports?revision=1").json()
    assert item["analysis"]["coverage"] == 1 and len(item["analysis"]["roles"]) == 7
    assert item["evidence"]["quotes"][0]["close"] == 400
    assert item["model"] is None
    assert c.post(ROOT + "/estimate", json=body).json()["reuse"]["key"] == A
    frozen = proposal()
    frozen["scope"].update(question="仅按原资料追问", basis="frozen", follow={"key": A, "revision": 1})
    db.execute("UPDATE screener_daily_snapshot SET close=10 WHERE trade_date='2025-06-06'")
    assert not c.post(ROOT + "/estimate", json=body).json()["reuse"]
    authorize(c, frozen, B)
    assert queue.run_once(db)
    assert workspace.report(db, OWNER, B)["evidence"] == item["evidence"]
    assert db.fetch_scalar("SELECT COUNT(*) FROM user_alert_history") == 1
    assert not queue.run_once(db)
    user.user_id = "bravo"
    assert c.get(ROOT).json() == []
    assert c.get(f"{ROOT}/{A}/reports").status_code == 404
    assert c.post(ROOT + "/estimate", json=frozen).status_code == 404
    user.user_id = "user-demo-trader"
    assert c.get(ROOT).status_code == 403


def test_historical_cutoff_no_hindsight_priority_and_disabled_sources(desk):
    db, rt, c, user = desk
    normal = authorize(c, proposal())
    historic = proposal()
    historic["scope"].update(challenge=True, from_day="2025-06-03", to_day="2025-06-05")
    authorize(c, historic, B)
    assert queue.run_once(db)
    report = workspace.report(db, OWNER, B)
    assert report["evidence"]["quotes"][0]["close"] == 100
    assert report["evidence"]["quotes"][0]["flow"] == -3
    assert report["analysis"]["roles"][0]["role"] == "risk"
    assert workspace.get(db, OWNER, A)["status"] == "queued"
    cancelled = control(c, normal, "cancel")
    assert cancelled["status"] == "cancelled" and not queue.run_once(db)
    m = library.Material(key=A, kind="text", title="原文", body="临时草稿", confirmed=True)
    library.save(db, OWNER, m)
    ref = {"key": A, "revision": 1}
    historic["scope"]["materials"] = [ref]
    assert c.post(ROOT + "/estimate", json=historic).status_code == 422
    from_doc = proposal()
    from_doc["scope"]["materials"] = [ref]
    authorize(c, from_doc, C)
    library.save(db, OWNER, library.Archive(**ref, archive=True))
    assert not queue.run_once(db)
    assert workspace.get(db, OWNER, C)["issue"] == "source_changed"


def test_run_lost_after_hold_refunds_at_most_once(desk):
    db, rt, c, _ = desk
    authorize(c, proposal("platform"))
    now = utcnow()
    candidate = queue.eligible(db, now)[0]
    row = queue.claim(db, candidate, now)
    assert not queue.claim(db, candidate, now)
    pricing = billing.tariff(db, OWNER, workspace.proposal(row).scope)
    assert billing.hold(db, row, pricing) == "held"
    assert used(rt) == (5, 5)
    paused = control(c, workspace.present(row), "pause")
    assert used(rt) == (0, 0) and not queue.execute(db, row)
    assert billing.reconcile(db) == 0
    control(c, paused, "resume")
    assert queue.run_once(db)
    assert not queue.run_once(db)
    assert used(rt) == (5, 5)
    assert db.fetch_scalar("SELECT count(*) FROM ai_usage_events WHERE credits_charged=5") == 1
    assert db.fetch_scalar("SELECT count(*) FROM user_research_reports") == 1
    assert db.fetch_scalar("SELECT count(*) FROM user_alert_history") == 1
    assert not queue.stop(db, row, "failed", "lease", utcnow()) and used(rt) == (5, 5)


@pytest.mark.parametrize(
    ("reason", "citations"),
    [
        ("空", [999]),
        ("引用未列入本版依据【1、2】", [1]),
        ("错误编号〔0〕", [1]),
        ("错误编号 [1,999]", [1]),
        ("编号类型错误", [True]),
        ("编号类型错误", ["1"]),
    ],
)
def test_failed_response_and_invalid_citations_refund(desk, monkeypatch, reason, citations):
    db, rt, c, _ = desk

    async def fail(**kwargs):
        body = dict(conclusion="错误", reasons=[reason], counter=["空"], missing=[], citations=citations)
        return json.dumps(body), 1, 1

    monkeypatch.setattr(interpret, "call_openai_chat_metered", fail)
    authorize(c, proposal("platform"))
    assert not queue.run_once(db)
    detail = workspace.details(db, OWNER, A)
    assert detail["issue"] == "inference" and detail["bills"][0]["status"] == "released"
    assert used(rt) == (0, 0)
    assert db.fetch_scalar("SELECT count(*) FROM user_research_reports") == 0


def test_context_is_not_numbered_evidence(desk, monkeypatch):
    db, rt, c, _ = desk
    context = "我猜存在某个尚未核实的因素"
    sent = {}

    async def respond(**kwargs):
        sent.update(json.loads(kwargs["messages"][-1]["content"]))
        body = dict(
            conclusion="待核实", reasons=["核对[1]"], counter=["另查【1】"], missing=[], citations=[1, 1]
        )
        return json.dumps(body), 1, 1

    monkeypatch.setattr(interpret, "call_openai_chat_metered", respond)
    body = proposal("platform")
    body["scope"]["excerpt"] = context
    authorize(c, body)
    assert queue.run_once(db)
    report = workspace.report(db, OWNER, A)
    assert report["scope"]["excerpt"] == sent["提问背景（待核实，不能作为证据）"] == context
    assert all(context not in i["text"] for i in sent["编号资料"])
    assert report["model"]["sources"] == sent["编号资料"][:1]
    assert report["model"]["citations"] == [1]
    assert used(rt) == (5, 5)


def test_background_alone_is_not_evidence():
    assert interpret.readings({"roles": []}, {"events": [], "materials": [], "memories": []}) == []


def test_provider_metering_change_and_expired_lease(desk):
    db, rt, c, _ = desk
    authorize(c, proposal("personal"))
    assert queue.run_once(db)
    assert used(rt) == (0, 0)
    assert db.fetchone_dict("SELECT credits_charged,est_cost_cny FROM ai_usage_events") == {
        "credits_charged": 0,
        "est_cost_cny": 0,
    }
    authorize(c, proposal("platform"), B)
    now = utcnow()
    row = queue.claim(db, queue.eligible(db, now)[0], now)
    billing.hold(db, row, billing.tariff(db, OWNER, workspace.proposal(row).scope))
    assert queue.sweep(db, now + timedelta(minutes=10)) == 1
    assert used(rt) == (0, 0)
    assert workspace.get(db, OWNER, B)["issue"] == "lease"
    assert c.post(ROOT + "/estimate", json=proposal("platform", budget=2)).json()["issue"] == "budget"
    adjust(rt, OWNER, "new", "hold", 15, 15, 60)
    assert c.post(ROOT + "/estimate", json=proposal("platform")).json()["issue"] == "hour"
    assert not c.post(ROOT + "/estimate", json=proposal()).json()["issue"]


def test_memory_revocation_while_model_works_stops_delivery(desk, monkeypatch):
    db, rt, c, _ = desk
    memory.apply(db, OWNER, memory.Statement(key=A, category="learning", content="不要延用"))
    memory.apply(db, OWNER, memory.Action(key=A, revision=1, action="confirm", confirmed=True))
    set_preferences(db, OWNER, Preferences(memory=True))
    body = proposal("platform")
    body["scope"]["memories"] = [{"key": A, "revision": 2}]
    authorize(c, body)
    old = interpret.call_openai_chat_metered

    async def change(**kwargs):
        memory.apply(db, OWNER, memory.Action(key=A, revision=2, action="delete", confirmed=True))
        return await old(**kwargs)

    monkeypatch.setattr(interpret, "call_openai_chat_metered", change)
    assert not queue.run_once(db) and used(rt) == (0, 0)
    assert workspace.get(db, OWNER, A)["status"] == "blocked"
    assert not db.fetch_scalar("SELECT COUNT(*) FROM user_research_reports")


def test_summary_leads_with_dated_observations_keeps_nulls_out_of_comparisons():
    from app.domains.research.spec import Scope
    from app.domains.research.summary import brief

    q = Scope(symbols=[STOCK, "000001.SZ", "000002.SZ"], question="核验样本")
    first = {"symbol": STOCK, "name": "甲", "close": 10, "pct": 1.5}
    data = {
        "day": "2025-06-05",
        "quotes": [
            first,
            {"symbol": "000001.SZ", "name": "乙", "close": 15, "pct": -0.2},
            {"symbol": "000002.SZ", "name": "丙", "pct": 10},
        ],
    }
    line = brief(q, data, ["样本有分歧。"])
    assert all(t in line for t in ("2025-06-05", "甲", "乙", "1.70 个百分点", "1 只缺价", "分歧"))
    assert "丙" not in line and "等权统计" not in line
    assert "暂不判断" in brief(q, {"quotes": []}, [])
    first.update(ma20=0, pct=None)
    assert "甲收盘 10.00 元" in brief(
        q.model_copy(update={"style": "trend"}), {**data, "quotes": [first]}, []
    )


def test_recent_instruments_use_the_current_authorization_only(desk):
    db, _, c, user = desk
    body = proposal()
    body["scope"]["excerpt"] = "本人背景不属于侧栏摘要"
    row = authorize(c, body)
    recent = c.get(ROOT + "/recent")
    assert recent.is_success
    assert recent.json()[0]["symbols"] == [STOCK]
    assert "本人背景" not in recent.text
    user.user_id = "bravo"
    assert c.get(ROOT + "/recent").json() == []
    user.user_id = OWNER
    control(c, row, "cancel")
    assert c.get(ROOT + "/recent").json() == []


def test_daily_research_uses_exchange_sessions_even_when_entire_days_are_missing(desk):
    from app.domains.research import evidence
    from app.domains.research.spec import Scope

    db, _, c, _ = desk
    invalid = proposal()
    invalid["scope"].update(from_day="2025-06-02", to_day="2025-06-05")
    assert c.post(ROOT + "/estimate", json=invalid).status_code == 422  # Exchange holiday, even with a quote.
    db.execute(
        "INSERT INTO screener_daily_snapshot VALUES ('2025-05-30',?,'甲',100,100,100,100,100,0,100,8,1)",
        [STOCK],
    )
    db.execute("UPDATE stock_capital_flow_daily SET main_net_yi=10")
    scope = Scope(**proposal()["scope"], from_day="2025-05-30", to_day="2025-06-06")
    data = evidence.gather(db, OWNER, scope, datetime(2025, 6, 8))
    stock = data["quotes"][0]
    assert stock["ma5"] == (100 + 97 + 99 + 100 + 400) / 5
    assert stock["observed"] == stock["sessions"] == 5
    db.execute("DELETE FROM screener_daily_snapshot WHERE trade_date='2025-06-04'")
    data = evidence.gather(db, OWNER, scope, datetime(2025, 6, 8))
    stock = data["quotes"][0]
    assert "ma5" not in stock and "change5" not in stock and stock["observed"] == 4
    scope = scope.model_copy(update={"to_day": "2025-06-05"})
    assert evidence.gather(db, OWNER, scope, datetime(2025, 6, 8))["quotes"][0]["flow"] is None


def test_close_only_waits_for_requested_symbols_without_new_charges(desk, monkeypatch):
    from app.domains.research import jobs
    from app.domains.research.spec import Task

    db, _, c, _ = desk
    now = datetime(2026, 9, 30, 8)
    monkeypatch.setattr(jobs, "utcnow", lambda: now)
    body = proposal(frequency="close", limit=3, expires="2026-10-31T10:00:00Z")
    spec = Task(**body)
    assert queue._following(spec, now) == datetime(2026, 10, 8, 7, 5)
    assert jobs.schedule(spec, datetime(2026, 10, 1, 8)) == datetime(2026, 10, 8, 7, 5)
    assert jobs.schedule(spec, datetime(2027, 1, 1, 8)) is None
    no_room = {**body, "starts": "2026-10-02T00:00:00Z", "expires": "2026-10-06T00:00:00Z"}
    assert c.post(ROOT + "/estimate", json=no_room).json()["issue"] == "window"
    authorize(c, body)
    db.execute(
        "INSERT INTO screener_daily_snapshot VALUES ('2026-10-01',?,'甲',10,10,10,10,10,0,100,8,1)", [STOCK]
    )
    assert not queue.claim(db, workspace.get(db, OWNER, A), datetime(2026, 10, 1, 8))
    next_open = datetime(2026, 10, 8, 7, 5)
    pending = workspace.get(db, OWNER, A)
    assert pending["scheduled_at"] == next_open
    db.execute(
        "INSERT INTO screener_daily_snapshot VALUES ('2026-10-08','000001.SZ','乙',10,10,10,10,10,0,100,8,1)"
    )
    db.execute(
        "INSERT INTO screener_daily_snapshot VALUES ('2026-10-08',?,'甲',10,10,10,10,10,0,0,0,1)", [STOCK]
    )
    assert not queue.claim(db, pending, next_open)
    pending = workspace.get(db, OWNER, A)
    assert pending["scheduled_at"] == next_open + timedelta(minutes=15)
    assert pending["issue"] == "waiting_close" and not pending["spent"] and not pending["finished"]
    assert not pending.get("attempt_id")
    db.execute(
        "UPDATE screener_daily_snapshot SET vol=100 WHERE symbol=? AND trade_date='2026-10-08'", [STOCK]
    )
    claimed = queue.claim(db, pending, pending["scheduled_at"])
    assert claimed and claimed["status"] == "running"


def test_challenge_includes_dated_peer_and_loss_even_without_a_model(desk):
    db, _, c, _ = desk
    others = [("600411.SH", "乙", 98), ("600412.SH", "丙", 106)]
    db.executemany(
        """INSERT INTO sector_member_map (trade_date,level,sector_code,sector_name,symbol)
             VALUES ('2025-06-05','INDUSTRY','sample','可比行业',?)""",
        [(STOCK,), *((s,) for s, _, _ in others)],
    )
    for symbol, name, price in others:
        db.execute(
            "INSERT INTO screener_daily_snapshot VALUES ('2025-06-05',?,?,?,?,?,?,100,?,100,8,1)",
            [symbol, name, price, price, price, price, price - 100],
        )
    body = proposal()
    body["scope"].update(
        question="检验我的判断", depth="standard", challenge=True, adjustment="前复权", to_day="2025-06-05"
    )
    authorize(c, body)
    assert queue.run_once(db)
    review = workspace.report(db, OWNER, A)["analysis"]
    first = review["roles"][0]
    assert first["role"] == "risk" and "2025-06-03" in first["facts"][0]
    peer = next(r for r in review["roles"] if r["role"] == "industry")
    assert "其余 2 只均值 +2.00%" in peer["facts"][0] and "丙 当日 +6.00%" in peer["facts"][0]
    assert any("落后于同业样本" in check for check in review["counter"])
    assert any("未复权日线" in gap for gap in review["gaps"])


def test_urgent_lane_rechecks_deadline_when_future_job_is_due(desk):
    db, _, client, _ = desk
    now = utcnow()
    activate = now + timedelta(days=1)
    body = proposal(starts=stamp(activate), expires=stamp(activate + timedelta(hours=1)))
    authorize(client, body)
    assert not queue.eligible(db, now)
    assert workspace.get(db, OWNER, A)["priority"] == 4
    assert [r["job_id"] for r in queue.eligible(db, activate, urgent=True)] == [A]
    assert not queue.eligible(db, activate + timedelta(hours=1))


def test_pending_jobs_rotate_between_members_of_the_same_priority(desk):
    db, _, client, user = desk
    for key in [A, B]:
        authorize(client, proposal(), key)
    user.user_id = "bravo"
    authorize(client, proposal(), C)
    now = utcnow()
    assert not queue.eligible(db, now, urgent=True)
    first, second, third = queue.eligible(db, now)
    assert [r["job_id"] for r in (first, second, third)] == [A, C, B]
    assert queue.claim(db, first, now)
    assert queue.eligible(db, now)[0]["job_id"] == C
    user.user_id = OWNER
    urgent = proposal()
    urgent["scope"].update(style="risk")
    authorize(client, urgent, C)
    assert queue.eligible(db, utcnow())[0]["user_id"] == OWNER
