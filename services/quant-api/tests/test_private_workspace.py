"""Default private access, scoped guest opt-in, and actual invitation-based sign-up."""

from __future__ import annotations

from hashlib import sha256

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.admin.settings_store import KEY_ALLOW_GUEST_WORKSPACE, set_registration_mode, set_setting
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton


@pytest.fixture
def workspace(tmp_path):
    db = DuckDBClient(tmp_path / "private.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    try:
        with TestClient(create_app()) as client:
            yield client, db
    finally:
        reset_db_singleton(None)


def test_workspace_invite_and_both_markets(workspace):
    client, db = workspace
    assert client.get("/api/v1/auth/public-config").json() == {
        "registration_mode": "invite_only",
        "invite_required": True,
        "allow_guest_workspace": False,
        "us_market_enabled": False,
    }
    assert not db.fetch_scalar("SELECT COUNT(*) FROM users WHERE user_id = 'user-demo-trader'")
    for path in (
        "/overview/rolling20d",
        "/market/search?q=600519",
        "/us/universe",
        "/system/status",
        "/watchlist",
    ):
        assert client.get("/api/v1" + path).status_code == 401
    feeds = ("/ws/v1/intraday-flash", "/ws/us/options")
    for path in feeds:
        with pytest.raises(WebSocketDisconnect) as exc, client.websocket_connect(path) as ws:
            ws.receive_json()
        assert exc.value.code == 4001
    signup = {"username": "private_researcher", "password": "temporary123"}
    assert client.post("/api/v1/auth/register", json=signup).status_code == 400
    invite = "PRIVATE-TEST"
    db.execute(
        """
        INSERT INTO redemption_codes (
            code_id, code_hash, code_prefix, code_display, code_type, batch_no, max_uses, used_count, status
        ) VALUES ('invite-test', ?, 'PRIVATE', 'PRI***', 'INVITE', 'TEST', 1, 0, 'ACTIVE')
        """,
        [sha256(invite.encode()).hexdigest()],
    )
    registration = client.post("/api/v1/auth/register", json={**signup, "invite_code": invite})
    assert registration.status_code == 200
    viewer = registration.json()["user"]["user_id"]
    assert client.get("/api/v1/watchlist").status_code == 200
    for path in feeds:
        with client.websocket_connect(path) as ws:
            hello = ws.receive_json()
            assert hello["type"] == "session_status" and hello["viewer_id"] == viewer
    set_registration_mode(db, "closed")
    client.cookies.clear()
    assert client.post("/api/v1/auth/login", json=signup).status_code == 200
    assert client.get("/api/v1/watchlist").status_code == 200


def test_guest_access_is_explicit_read_only_and_independent_of_registration(workspace):
    client, db = workspace
    set_registration_mode(db, "open")
    assert client.get("/api/v1/watchlist").status_code == 401
    set_setting(db, KEY_ALLOW_GUEST_WORKSPACE, True)
    for path in ("/ws/v1/intraday-flash", "/ws/us/options"):
        with client.websocket_connect(path) as ws:
            assert ws.receive_json()["viewer_id"] is None
    assert client.get("/api/v1/watchlist").status_code == 200
    assert client.post("/api/v1/watchlist", json={"symbol": "600519.SH"}).status_code == 401
    assert client.get("/api/v1/account/membership").status_code == 401
    assert client.get("/api/v1/admin/settings").status_code == 401
    set_setting(db, KEY_ALLOW_GUEST_WORKSPACE, False)
    assert client.get("/api/v1/watchlist").status_code == 401


@pytest.mark.parametrize("path", ["/ws/v1/intraday-flash", "/ws/us/options"])
def test_origin_cookie_only_and_revoked_session(workspace, path):
    from app.config import get_settings

    client, db = workspace
    set_registration_mode(db, "open")
    signup = {"username": "ws_member", "password": "temporary123"}
    token = client.post("/api/v1/auth/register", json=signup).json()["access_token"]
    with (
        pytest.raises(WebSocketDisconnect) as denied,
        client.websocket_connect(path, headers={"Origin": "https://unrelated.example"}),
    ):
        pytest.fail("origin was accepted")
    assert denied.value.code == 1008
    with client.websocket_connect(path, headers={"Origin": get_settings().cors_origin_list()[0]}) as ws:
        assert ws.receive_json()["viewer_id"]
    client.cookies.clear()
    with (
        pytest.raises(WebSocketDisconnect) as rejected,
        client.websocket_connect(path + "?token=" + token) as ws,
    ):
        ws.receive_json()
    assert rejected.value.code == 4001
    set_setting(db, KEY_ALLOW_GUEST_WORKSPACE, True)
    client.post("/api/v1/auth/logout", headers={"Authorization": "Bearer " + token})
    for bad in (token, "invalid"):
        with client.websocket_connect(path, headers={"cookie": "pgc_access_token=" + bad}) as ws:
            assert ws.receive_json()["type"] == "force_logout"
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 4001


def test_username_lookup_is_open_only_and_rate_limited(workspace):
    client, db = workspace
    path = "/api/v1/auth/check-username?username=member"
    for mode in ("invite_only", "closed"):
        set_registration_mode(db, mode)
        assert client.get(path).status_code == 403
    set_registration_mode(db, "open")
    assert all(client.get(path).status_code == 200 for _ in range(28))
    assert client.get(path).status_code == 429


def test_demo_messages_and_internal_routes(workspace, monkeypatch):
    from app.routes import agents
    from app.services.agent_service import _save_agent_pair

    client, db = workspace
    _save_agent_pair(db, "user-demo-trader", "analyst", "600001.SH", "question", "answer")
    assert db.fetch_scalar("SELECT COUNT(*) FROM agent_messages") == 0
    set_setting(db, KEY_ALLOW_GUEST_WORKSPACE, True)
    config = dict(
        llm_configured=True,
        base_url="http://internal.example",
        model="internal",
        engine_mode="remote",
        tier_routes={"fast": {"base_url": "http://internal.example"}},
    )
    monkeypatch.setattr(agents, "get_redacted_llm_status", lambda db: config)
    result = client.get("/api/v1/agents/config")
    assert result.status_code == 200 and "internal" not in result.text
    assert result.json()["llm_configured"]


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/input",
        "https://",
        "https://name:pass@example.org",
        "https://name@example.org",
        "https://bad host",
        "http://host:99999",
    ],
)
def test_invalid_llm_endpoint_rejected_before_writes(url):
    from fastapi import HTTPException

    from app.services.llm_config_service import set_runtime_llm_config

    for key in (dict(base_url=url), dict(base_url=None, tier_routes={"fast": {"base_url": url}})):
        with pytest.raises(HTTPException) as exc:
            set_runtime_llm_config(**key, model=None, api_key=None)
        assert exc.value.status_code == 422 and url not in str(exc.value)


