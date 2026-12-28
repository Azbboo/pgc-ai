"""S42 public visibility, initial-password gates, trusted peers and read-only liveness."""

import asyncio
import json
import os
from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.auth.security import ACCESS_COOKIE_NAME, AuthUser, create_user_account
from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZAdapter
from app.domains.admin.settings_store import (
    KEY_US_MARKET_ENABLED,
    set_setting,
    us_market_enabled,
)
from app.domains.admin.users_service import reset_user_password
from app.domains.audit.logger import extract_client_context
from app.domains.market import sessions
from app.domains.overview import freshness
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import (
    BARRAGE_EVENTS_CHANNEL,
    CONTROL_EVENTS_CHANNEL,
    INTRADAY_EVENTS_CHANNEL,
    US_ALERT_CHANNEL,
)
from app.main import create_app
from app.storage.duckdb_client import get_db, reset_db_singleton
from app.ws import market_connection

PUBLIC = "/api/v1/auth/public-config"
ADMIN = "/api/v1/admin/settings"
HEALTH = "/api/v1/health"
SNAPSHOT = "pgc:market:snapshot:latest"
FEEDS = {
    "/ws/v1/intraday-flash": INTRADAY_EVENTS_CHANNEL,
    "/ws/us/options": US_ALERT_CHANNEL,
    "/ws/v1/barrage": BARRAGE_EVENTS_CHANNEL,
}


@pytest.fixture
def workspace(monkeypatch):
    monkeypatch.setenv("ENABLE_EMBEDDED_SCHEDULERS", "false")
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "false")
    get_settings.cache_clear()
    reset_db_singleton(None)
    try:
        with TestClient(create_app()) as client:
            yield client, get_db()
    finally:
        reset_db_singleton(None)


def _login(client, name, password):
    response = client.post("/api/v1/auth/login", json={"username": name, "password": password})
    assert response.status_code == 200
    return response.json()["user"]


def test_us_market_defaults_and_deployment_override(workspace, monkeypatch):
    client, db = workspace
    assert client.get(PUBLIC).json()["us_market_enabled"] is False
    monkeypatch.setenv("MASSIVE_API_KEY", "   ")
    get_settings.cache_clear()
    assert client.get(PUBLIC).json()["us_market_enabled"] is False
    monkeypatch.setenv("MASSIVE_API_KEY", token_urlsafe())
    get_settings.cache_clear()
    assert client.get(PUBLIC).json()["us_market_enabled"] is True
    monkeypatch.setenv("PGC_DEFAULT_US_MARKET_ENABLED", "false")
    get_settings.cache_clear()
    assert client.get(PUBLIC).json()["us_market_enabled"] is False
    set_setting(db, KEY_US_MARKET_ENABLED, "invalid")
    assert us_market_enabled(db, Settings(MASSIVE_API_KEY="", PGC_DEFAULT_US_MARKET_ENABLED=True))


def test_admin_visibility_persists_and_is_audited(workspace):
    client, db = workspace
    password = token_urlsafe()
    admin = create_user_account(db, "beta_admin", password)
    db.execute("UPDATE users SET role='admin' WHERE user_id=?", [admin.user_id])
    _login(client, admin.username, password)
    assert client.get(ADMIN).json()["us_market_enabled"] is False
    for enabled in (True, False):
        change = client.put(ADMIN, json={"us_market_enabled": enabled})
        assert change.status_code == 200
        assert change.json()["us_market_enabled"] is enabled
        saved = client.get(ADMIN).json()
        assert saved["us_market_enabled"] is enabled and saved["updated_at"]
        assert client.get(PUBLIC).json()["us_market_enabled"] is enabled
        assert db.fetch_scalar(
            "SELECT updated_by FROM platform_settings WHERE setting_key=?", [KEY_US_MARKET_ENABLED]
        ) == admin.user_id
    rows = db.fetchall_dicts(
        """SELECT before_json, after_json FROM audit_logs
           WHERE actor_user_id=? AND action='system_config_update' ORDER BY created_at""",
        [admin.user_id],
    )
    assert [
        (json.loads(r["before_json"])["us_market_enabled"], json.loads(r["after_json"])["us_market_enabled"])
        for r in rows
    ] == [(False, True), (True, False)]
    assert us_market_enabled(db, Settings(PGC_DEFAULT_US_MARKET_ENABLED=True)) is False
    member = create_user_account(db, "beta_viewer", password)
    _login(client, member.username, password)
    assert client.put(ADMIN, json={"us_market_enabled": True}).status_code == 403
    assert client.get("/api/v1/us/universe").status_code == 200


