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
        "registration_mode": "invite_only", "invite_required": True, "allow_guest_workspace": False,
    }
    assert not db.fetch_scalar("SELECT COUNT(*) FROM users WHERE user_id = 'user-demo-trader'")
    for path in ("/overview/rolling20d", "/market/search?q=600519", "/us/universe", "/system/status", "/watchlist"):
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
