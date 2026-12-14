"""Authorization belongs to a service and member. Never send evidence until a task is confirmed."""

import json
import secrets
from types import SimpleNamespace

from pydantic import SecretStr

from app.domains.copilot.metering_policy import update_ai_metering_policy
from app.domains.monitor.preferences import utcnow
from app.domains.research import billing, connections, interpret, queue
from app.domains.research.billing import route
from app.routes.account import router as account_router
from tests.test_research_jobs import OWNER, ROOT, A, B, authorize, proposal, used
from tests.test_research_jobs import desk as desk

ACCESS = "/account/personal-service"
BILLS = "/account/research-usage"


def test_owner_grant_revoke_in_flight_and_rotated_destination(desk, monkeypatch):
    db, rt, c, user = desk
    c.app.include_router(account_router)
    monkeypatch.setattr(billing, "route", route)
    service = {
        "kind": "private",
        "base_url": "http://127.0.0.1:7998/v1",
        "model": "private-provisioned",
        "api_key": secrets.token_hex(20),
    }
    settings = SimpleNamespace(personal_research_routes=SecretStr(json.dumps({OWNER: service})))
    monkeypatch.setattr(connections, "get_settings", lambda: settings)

    def access():
        res = c.get(ACCESS)
        assert res.status_code == 200
        assert "no-store" in res.headers["cache-control"]
        assert not any(service[k] in res.text for k in ("base_url", "model", "api_key"))
        return res.json()

    def put(state, allow, confirmed=True):
        return c.put(ACCESS, json={"allow": allow, "version": state["version"], "confirmed": confirmed})

    terms = access()
    assert terms["state"] == "unconfirmed" and terms["kind"] == "private"
    spec = proposal("personal")
    assert c.post(ROOT + "/estimate", json=spec).json()["issue"] == "no_service"
    assert put(terms, True, False).status_code == 422
    user.user_id = "bravo"
    assert put(terms, True).status_code == 409
    assert access()["state"] == "unavailable"
    user.user_id = OWNER
    assert put(terms, True).json()["state"] == "authorized"
    assert put(terms, False).status_code == 409
    authorize(c, spec)
    assert queue.run_once(db)
    assert used(rt) == (0, 0)
    first = c.get(BILLS).json()
    assert len(first["recent"]) == 1
    assert (
        first["recent"][0]["task"] == A
        and first["recent"][0]["charged"] == 0
        and first["recent"][0]["source"] == "personal"
    )
    user.user_id = "bravo"
    assert not c.get(BILLS).json()["recent"]
    user.user_id = OWNER
    authorize(c, spec, B)
    now = utcnow()
    current = queue.claim(db, queue.eligible(db, now)[0], now)
    assert current
    pending = access()
    assert pending["active_tasks"] == 1
    assert put(pending, False).json()["state"] == "revoked"

    async def denied(*args, **kwargs):
        raise AssertionError("attempt to invoke a withdrawn service")

    monkeypatch.setattr(interpret, "interpret", denied)
    assert not queue.execute(db, current)
    assert c.get(f"{ROOT}/{B}").json()["status"] == "paused"
    assert c.get(f"{ROOT}/{B}").json()["bills"][0]["status"] == "released"
    assert put(access(), True).json()["state"] == "authorized"
    assert c.get(f"{ROOT}/{B}").json()["status"] == "paused"
    service["model"] = "replacement"
    settings.personal_research_routes = SecretStr(json.dumps({OWNER: service}))
    assert access()["state"] == "changed"
    assert not connections.personal_route(db, OWNER)
    assert not any(service["api_key"] in str(v) for v in db.fetchall_dicts("SELECT * FROM audit_logs"))
    assert not any(
        service["api_key"] in str(v) for v in db.fetchall_dicts("SELECT * FROM user_research_access")
    )


def test_task_price_changes_and_held_receipt_display(desk):
    db, rt, c, user = desk
    c.app.include_router(account_router)
    scope = proposal("platform")
    assert c.get(BILLS).json()["prices"][2]["points"] == 5
    update_ai_metering_policy(db, {"credit_weights": {"research_deep": 9}}, updated_by=OWNER)
    assert c.get(BILLS).json()["prices"][2]["points"] == 9
    assert c.post(ROOT + "/estimate", json=scope).json()["cost"] == 9
    authorize(c, scope)
    now = utcnow()
    row = queue.claim(db, queue.eligible(db, now)[0], now)
    assert billing.hold(db, row, {"cost": 9, "hour": 15, "day": 60}) == "held"
    res = c.get(BILLS).json()
    assert res["recent"][0]["status"] == "held" and res["open_reservations"] == 9
    assert res["hour"]["used"] == 9 and res["hour"]["reset"] and res["day"]["reset"]
    queue.stop(db, row, "failed", "inference", utcnow())
    after = c.get(BILLS).json()
    assert after["recent"][0]["status"] == "released" and after["open_reservations"] == 0
    assert used(rt) == (0, 0)