def test_initial_password_blocks_http_and_all_streams_even_with_guest_access(public_workspace, workspace):
    client, db = workspace
    password = token_urlsafe()
    user = create_user_account(db, "initial_member", password)
    db.execute("UPDATE users SET must_change_password=TRUE WHERE user_id=?", [user.user_id])
    assert _login(client, user.username, password)["must_change_password"]
    runtime = get_redis_runtime()
    # A cache entry from an older API must not grant access by omitting the flag.
    runtime.set_auth_cache(user.user_id, {"status": "active", "token_version": 1})
    assert client.get("/api/v1/auth/me/").json()["user"]["must_change_password"] is True
    assert runtime.get_auth_cache(user.user_id)["must_change_password"] is True
    assert client.get(PUBLIC).status_code == client.get(HEALTH).status_code == 200
    assert client.post("/api/v1/auth/refresh").status_code == 200
    before = db.fetchone_dict("SELECT token_version, password_hash FROM users WHERE user_id=?", [user.user_id])
    for reused in (password, f" {password} "):
        rejected = client.post("/api/v1/account/password", json={"old_password": password, "new_password": reused})
        assert rejected.status_code == 400
        assert rejected.json()["detail"] == "新密码不能与当前密码相同，请重新设置。"
        assert db.fetch_scalar("SELECT must_change_password FROM users WHERE user_id=?", [user.user_id]) is True
        assert db.fetchone_dict("SELECT token_version, password_hash FROM users WHERE user_id=?", [user.user_id]) == before
        assert client.get("/api/v1/auth/me").json()["user"]["must_change_password"] is True
    paths = ("/api/v1/watchlist", "/api/v1/barrage/recent", "/api/v1/account/profile")
    for path in paths:
        denied = client.get(path)
        assert denied.status_code == 403
        assert denied.json() == {
            "detail": {"reason": "PASSWORD_CHANGE_REQUIRED", "message": "请先修改初始密码后再继续使用。"}
        }
    for path in ("/ws/v1/barrage", "/ws/v1/intraday-flash", "/ws/us/options"):
        with pytest.raises(WebSocketDisconnect) as closed, client.websocket_connect(path) as ws:
            ws.receive_json()
        assert closed.value.code == 1008
    assert client.post("/api/v1/auth/logout").status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401
    _login(client, user.username, password)
    changed = client.post(
        "/api/v1/account/password", json={"old_password": password, "new_password": token_urlsafe()},
    )
    assert changed.status_code == 200
    assert changed.json()["must_change_password"] is False
    assert client.get("/api/v1/auth/me").json()["user"]["must_change_password"] is False
    assert runtime.get_auth_cache(user.user_id)["must_change_password"] is False
    for path in paths:
        assert client.get(path).status_code == 200
    with client.websocket_connect("/ws/v1/intraday-flash") as ws:
        assert ws.receive_json()["viewer_id"] == user.user_id


@pytest.fixture()
def signed_in_stream(workspace):
    client, db = workspace
    password = token_urlsafe()
    user = create_user_account(db, "stream_member", password)
    _login(client, user.username, password)
    return client, db, user, get_redis_runtime()


@pytest.mark.parametrize("path,channel", FEEDS.items())
def test_missed_logout_blocks_personal_frames(signed_in_stream, monkeypatch, path, channel):
    client, db, user, rt = signed_in_stream
    missed = Mock(return_value=0)
    monkeypatch.setattr(rt, "publish_force_logout", missed)
    if channel == BARRAGE_EVENTS_CHANNEL:
        item = client.post("/api/v1/barrage/messages", json={"content": "盘中观察"}).json()
        assert item["is_self"]
        event = {"type": "barrage_new", "channel": item["channel"], "item": item, "_sender_uid": user.user_id}
    else:
        event = {"type": "rule_triggered", "target_user_id": user.user_id, "symbol": "TEST"}

    with client.websocket_connect(path) as ws:
        assert ws.receive_json()["type"] in {"barrage_ready", "session_status"}
        assert rt.publish_event(event, channel=channel) == 1
        assert ws.receive_json()["type"] == event["type"]
        reset_user_password(
            db, actor=AuthUser(user_id="admin", username="admin", display_name="管理员", role="admin"),
            user_id=user.user_id, rt=rt,
        )
        missed.assert_called_once()
        assert db.fetchone_dict("SELECT token_version, must_change_password FROM users WHERE user_id=?", [user.user_id]) == {
            "token_version": 2, "must_change_password": True,
        }
        assert rt.publish_event(event, channel=channel) == 1
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 1008
    assert not rt._local_multi_subs[channel]


