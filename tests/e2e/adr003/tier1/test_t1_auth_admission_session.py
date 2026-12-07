"""Tier 1 Feature Tests: Auth Admission Gate, JWT Claims, Session Lifecycle & WS Auth (F-A3-01, F-A3-02, F-A3-05)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from helpers.auth_helpers import (
    auth_headers,
    create_batch_codes,
    decode_jwt_payload,
    login_admin,
    login_user,
    register_trader,
    temporary_registration_mode,
)
from helpers.contract_helpers import extract_items
from helpers.ws_helpers import ws_connect_intraday


@pytest.mark.tier1
@pytest.mark.feature("F-A3-01")
def test_t1_01_public_config_defaults_to_open(adr003_api_client: Any) -> None:
    """GET /api/v1/auth/public-config is unauthenticated and defaults to open registration."""
    resp = adr003_api_client.get("/api/v1/auth/public-config")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["registration_mode"] == "open"
    assert body["invite_required"] is False


@pytest.mark.tier1
@pytest.mark.feature("F-A3-01")
def test_t1_02_open_mode_registers_without_invite_code(adr003_api_client: Any) -> None:
    """In open mode, POST /api/v1/auth/register creates active trader with free plan without invite_code."""
    trader = register_trader(adr003_api_client)
    user = trader["user"]
    assert user["role"] == "trader"
    assert user.get("status", "active") == "active"
    assert user.get("must_change_password") is False
    assert user.get("plan_code", "free") == "free"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-01")
def test_t1_03_invite_only_rejects_registration_without_invite_code(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """In invite_only mode, public-config flags invite_required=True and register rejects missing invite_code."""
    admin = login_admin(adr003_api_client)
    with temporary_registration_mode(adr003_api_client, admin["headers"], "invite_only"):
        pub_resp = make_client().get("/api/v1/auth/public-config")
        assert pub_resp.status_code == 200
        assert pub_resp.json()["registration_mode"] == "invite_only"
        assert pub_resp.json()["invite_required"] is True

        reg_resp = make_client().post(
            "/api/v1/auth/register",
            json={"username": f"noinv_{uuid.uuid4().hex[:8]}", "password": f"Pwd!{uuid.uuid4().hex[:8]}"},
        )
        assert reg_resp.status_code in (400, 409, 422), reg_resp.text


@pytest.mark.tier1
@pytest.mark.feature("F-A3-01")
def test_t1_04_invite_only_accepts_valid_invite_code(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """In invite_only mode, a valid INVITE code allows trader registration and increments used_count."""
    admin = login_admin(adr003_api_client)
    with temporary_registration_mode(adr003_api_client, admin["headers"], "invite_only"):
        batch = create_batch_codes(
            adr003_api_client,
            admin["headers"],
            code_type="INVITE",
            count=1,
            max_uses=1,
        )
        invite_code = batch["codes"][0]
        trader = register_trader(make_client(), invite_code=invite_code)
        assert trader["user"]["role"] == "trader"

        codes_resp = adr003_api_client.get(
            "/api/v1/admin/codes",
            headers=admin["headers"],
            params={"code_type": "INVITE"},
        )
        assert codes_resp.status_code == 200
        items = extract_items(codes_resp.json())
        assert any(item.get("used_count", 0) >= 1 for item in items)


@pytest.mark.tier1
@pytest.mark.feature("F-A3-01")
def test_t1_05_closed_mode_blocks_public_registration(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """In closed mode, POST /api/v1/auth/register returns 403 even if invite_code is supplied."""
    admin = login_admin(adr003_api_client)
    with temporary_registration_mode(adr003_api_client, admin["headers"], "closed"):
        pub_resp = make_client().get("/api/v1/auth/public-config")
        assert pub_resp.status_code == 200
        assert pub_resp.json()["registration_mode"] == "closed"
        assert pub_resp.json()["invite_required"] is False

        reg_resp = make_client().post(
            "/api/v1/auth/register",
            json={"username": f"closed_{uuid.uuid4().hex[:8]}", "password": f"Pwd!{uuid.uuid4().hex[:8]}"},
        )
        assert reg_resp.status_code == 403, reg_resp.text


@pytest.mark.tier1
@pytest.mark.feature("F-A3-01")
def test_t1_06_admin_can_create_user_when_registration_closed(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """Admin manual user creation via POST /api/v1/admin/users succeeds while registration_mode=closed."""
    admin = login_admin(adr003_api_client)
    with temporary_registration_mode(adr003_api_client, admin["headers"], "closed"):
        uname = f"manual_{uuid.uuid4().hex[:8]}"
        pwd = f"Man!{uuid.uuid4().hex[:10]}"
        create_resp = adr003_api_client.post(
            "/api/v1/admin/users",
            headers=admin["headers"],
            json={"username": uname, "password": pwd, "display_name": "后台开户测试", "role": "trader"},
        )
        assert create_resp.status_code in (200, 201), create_resp.text

        logged = login_user(make_client(), uname, pwd)
        assert logged["user"]["username"] == uname


@pytest.mark.tier1
@pytest.mark.feature("F-A3-02")
def test_t1_07_jwt_claims_include_ver_sid_and_tightened_exp(adr003_api_client: Any) -> None:
    """Access JWT includes sub, username, role, ver (>=1), sid, iat, exp with tightened <=3600s TTL."""
    trader = register_trader(adr003_api_client)
    claims = trader["claims"]
    assert claims.get("sub") == trader["user"]["user_id"]
    assert claims.get("username") == trader["username"]
    assert claims.get("role") == "trader"
    assert isinstance(claims.get("ver"), int) and claims["ver"] >= 1
    assert isinstance(claims.get("sid"), str) and len(claims["sid"]) >= 8
    ttl_seconds = int(claims["exp"]) - int(claims["iat"])
    assert 60 <= ttl_seconds <= 3600, f"Expected tightened JWT TTL <= 3600s, got {ttl_seconds}s"


@pytest.mark.tier1
@pytest.mark.feature("F-A3-02")
@pytest.mark.feature("F-A3-05")
def test_t1_08_login_records_success_event_and_auth_user_fields(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """POST /api/v1/auth/login returns complete AuthUser schema and records SUCCESS in login_events."""
    trader_client = make_client()
    reg = register_trader(trader_client)
    logged = login_user(
        make_client(),
        reg["username"],
        reg["password"],
        user_agent="Mozilla/5.0 (Macintosh) Chrome/158.0",
    )
    user = logged["user"]
    for key in ("user_id", "username", "display_name", "role", "status", "must_change_password", "plan_code"):
        assert key in user, f"Missing AuthUser field: {key}"
    assert user["status"] == "active"

    admin = login_admin(adr003_api_client)
    detail_resp = adr003_api_client.get(
        f"/api/v1/admin/users/{user['user_id']}",
        headers=admin["headers"],
    )
    assert detail_resp.status_code == 200, detail_resp.text
    login_events = detail_resp.json().get("login_events") or []
    assert any(ev.get("outcome") == "SUCCESS" for ev in login_events)


@pytest.mark.tier1
@pytest.mark.feature("F-A3-02")
def test_t1_09_refresh_rotates_token_and_preserves_session_id(make_client: Any) -> None:
    """POST /api/v1/auth/refresh rotates refresh cookie while preserving the same JWT sid claim."""
    client = make_client()
    reg = register_trader(client)
    old_sid = reg["claims"]["sid"]
    old_refresh_cookie = client.cookies.get("pgc_refresh_token")
    assert old_refresh_cookie

    ref_resp = client.post("/api/v1/auth/refresh")
    assert ref_resp.status_code == 200, ref_resp.text
    new_token = ref_resp.json()["access_token"]
    new_claims = decode_jwt_payload(new_token)
    assert new_claims["sid"] == old_sid

    # Replay of old refresh cookie must be rejected
    replay_client = make_client()
    replay_client.cookies.set("pgc_refresh_token", old_refresh_cookie)
    replay_resp = replay_client.post("/api/v1/auth/refresh")
    assert replay_resp.status_code == 401


@pytest.mark.tier1
@pytest.mark.feature("F-A3-02")
def test_t1_10_logout_revokes_session_and_clears_cookies(make_client: Any) -> None:
    """POST /api/v1/auth/logout clears cookies and revokes session so subsequent /auth/me & /refresh fail 401."""
    client = make_client()
    reg = register_trader(client)
    out = client.post("/api/v1/auth/logout")
    assert out.status_code == 200, out.text

    # Bearer token from revoked sid must fail /auth/me
    me_resp = client.get("/api/v1/auth/me", headers=reg["headers"])
    assert me_resp.status_code == 401

    ref_resp = client.post("/api/v1/auth/refresh")
    assert ref_resp.status_code == 401


@pytest.mark.tier1
@pytest.mark.feature("F-A3-02")
def test_t1_11_ws_intraday_accepts_valid_token_and_cookie(make_client: Any) -> None:
    """/ws/v1/intraday-flash accepts authenticated token/cookie and responds to ping."""
    client = make_client()
    trader = register_trader(client)
    with ws_connect_intraday(client, token=trader["access_token"]) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "session_status"
        ws.send_json({"type": "ping"})
        reply = ws.receive_json()
        assert reply["type"] in ("pong", "vwap_tick", "heartbeat")


@pytest.mark.tier1
@pytest.mark.feature("F-A3-02")
def test_t1_12_ws_intraday_rejects_already_revoked_session(
    adr003_api_client: Any,
    make_client: Any,
) -> None:
    """/ws/v1/intraday-flash closes immediately when connecting with a revoked session JWT."""
    client = make_client()
    trader = register_trader(client)
    admin = login_admin(adr003_api_client)

    kick = adr003_api_client.post(
        f"/api/v1/admin/users/{trader['user']['user_id']}/force-logout",
        headers=admin["headers"],
    )
    assert kick.status_code == 200, kick.text

    from starlette.websockets import WebSocketDisconnect
    from websockets.exceptions import ConnectionClosed, InvalidHandshake

    closed_or_rejected = False
    try:
        with ws_connect_intraday(client, token=trader["access_token"]) as ws:
            msg = ws.receive_json(timeout=3.0)
            if isinstance(msg, dict) and msg.get("type") == "force_logout":
                try:
                    _ = ws.receive_json(timeout=2.0)
                except TimeoutError as exc:
                    raise AssertionError("Server sent force_logout but did not close WebSocket") from exc
                except (WebSocketDisconnect, ConnectionClosed, OSError):
                    pass
                closed_or_rejected = True
            else:
                frame = ws.expect_force_logout(timeout=3.0)
                assert frame["type"] == "force_logout"
                closed_or_rejected = True
    except TimeoutError as exc:
        raise AssertionError("Revoked session WebSocket stayed open without closing or sending force_logout") from exc
    except (WebSocketDisconnect, ConnectionClosed, InvalidHandshake, OSError):
        closed_or_rejected = True
    assert closed_or_rejected, "Revoked session WebSocket was neither rejected nor force-logged-out"
    # Confirm HTTP also fails with 401
    assert client.get("/api/v1/auth/me", headers=auth_headers(trader["access_token"])).status_code == 401
