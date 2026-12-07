"""Tier 2 Boundary & Concurrency Tests: Auth Gate, Brute-Force 429, JWT & Session Revocation (F-A3-01, F-A3-02)."""

from __future__ import annotations

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from helpers.auth_helpers import (
    auth_headers,
    create_batch_codes,
    login_admin,
    login_user,
    register_trader,
    temporary_registration_mode,
)
from helpers.contract_helpers import extract_items


@pytest.mark.tier2
@pytest.mark.feature("F-A3-01")
def test_t2_01_concurrent_single_use_invite_code_registration_race(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """N=6 concurrent registrations using 1 single-use INVITE code yield exactly 1 success and N-1 rejections."""
    admin = login_admin(adr003_api_client)
    with temporary_registration_mode(adr003_api_client, admin["headers"], "invite_only"):
        invite_code = create_batch_codes(
            adr003_api_client,
            admin["headers"],
            code_type="INVITE",
            count=1,
            max_uses=1,
        )["codes"][0]

        n_threads = 6
        barrier = threading.Barrier(n_threads)
        clients = [make_client() for _ in range(n_threads)]

        def _attempt(idx: int) -> int:
            barrier.wait(timeout=5.0)
            resp = clients[idx].post(
                "/api/v1/auth/register",
                json={
                    "username": f"race_inv_{idx}_{uuid.uuid4().hex[:6]}",
                    "password": f"Pwd!{uuid.uuid4().hex[:8]}",
                    "invite_code": invite_code,
                },
            )
            return resp.status_code

        with ThreadPoolExecutor(max_workers=n_threads) as pool:
            statuses = list(pool.map(_attempt, range(n_threads)))

        ok_count = sum(1 for s in statuses if s in (200, 201))
        fail_count = sum(1 for s in statuses if s in (400, 409))
        assert ok_count == 1, f"Expected exactly 1 winner, got {statuses}"
        assert fail_count == n_threads - 1, f"Expected {n_threads - 1} rejections, got {statuses}"


@pytest.mark.tier2
@pytest.mark.feature("F-A3-01")
def test_t2_02_invite_only_rejects_blank_unknown_expired_void_and_membership_codes(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """In invite_only mode, blank, nonexistent, expired, voided, and MEMBERSHIP codes are rejected."""
    admin = login_admin(adr003_api_client)
    with temporary_registration_mode(adr003_api_client, admin["headers"], "invite_only"):
        past_iso = (datetime.now(UTC) - timedelta(days=2)).isoformat()
        expired_inv = create_batch_codes(
            adr003_api_client,
            admin["headers"],
            code_type="INVITE",
            count=1,
            max_uses=1,
            expires_at=past_iso,
        )["codes"][0]
        void_batch = create_batch_codes(
            adr003_api_client,
            admin["headers"],
            code_type="INVITE",
            count=1,
            max_uses=1,
        )
        void_inv = void_batch["codes"][0]
        codes_list = extract_items(
            adr003_api_client.get(
                "/api/v1/admin/codes",
                headers=admin["headers"],
                params={"code_type": "INVITE"},
            ).json()
        )
        # Void the active invite code (newest without expiration or status ACTIVE)
        for row in codes_list:
            if row.get("status") == "ACTIVE":
                adr003_api_client.post(f"/api/v1/admin/codes/{row['code_id']}/void", headers=admin["headers"])

        membership_code = create_batch_codes(
            adr003_api_client,
            admin["headers"],
            code_type="MEMBERSHIP",
            count=1,
            plan_code="pro",
            duration_days=30,
        )["codes"][0]

        for bad_code in ("", "   ", "INVALID-INVITE-9999", expired_inv, void_inv, membership_code):
            resp = make_client().post(
                "/api/v1/auth/register",
                json={
                    "username": f"badinv_{uuid.uuid4().hex[:8]}",
                    "password": f"Pwd!{uuid.uuid4().hex[:8]}",
                    "invite_code": bad_code,
                },
            )
            assert resp.status_code in (400, 404, 409, 422), (
                f"Bad invite_code {bad_code!r} unexpectedly returned {resp.status_code}: {resp.text}"
            )


@pytest.mark.tier2
@pytest.mark.feature("F-A3-01")
def test_t2_03_invite_only_rejects_exhausted_multi_use_invite_code(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Multi-use INVITE code (max_uses=2) permits 2 registrations and rejects the 3rd with 409."""
    admin = login_admin(adr003_api_client)
    with temporary_registration_mode(adr003_api_client, admin["headers"], "invite_only"):
        inv_code = create_batch_codes(
            adr003_api_client,
            admin["headers"],
            code_type="INVITE",
            count=1,
            max_uses=2,
        )["codes"][0]

        register_trader(make_client(), invite_code=inv_code)
        register_trader(make_client(), invite_code=inv_code)

        third = make_client().post(
            "/api/v1/auth/register",
            json={
                "username": f"third_{uuid.uuid4().hex[:8]}",
                "password": f"Pwd!{uuid.uuid4().hex[:8]}",
                "invite_code": inv_code,
            },
        )
        assert third.status_code in (400, 409), third.text


@pytest.mark.tier2
@pytest.mark.feature("F-A3-01")
def test_t2_04_register_rejects_duplicate_username_409_and_short_password(make_client: Any) -> None:
    """Duplicate username returns 409; password shorter than 6 chars returns 400/422."""
    c1 = make_client()
    trader = register_trader(c1)

    dup = make_client().post(
        "/api/v1/auth/register",
        json={"username": trader["username"], "password": f"Pwd!{uuid.uuid4().hex[:8]}"},
    )
    assert dup.status_code == 409, dup.text

    short = make_client().post(
        "/api/v1/auth/register",
        json={"username": f"short_{uuid.uuid4().hex[:8]}", "password": "123"},
    )
    assert short.status_code in (400, 422), short.text


@pytest.mark.tier2
@pytest.mark.feature("F-A3-01")
def test_t2_05_invite_code_case_insensitive_and_whitespace_trimmed(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """INVITE code lookup normalizes lowercase and surrounding whitespace before SHA-256 verification."""
    admin = login_admin(adr003_api_client)
    with temporary_registration_mode(adr003_api_client, admin["headers"], "invite_only"):
        inv_code = create_batch_codes(
            adr003_api_client,
            admin["headers"],
            code_type="INVITE",
            count=1,
            max_uses=1,
        )["codes"][0]
        noisy = f"  {inv_code.lower()}  "
        trader = register_trader(make_client(), invite_code=noisy)
        assert trader["user"]["role"] == "trader"


@pytest.mark.tier2
@pytest.mark.feature("F-A3-01")
def test_t2_06_invalid_registration_mode_update_rejected(adr003_api_client: Any) -> None:
    """PUT /api/v1/admin/settings rejects unsupported registration_mode values with 400/422."""
    admin = login_admin(adr003_api_client)
    resp = adr003_api_client.put(
        "/api/v1/admin/settings",
        headers=admin["headers"],
        json={"registration_mode": "public_free_for_all"},
    )
    assert resp.status_code in (400, 422), resp.text


@pytest.mark.tier2
@pytest.mark.feature("F-A3-02")
def test_t2_07_login_brute_force_triggers_429_with_retry_after_and_events(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Repeated failed logins trigger 429 + Retry-After, block valid login during cooldown, and log events."""
    trader = register_trader(make_client())
    saw_429 = False
    retry_after = ""
    for _ in range(12):
        r = make_client().post(
            "/api/v1/auth/login",
            json={"username": trader["username"], "password": "WrongPassword999"},
        )
        if r.status_code == 429:
            saw_429 = True
            retry_after = r.headers.get("retry-after", "")
            break
        assert r.status_code == 401
    assert saw_429, "Expected login brute-force limiter to trigger 429"
    assert retry_after and int(float(retry_after)) > 0

    # Valid password during cooldown must also be rate-limited
    valid_during_cooldown = make_client().post(
        "/api/v1/auth/login",
        json={"username": trader["username"], "password": trader["password"]},
    )
    assert valid_during_cooldown.status_code == 429

    admin = login_admin(adr003_api_client)
    detail = adr003_api_client.get(
        f"/api/v1/admin/users/{trader['user']['user_id']}",
        headers=admin["headers"],
    ).json()
    reasons = {ev.get("failure_reason") for ev in detail.get("login_events", [])}
    assert "BAD_PASSWORD" in reasons
    assert "RATE_LIMITED" in reasons


@pytest.mark.tier2
@pytest.mark.feature("F-A3-02")
def test_t2_08_login_brute_force_isolates_across_usernames(make_client: Any) -> None:
    """Brute-force lockout on user Alice does NOT lock out unrelated user Bob from the same IP."""
    alice = register_trader(make_client())
    bob = register_trader(make_client())
    for _ in range(12):
        r = make_client().post(
            "/api/v1/auth/login",
            json={"username": alice["username"], "password": "WrongPassword999"},
        )
        if r.status_code == 429:
            break

    bob_login = login_user(make_client(), bob["username"], bob["password"])
    assert bob_login["user"]["username"] == bob["username"]


@pytest.mark.tier2
@pytest.mark.feature("F-A3-02")
def test_t2_09_tampered_and_malformed_jwt_rejected_with_401(make_client: Any) -> None:
    """Tampered signature or malformed Bearer JWT returns 401 on protected endpoints."""
    client = make_client()
    trader = register_trader(client)
    parts = trader["access_token"].split(".")
    tampered = f"{parts[0]}.{parts[1]}.tamperedsignature000"

    assert client.get("/api/v1/auth/me", headers=auth_headers(tampered)).status_code == 401
    assert client.get("/api/v1/auth/me", headers=auth_headers("not.a.jwt")).status_code == 401


@pytest.mark.tier2
@pytest.mark.feature("F-A3-02")
def test_t2_10_token_version_mismatch_invalidates_jwt_immediately(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Admin force-logout increments token_version so cached or stale JWTs immediately return 401."""
    c1 = make_client()
    trader = register_trader(c1)
    # Prime auth cache with /auth/me
    assert c1.get("/api/v1/auth/me", headers=trader["headers"]).status_code == 200

    admin = login_admin(adr003_api_client)
    kick = adr003_api_client.post(
        f"/api/v1/admin/users/{trader['user']['user_id']}/force-logout",
        headers=admin["headers"],
    )
    assert kick.status_code == 200, kick.text

    # Immediately rejected even though JWT exp is still valid
    assert c1.get("/api/v1/auth/me", headers=trader["headers"]).status_code == 401
    assert c1.get("/api/v1/account/profile", headers=trader["headers"]).status_code == 401


@pytest.mark.tier2
@pytest.mark.feature("F-A3-02")
def test_t2_11_refresh_token_reuse_after_rotation_rejected_401(make_client: Any) -> None:
    """Replaying a rotated pgc_refresh_token cookie returns 401."""
    client = make_client()
    register_trader(client)
    first_cookie = client.cookies.get("pgc_refresh_token")
    assert first_cookie

    r1 = client.post("/api/v1/auth/refresh")
    assert r1.status_code == 200

    replay = make_client()
    replay.cookies.set("pgc_refresh_token", first_cookie)
    r2 = replay.post("/api/v1/auth/refresh")
    assert r2.status_code == 401


@pytest.mark.tier2
@pytest.mark.feature("F-A3-02")
def test_t2_12_disabled_user_cannot_login_or_refresh_and_logs_account_disabled(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Disabled user gets 401/403 on login, 401 on refresh, and ACCOUNT_DISABLED in login_events."""
    c1 = make_client()
    trader = register_trader(c1)
    uid = trader["user"]["user_id"]
    admin = login_admin(adr003_api_client)

    dis = adr003_api_client.post(
        f"/api/v1/admin/users/{uid}/status",
        headers=admin["headers"],
        json={"status": "disabled", "reason": "恶意刷单封禁"},
    )
    assert dis.status_code == 200, dis.text

    login_attempt = make_client().post(
        "/api/v1/auth/login",
        json={"username": trader["username"], "password": trader["password"]},
    )
    assert login_attempt.status_code in (401, 403), login_attempt.text
    assert c1.post("/api/v1/auth/refresh").status_code == 401

    if not os.environ.get("PGC_E2E_API_URL"):
        detail = adr003_api_client.get(f"/api/v1/admin/users/{uid}", headers=admin["headers"]).json()
        reasons = {ev.get("failure_reason") for ev in detail.get("login_events", [])}
        assert "ACCOUNT_DISABLED" in reasons


@pytest.mark.tier2
@pytest.mark.feature("F-A3-02")
def test_t2_13_account_password_rejects_wrong_old_and_short_new_password(make_client: Any) -> None:
    """POST /api/v1/account/password rejects wrong old_password (400/401) and <6 char new_password (400/422)."""
    client = make_client()
    trader = register_trader(client)

    wrong_old = client.post(
        "/api/v1/account/password",
        headers=trader["headers"],
        json={"old_password": "DefinitelyWrongPassword!", "new_password": "ValidNewPwd123"},
    )
    assert wrong_old.status_code in (400, 401), wrong_old.text

    short_new = client.post(
        "/api/v1/account/password",
        headers=trader["headers"],
        json={"old_password": trader["password"], "new_password": "123"},
    )
    assert short_new.status_code in (400, 422), short_new.text


@pytest.mark.tier2
@pytest.mark.feature("F-A3-02")
def test_t2_14_account_session_kick_rejects_other_users_or_missing_sid(make_client: Any) -> None:
    """User A cannot kick User B's session_id or nonexistent session_id (403/404)."""
    alice_c = make_client()
    alice = register_trader(alice_c)
    bob = register_trader(make_client())
    bob_sid = bob["claims"]["sid"]

    cross_kick = alice_c.delete(f"/api/v1/account/sessions/{bob_sid}", headers=alice["headers"])
    assert cross_kick.status_code in (403, 404), cross_kick.text

    missing_kick = alice_c.delete(
        f"/api/v1/account/sessions/{uuid.uuid4()}",
        headers=alice["headers"],
    )
    assert missing_kick.status_code == 404, missing_kick.text