@pytest.mark.parametrize("path", FEEDS)
def test_session_rechecked_after_subscribe_before_greeting(signed_in_stream, monkeypatch, path):
    client, db, user, rt = signed_in_stream
    subscribe = market_connection.channel_messages

    @asynccontextmanager
    async def subscribe_during_password_change(runtime, channels):
        async with subscribe(runtime, channels) as messages:
            assert CONTROL_EVENTS_CHANNEL in channels
            db.execute("UPDATE users SET must_change_password=TRUE WHERE user_id=?", [user.user_id])
            rt.invalidate_auth_cache(user.user_id)
            yield messages

    monkeypatch.setattr(market_connection, "channel_messages", subscribe_during_password_change)
    with client.websocket_connect(path) as ws, pytest.raises(WebSocketDisconnect) as closed:
        ws.receive_json()
    assert closed.value.code == 1008
    assert not rt._local_multi_subs[CONTROL_EVENTS_CHANNEL]


async def test_idle_stream_rechecks_token_version_without_control_message(signed_in_stream, monkeypatch):
    client, db, user, rt = signed_in_stream
    now = 100.0
    monkeypatch.setattr(market_connection, "monotonic", lambda: now)
    socket = AsyncMock()
    socket.receive_text = asyncio.Event().wait
    async with market_connection.market_connection(
        socket, rt, [CONTROL_EVENTS_CHANNEL], user.user_id, "", {}, lambda *_: asyncio.Event().wait(),
        db=db, settings=get_settings(), token=client.cookies[ACCESS_COOKIE_NAME],
    ) as stream:
        db.execute("UPDATE users SET token_version=token_version+1 WHERE user_id=?", [user.user_id])
        rt.invalidate_auth_cache(user.user_id)
        assert await stream.read(0) is None
        now += 15
        with pytest.raises(WebSocketDisconnect) as closed:
            await stream.read(0)
        assert closed.value.code == 1008 and stream.closed.is_set()
        socket.close.assert_awaited_once_with(code=1008)


@pytest.mark.parametrize(
    "trusted,peer,real,forwarded,expected",
    [
        (False, "127.0.0.1", "1.1.1.1", "9.9.9.9", "127.0.0.1"),
        (True, "8.8.8.8", "1.1.1.1", "9.9.9.9", "8.8.8.8"),
        (True, "untrusted", "1.1.1.1", "9.9.9.9", "untrusted"),
        (True, "10.0.0.1", " 2001:db8::0001 ", "9.9.9.9, 8.8.8.8", "2001:db8::1"),
        (True, "::1", "invalid", "1.1.1.1, 8.8.8.8, unknown", "8.8.8.8"),
        (True, "169.254.1.2", "bad", "1.2.3.999, garbage", "169.254.1.2"),
        (True, "testclient", "", "1.1.1.1, 9.9.9.9", "9.9.9.9"),
        (True, "localhost", "1.1.1.1", "bad", "1.1.1.1"),
    ],
)
def test_proxy_context(trusted, peer, real, forwarded, expected):
    request = Request({
        "type": "http", "client": (peer, 80),
        "headers": [(b"x-real-ip", real.encode()), (b"x-forwarded-for", forwarded.encode())],
    })
    ctx = extract_client_context(request, settings=Settings(TRUST_PROXY_HEADERS=trusted))
    assert ctx["ip_address"] == expected