def test_password_change_invalidates_orphaned_access_token(workspace):
    from app.auth.security import AuthUser, create_access_token

    client, db = workspace
    set_registration_mode(db, "open")
    data = client.post(
        "/api/v1/auth/register", json={"username": "rotator", "password": "temporary123"}
    ).json()
    orphan = create_access_token(AuthUser(**data["user"]), session_id="no-refresh-record")
    bearer = {"Authorization": "Bearer " + orphan}
    assert client.get("/api/v1/auth/me", headers=bearer).is_success
    previous = client.cookies["pgc_refresh_token"]
    changed = client.post(
        "/api/v1/account/password", json={"old_password": "temporary123", "new_password": "changed456"}
    )
    assert changed.is_success
    assert client.get("/api/v1/auth/me", headers=bearer).status_code == 401
    assert client.get("/api/v1/auth/me").is_success
    assert (
        client.post("/api/v1/auth/refresh", headers={"cookie": "pgc_refresh_token=" + previous}).status_code
        == 401
    )
    assert client.post("/api/v1/auth/refresh").is_success


def test_invalid_persisted_route_does_not_break_startup_or_reuse_partial_settings(monkeypatch):
    from app.services import llm_config_service as config

    monkeypatch.setattr(config, "_runtime_llm_cfg", {})
    monkeypatch.setattr(config, "get_setting", lambda *args: {
        "base_url": "https://safe.example", "tier_routes": {"fast": {"base_url": "file:///bad"}}
    })
    assert config.load_persisted_llm_config(object()) == {}


def test_guest_socket_still_ignores_malformed_ping(workspace):
    client, db = workspace
    set_setting(db, KEY_ALLOW_GUEST_WORKSPACE, True)
    with client.websocket_connect("/ws/us/options") as socket:
        assert not socket.receive_json()["synthetic_ticks"]
        socket.send_text("not-json-{{{")
        socket.send_json({"type": "ping"})
        pong = socket.receive_json()
        assert pong["type"] == "pong" and not pong["synthetic_ticks"]
