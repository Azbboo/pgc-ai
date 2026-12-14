"""The default invitation, signup gift and later redemptions are independent decisions."""

import secrets
from datetime import datetime, timedelta

import pytest

from app.domains.admin.settings_store import set_registration_mode
from app.domains.membership.schedule import active_term, scheduled_terms
from tests.test_adr003_m2_codes_and_account import _insert_code
from tests.test_adr003_m3_membership_and_codes import _make_env, _setup_admin_and_trader

TRIAL = "/api/v1/admin/membership/trial"
BENEFIT = "/api/v1/auth/signup-benefit"
REDEEM = "/api/v1/account/redeem"


@pytest.fixture()
def members(public_workspace, tmp_path):
    client, db = _make_env(tmp_path)
    try:
        with client:
            yield client, db, *_setup_admin_and_trader(client, db)
    finally:
        db.close()


def test_invitation_and_gift_are_independent(members):
    c, db, admin, uid, trader = members
    assert c.get(BENEFIT).json() == {"days": 0, "name": ""}
    assert c.get(TRIAL, headers=trader).status_code == 403
    options = {"enabled": True, "days": 14, "revision": 0}
    assert c.put(TRIAL, json=options, headers=trader).status_code == 403
    assert c.put(TRIAL, json={**options, "days": 11}, headers=admin).status_code == 422
    assert c.put(TRIAL, json=options, headers=admin).json()["revision"] == 1
    assert c.put(TRIAL, json=options, headers=admin).status_code == 409
    set_registration_mode(db, "invite_only")
    assert c.get(BENEFIT).json()["days"] == 14
    signup = {"username": "test_fresh", "password": secrets.token_urlsafe(16)}
    route = "/api/v1/auth/register"
    assert c.post(route, json=signup).status_code >= 400
    invite = secrets.token_hex(10)
    _insert_code(db, invite, code_type="INVITE", max_uses=3)
    account = c.post(route, json={**signup, "invite_code": invite}).json()["user"]
    assert account["plan_code"] == "pro"
    assert c.get("/api/v1/account/membership", headers=trader).json()["plan_code"] == "free"
    rows = db.fetchall_dicts(
        "SELECT source,action,delta_days,order_id,amount_cents FROM membership_ledger WHERE user_id=?",
        [account["user_id"]],
    )
    assert rows == [dict(source="TRIAL", action="TRIAL", delta_days=14, order_id=None, amount_cents=None)]
    assert c.put("/api/v1/admin/plans/pro", json={"enabled": False}, headers=admin).status_code == 200
    assert c.get(BENEFIT).json()["days"] == 0
    assert c.put(TRIAL, json={**options, "revision": 1}, headers=admin).status_code == 409
    assert c.put(TRIAL, json={**options, "enabled": False, "revision": 1}, headers=admin).status_code == 200
    assert c.put("/api/v1/admin/plans/pro", json={"enabled": True}, headers=admin).status_code == 200
    assert (
        c.post(route, json={**signup, "username": "test_after", "invite_code": invite}).json()["user"][
            "plan_code"
        ]
        == "free"
    )


def test_preview_does_not_claim_and_receipt_is_bound_to_schedule(members):
    c, db, admin, uid, user = members
    path = f"/api/v1/admin/users/{uid}/membership"

    def grant(tier, days):
        return c.post(path, headers=admin, json={"plan_code": tier, "duration_days": days, "action": "grant"})

    def view(code):
        return c.post(REDEEM + "/preview", headers=user, json={"code": code}).json()

    def apply(code, p, **opts):
        return c.post(REDEEM, headers=user, json={"code": code, "receipt": p["receipt"], **opts})

    pro = secrets.token_hex(12)
    vip = secrets.token_hex(12)
    key = _insert_code(db, pro, duration_days=9)
    _insert_code(db, vip, plan_code="vip", duration_days=7)
    assert grant("pro", 14).json()["action"] == "GRANT"
    before = view(vip)
    assert grant("pro", 6).json()["action"] == "EXTEND"
    assert apply(vip, before).status_code == 409
    upgrade = view(vip)
    assert upgrade["action"] == "UPGRADE"
    assert len(upgrade["terms"]) == 2
    assert apply(vip, upgrade).status_code == 200
    assert grant("pro", 2).status_code == 409
    queue = view(pro)
    assert queue["action"] == "QUEUE"
    terms = queue["terms"]
    assert [t["added"] for t in terms] == [False, False, True]
    assert terms[0]["expires_at"] == terms[1]["starts_at"]
    assert terms[1]["expires_at"] == terms[2]["starts_at"]
    lengths = [
        datetime.fromisoformat(t["expires_at"]) - datetime.fromisoformat(t["starts_at"]) for t in terms
    ]
    assert lengths[0] == timedelta(days=7)
    assert timedelta(days=20, minutes=-1) < lengths[1] <= timedelta(days=20)
    assert lengths[2] == timedelta(days=9)
    assert apply(pro, queue).status_code == 409
    assert apply(pro, upgrade, queue=True).status_code == 409
    assert db.fetch_scalar("SELECT used_count FROM redemption_codes WHERE code_id=?", [key]) == 0
    assert apply(pro, queue, queue=True).status_code == 200
    assert apply(pro, queue, queue=True).status_code == 409
    member = c.get("/api/v1/account/membership", headers=user).json()
    assert member["plan_code"] == "vip" and len(member["scheduled_plans"]) == 2
    assert member["ledger"][0]["action"] == "QUEUE"
    assert pro.lower() not in str(member).lower()
    raw = db.fetchone_dict("SELECT * FROM user_memberships WHERE user_id=?", [uid])
    end = datetime.fromisoformat(terms[-1]["expires_at"])
    last = active_term(raw, end)
    assert last["expires_at"] == end and scheduled_terms(last) == []
    assert active_term(raw, end - timedelta(seconds=1))["plan_code"] == "pro"


def test_failed_ledger_rolls_back_claim_and_membership(members, monkeypatch):
    from app.domains.membership import codes_service

    c, db, _, uid, user = members
    code = secrets.token_hex(10)
    key = _insert_code(db, code)

    def fail(*args, **kwargs):
        raise RuntimeError("temporary ledger failure")

    monkeypatch.setattr(codes_service, "write_audit_log", fail)
    with pytest.raises(RuntimeError):
        codes_service.redeem_membership_code(db, uid, code)
    assert db.fetch_scalar("SELECT used_count FROM redemption_codes WHERE code_id=?", [key]) == 0
    assert db.fetch_scalar("SELECT count(*) FROM membership_ledger WHERE user_id=?", [uid]) == 0
    assert c.get("/api/v1/account/membership", headers=user).json()["plan_code"] == "free"


def test_starter_quotes_are_not_counted_against_member_limits(members):
    c, db, admin, uid, user = members
    url = "/api/v1/watchlist"
    items = c.get(url, headers=user).json()["items"]
    assert len(items) == 10
    assert all(x["starter"] for x in items)

    def count():
        return c.get("/api/v1/account/membership", headers=user).json()["usage"]["watchlist_used"]

    assert count() == 0
    assert (
        c.post(url, headers=user, json={"symbol": items[0]["symbol"], "group_name": "我的"}).status_code
        == 200
    )
    assert count() == 0
    assert c.post(url, headers=user, json={"symbol": "600000.SH"}).status_code == 200
    assert count() == 1