def test_login_limits_and_audit_use_same_observed_ip(public_workspace, workspace):
    client, db = workspace
    cfg = Settings(TRUST_PROXY_HEADERS=True, LOGIN_RATE_LIMIT_ATTEMPTS=1)
    client.app.dependency_overrides[get_settings] = lambda: cfg
    for i, status in enumerate([401, 429]):
        response = client.post(
            "/api/v1/auth/login",
            headers=[("X-Forwarded-For", f"1.1.1.{i}"), ("X-Forwarded-For", "8.8.8.8")],
            json={"username": "missing_member", "password": token_urlsafe()},
        )
        assert response.status_code == status
    for table in ("login_events", "audit_logs"):
        assert db.fetch_scalar(f"SELECT count(*) FROM {table} WHERE ip_address='8.8.8.8'") == 2
    rt = get_redis_runtime()
    for _ in range(30):
        rt.consume_sliding_window("pgc:auth:username:8.8.8.8", limit=30, window_seconds=60)
    assert client.get(
        "/api/v1/auth/check-username?username=available", headers={"X-Real-IP": "8.8.8.8"}
    ).status_code == 429


def _health(client):
    response = client.get(HEALTH)
    assert response.status_code == 200
    return response.json()["intraday_freshness"]


def test_health_read_only_boundaries_and_clock(monkeypatch, workspace):
    client, db = workspace
    rt = get_redis_runtime()
    now = datetime(2026, 12, 17, 10, tzinfo=sessions.CN)
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: True)

    def forbidden(*args, **kwargs):
        pytest.fail("Health must not write or call an upstream service")

    monkeypatch.setattr(MeoZAdapter, "query", forbidden)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", forbidden)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", forbidden)
    monkeypatch.setattr(db, "execute", forbidden)
    write = rt.set_json
    monkeypatch.setattr(rt, "set_json", forbidden)
    for age in (0, 180, 181):
        stamp = now.astimezone(UTC) - timedelta(seconds=age)
        write(SNAPSHOT, {"updated_at": stamp.isoformat(), "synced": True, "trade_date": "2026-12-17"})
        assert _health(client) == {
            "status": "live" if age <= 180 else "stale",
            "is_trading_session": True,
            "last_snapshot_at": stamp.isoformat(),
            "stale_seconds": max(0, age),
            "source": "redis:market_snapshot",
        }
    future = (now + timedelta(seconds=1)).isoformat()
    write(SNAPSHOT, {"updated_at": future, "synced": True, "trade_date": "2026-12-17"})
    assert _health(client) == {
        "status": "stale", "is_trading_session": True, "last_snapshot_at": None,
        "stale_seconds": None, "source": "redis:market_snapshot",
    }
    stamp = (now - timedelta(hours=1)).astimezone(UTC)
    write(SNAPSHOT, {"updated_at": stamp.isoformat(), "synced": True, "trade_date": "2026-12-17"})
    for day, hour, minute in ((17, 9, 19), (17, 11, 36), (17, 12, 54), (17, 15, 6), (19, 10, 0)):
        now = now.replace(day=day, hour=hour, minute=minute)
        result = _health(client)
        assert result["status"] == "closed" and not result["is_trading_session"]
        assert result["stale_seconds"] is None and result["last_snapshot_at"] == stamp.isoformat()
    now = datetime(2026, 10, 1, 10, tzinfo=sessions.CN)
    assert _health(client)["status"] == "closed"


def test_health_grace_newest_observation_and_redis_failure(monkeypatch, workspace):
    client, db = workspace
    rt = get_redis_runtime()
    now = datetime(2026, 12, 17, 9, 20, tzinfo=sessions.CN)
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    old = (now - timedelta(days=1)).timestamp()
    os.utime(db.db_path, (old, old))
    rt.set_json(SNAPSHOT, {"updated_at": (now - timedelta(days=1)).isoformat()})
    for minute in (20, 26, 27):
        now = now.replace(minute=minute)
        result = _health(client)
        assert result["is_trading_session"] and result["stale_seconds"] is None
        assert result["status"] == ("live" if minute <= 26 else "stale")
    for hour, minute in ((11, 35), (12, 55), (15, 5)):
        now = now.replace(hour=hour, minute=minute)
        assert _health(client)["status"] == "stale"
    rt.set_json(SNAPSHOT, {"updated_at": now.isoformat(), "synced": False})
    rt.set_json("pgc:screener:last_sync:2026-12-17", {"ts": now.timestamp() - 150})
    assert _health(client)["stale_seconds"] == 150
    rt.set_json("pgc:strategy:live_limit_pool:v2:2026-12-17", {"fetched_at": "15:04:59"})
    assert _health(client)["stale_seconds"] == 150
    rt.set_json(SNAPSHOT, {"updated_at": "malformed"})
    assert _health(client)["source"] == "redis:screener"
    rt.delete_key("pgc:screener:last_sync:2026-12-17")
    assert _health(client)["source"] == "redis:live_limit_pool"

    def unavailable(*args, **kwargs):
        raise ConnectionError

    monkeypatch.setattr(freshness.Redis, "from_url", unavailable)
    monkeypatch.setattr(get_settings(), "redis_url", "redis://localhost")
    assert _health(client)["status"] == "stale"
    recent = now.timestamp() - 30
    os.utime(db.db_path, (recent, recent))
    result = _health(client)
    assert result["source"] == "duckdb_mtime" and result["stale_seconds"] == 30
    assert result["status"] == "live"


def test_slow_snapshot_publish_does_not_renew_quote_time(monkeypatch, workspace):
    client, db = workspace
    now = datetime(2026, 12, 17, 10, 40, tzinfo=sessions.CN)
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    observed = (now - timedelta(seconds=600)).astimezone(UTC).isoformat()
    get_redis_runtime().set_json(SNAPSHOT, {
        "synced": True, "daily_days_fetched": 1, "trade_date": "2026-12-17",
        "quotes_observed_at": observed, "updated_at": now.isoformat(),
    })
    status = freshness.intraday_freshness(db, get_settings())
    assert status.status == "stale" and status.stale_seconds == 600
    assert status.last_snapshot_at == observed
    assert _health(client)["stale_seconds"] == 600


@pytest.mark.parametrize("age,expected", [(3600, "stale"), (30, "live")])
def test_primary_quote_time_takes_priority_over_live_limit_pool(monkeypatch, workspace, age, expected):
    client, _ = workspace
    now = datetime(2026, 12, 17, 10, 40, tzinfo=sessions.CN)
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    rt = get_redis_runtime()
    rt.set_json(SNAPSHOT, {"updated_at": (now - timedelta(seconds=age)).isoformat(), "synced": True})
    rt.set_json("pgc:strategy:live_limit_pool:v2:2026-12-17", {"fetched_at": "10:39:55"})
    result = _health(client)
    assert result["status"] == expected and result["stale_seconds"] == age
    assert result["source"] == "redis:market_snapshot"


@pytest.mark.parametrize("failure", [
    {"synced": False}, {"synced": True, "daily_days_fetched": 0}, {"synced": False, "trade_date": "2026-12-16"},
])
def test_failed_primary_sync_blocks_fresh_mtime_and_grace(monkeypatch, workspace, failure):
    client, db = workspace
    rt = get_redis_runtime()
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    for hour, minute in ((10, 40), (9, 25)):
        now = datetime(2026, 12, 17, hour, minute, tzinfo=sessions.CN)
        recent = now.timestamp() - 5
        os.utime(db.db_path, (recent, recent))
        rt.set_json(SNAPSHOT, {"updated_at": now.isoformat(), **failure})
        result = _health(client)
        assert result["status"] == "stale" and result["last_snapshot_at"] is None
        assert result["source"] == "redis:market_snapshot"
    rt.set_json(SNAPSHOT, {"updated_at": (now - timedelta(days=1)).isoformat(), "synced": False})
    assert _health(client)["source"] == "duckdb_mtime"


def test_health_reads_one_redis_batch_when_market_store_unavailable(monkeypatch, workspace):
    client, db = workspace
    now = datetime(2026, 12, 17, 13, 30, tzinfo=sessions.CN)
    monkeypatch.setattr(sessions, "now_cn", lambda: now)
    monkeypatch.setattr(get_settings(), "redis_url", "redis://localhost")
    reads = []

    class Cache:
        def mget(self, keys):
            reads.append(keys)
            data = {
                SNAPSHOT: json.dumps({"updated_at": now.isoformat(), "synced": True}).encode(),
                "pgc:screener:last_sync:2026-12-17": b"bad json",
            }
            return [data.get(key) for key in keys]

    def unavailable(*args, **kwargs):
        raise OSError

    monkeypatch.setattr(freshness.Redis, "from_url", lambda *args, **kwargs: nullcontext(Cache()))
    monkeypatch.setattr(db, "fetch_scalar", unavailable)
    response = client.get(HEALTH)
    assert response.status_code == 200
    assert response.json()["data_source"] == "unavailable"
    assert response.json()["intraday_freshness"]["status"] == "live"
    assert len(reads) == 1
