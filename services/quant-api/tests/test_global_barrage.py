"""Global barrage HTTP, WebSocket, Redis and dual-store regression coverage."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb
import fakeredis
import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.auth.security import ACCESS_COOKIE_NAME, AuthUser, create_access_token
from app.config import DEFAULT_SCHEMA_PATH, get_settings
from app.domains.admin.settings_store import KEY_ALLOW_GUEST_WORKSPACE, set_setting
from app.domains.barrage import moderation, presence, service
from app.domains.barrage.schemas import BarragePostRequest
from app.infra.oltp_store import (
    _OLTP_CONFLICT_KEYS,
    OLTP_TABLES,
    PUBLIC_CACHE_OLTP_TABLES,
    DualLayerStorageClient,
)
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.infra.redis_keys import (
    BARRAGE_EVENTS_CHANNEL,
    BARRAGE_ONLINE_KEY,
    CONTROL_EVENTS_CHANNEL,
    barrage_cooldown_key,
    barrage_dup_key,
    barrage_minute_rate_key,
    us_quote_key,
)
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton

API = "/api/v1/barrage"
POST = API + "/messages"
FEED = API + "/recent"
MUTES = API + "/mutes"
SETTINGS = API + "/settings"
WS = "/ws/v1/barrage"
SYMBOLS = ["603370.SH", "002432.SZ", "300750.SZ", "688981.SH", "920001.BJ", "000001.SZ"]
A = AuthUser(user_id="uid-private", username="secret_login", display_name="不公开昵称")
B = AuthUser(user_id="uid-b", username="second_login", display_name="second_login")
ADMIN = AuthUser(user_id="uid-mod", username="mod_login", display_name="版主", role="admin")


def cookie(user):
    token = create_access_token(user, session_id="session-" + user.user_id)
    return {"cookie": f"{ACCESS_COOKIE_NAME}={token}"}


@pytest.fixture
def lobby(tmp_path, monkeypatch):
    db = DuckDBClient(tmp_path / "barrage.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    clock = [1000.0]
    monkeypatch.setattr(moderation, "time", lambda: clock[0])
    try:
        with TestClient(create_app()) as client:
            for user in [
                A,
                B,
                ADMIN,
                ADMIN.model_copy(update={"user_id": "another", "username": "other_admin"}),
            ]:
                db.execute(
                    "INSERT INTO users (user_id, username, display_name, role, password_hash) VALUES (?,?,?,?,?)",
                    [user.user_id, user.username, user.display_name, user.role, "test-only"],
                )
            for key in SYMBOLS:
                db.execute(
                    "INSERT OR REPLACE INTO stock_directory(symbol,code,name) VALUES (?,?,?)",
                    [key, key[:6], "名称" + key],
                )
            for key in ["NVDA", "SPY", "OFF"]:
                db.execute(
                    "INSERT OR REPLACE INTO us_universe_symbols(symbol,name_cn,enabled) VALUES (?,?,?)",
                    [key, "名称" + key, key != "OFF"],
                )
            yield client, db, clock
    finally:
        reset_db_singleton(None)


def post(client, content, user=A, **fields):
    response = client.post(POST, headers=cookie(user), json={"content": content, **fields})
    assert response.status_code == 200, response.text
    return response.json()


def feed(client, user=B, **params):
    response = client.get(FEED, headers=cookie(user), params=params)
    assert response.status_code == 200
    return response.json()


def assert_private(value):
    raw = json.dumps(value, ensure_ascii=False)
    fields = ("user_id", "username", "display_name", "_sender_uid", "viewer_id")
    for private in (*fields, A.user_id, A.username, A.display_name):
        assert private not in raw


def test_mentions_channels_filters_anonymity_and_order(lobby):
    c, db, clock = lobby
    invalid = c.post(POST, headers=cookie(A), json={"content": "讨论", "symbol": "603370.SZ"})
    assert invalid.status_code == 422
    item = post(c, " \x00看  603370 $NVDA 300750 $SPY\x7f ", symbol="000001.SZ", is_anonymous=True)
    assert item["content"] == "看 603370 $NVDA 300750 $SPY"
    assert item["is_self"] and item["is_anonymous"] and item["symbol"] == "000001.SZ"
    assert re.fullmatch("匿名交易员#[1-9][0-9]", item["author_label"])
    assert [m["symbol"] for m in item["mentions"]] == ["000001.SZ", "603370.SH", "NVDA"]
    assert item["mentions"][2]["market"] == "US"
    assert_private(item)
    db.execute("UPDATE barrage_messages SET author_name = ?", [A.username])
    assert feed(c, A)["items"] == [item]
    other = feed(c)
    assert_private(other)
    assert other["items"] == [{**item, "is_self": False}]
    assert feed(c, symbol="$nvda")["items"] == other["items"]
    assert feed(c, symbol="603370")["items"] == other["items"]
    assert feed(c, symbol="NVD")["items"] == []
    us = post(c, "$nvda 920001 920001 $SPY", B, symbol="$SPY", channel="US")
    assert [m["symbol"] for m in us["mentions"]] == ["SPY", "NVDA", "920001.BJ"]
    assert us["author_label"] == B.username == feed(c, channel="US")["items"][0]["author_label"]
    assert service._display_label(A.model_copy(update={"display_name": ""})) == A.username
    assert service._display_label(A.model_copy(update={"display_name": "昵称" + A.user_id})) == "交易员"
    long_name = A.model_copy(update={"display_name": " 股" + "民" * 40})
    assert service._display_label(long_name) == "股" + "民" * 31
    clock[0] += 3
    all_item = post(c, "999999 16033700 $FAKEX $OFF", channel="ALL", is_anonymous=True)
    assert all_item["mentions"] == [] and all_item["author_label"] == item["author_label"]
    for channel, expected in (
        ("ALL", [all_item, us, item]),
        ("US", [all_item, us]),
        ("CN_A", [all_item, item]),
    ):
        actual = feed(c, channel=channel)["items"]
        assert [i["message_id"] for i in actual] == [i["message_id"] for i in expected]
    assert len(feed(c, limit=1)["items"]) == 1
    for limit in (0, 101):
        assert c.get(FEED, headers=cookie(A), params={"limit": limit}).status_code == 422


def test_changes_in_post_broadcast_feed_and_hot_symbols(lobby):
    c, db, _ = lobby
    db.executemany(
        """INSERT INTO daily_quotes (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,
           turnover_yi,vol_mult_5d,ma5,ma10,ma20,boll_up,boll_low)
           VALUES (?,?,'样本',10,11,9,10,10,?,1,1,1,1,1,1,1)""",
        [("2026-06-01", SYMBOLS[1], 3.5), ("2026-06-02", SYMBOLS[0], 2.345)],
    )
    rt = get_redis_runtime()
    rt.set_json(us_quote_key("NVDA"), {"change_pct": -1.236})
    with c.websocket_connect(WS, headers=cookie(B)) as ws:
        assert ws.receive_json()["type"] == "barrage_ready"
        item = post(c, "603370 002432 $NVDA")
        assert item["author_label"] == A.display_name
        assert [m["pct_chg"] for m in item["mentions"]] == [2.35, None, -1.24]
        assert ws.receive_json()["item"]["mentions"] == item["mentions"]
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    bars = {SYMBOLS[0]: {"pct_chg": 0}, SYMBOLS[1]: {"pct_chg": "NaN"}}
    rt.set_json(f"pgc:strategy:live_daily:v2:{today}", {"bars": bars})
    rt.set_json(us_quote_key("NVDA"), {"pct_chg": "Infinity"})
    data = feed(c)
    for group in (data["hot_symbols"], data["items"][0]["mentions"]):
        assert {m["symbol"]: m["pct_chg"] for m in group} == {SYMBOLS[0]: 0, SYMBOLS[1]: None, "NVDA": None}


def test_text_moderation_cooldown_dedup_and_rolling_minute(lobby):
    c, db, clock = lobby
    assert moderation.moderate_content("002432\n300750\t$VXX $QQQ") == "002432 300750 $VXX $QQQ"

    def reject(content, code):
        result = c.post(POST, headers=cookie(A), json={"content": content})
        assert result.status_code == code, content
        return result.json()["detail"]

    for text in (
        " ",
        "\x01",
        "字" * 61,
        "HTTPS://x",
        "http://x",
        "www.点",
        "看abc.com",
        "test.cn",
        "13812345678",
        "加微信",
        "加 V",
        "VX：123",
        "企微",
        "加群",
        "带单",
        "领牛股",
        "QQ:1234",
    ):
        assert reject(text, 422)
    assert post(c, "300750")["symbol"] == "300750.SZ"
    assert reject("新消息", 429) == "发言太快，请 3 秒后再试"
    clock[0] += 3
    assert post(c, "股" * 60)
    clock[0] += 3
    assert reject(" 300750 ", 429) == "请勿短时间重复刷屏"
    for n in range(10):
        post(c, f"讨论{n}")
        clock[0] += 3
    assert reject("超出", 429) == "本分钟发言已达上限，请稍后再试"
    clock[0] = 1060.0
    assert post(c, "300750")
    assert post(c, "300750", B)


def test_redis_atomic_admission_and_online_leases(monkeypatch):
    rt = RedisRuntime()
    redis = rt._sync_client = fakeredis.FakeRedis(decode_responses=True)

    def admit(_):
        try:
            moderation.enforce_rate_limit(rt, A.user_id, "同一条")
            return True
        except HTTPException as exc:
            assert exc.status_code == 429
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(admit, range(16))) == 1
    assert redis.ttl(barrage_cooldown_key(A.user_id)) in (2, 3)
    assert redis.zcard(barrage_minute_rate_key(A.user_id)) == redis.zcard(barrage_dup_key(A.user_id)) == 1
    redis.delete(barrage_cooldown_key(A.user_id))
    with pytest.raises(HTTPException, match="重复"):
        moderation.enforce_rate_limit(rt, A.user_id, "同一条")
    now = int(datetime.now(UTC).timestamp() * 1000)
    redis.zadd(barrage_minute_rate_key(A.user_id), {str(i): now - i * 3000 for i in range(1, 12)})
    with pytest.raises(HTTPException, match="上限"):
        moderation.enforce_rate_limit(rt, A.user_id, "另一条")
    monkeypatch.setattr(presence, "time", lambda: 100)
    assert presence.online_count(rt, "one") == 1
    assert presence.online_count(rt, "two") == 2
    monkeypatch.setattr(presence, "time", lambda: 159)
    assert presence.online_count(rt, "two") == 2
    monkeypatch.setattr(presence, "time", lambda: 160)
    assert presence.online_count(rt) == 1
    assert presence.online_count(rt, "two", remove=True) == redis.zcard(BARRAGE_ONLINE_KEY) == 0


def test_hot_top_five_counts_recency_retraction_and_retention(lobby):
    c, db, clock = lobby
    first = post(c, "603370 603370 002432", stance="BULL", symbol="603370")
    clock[0] += 3
    post(c, "603370 300750 688981", stance="RELAY")
    clock[0] += 3
    post(c, "603370 920001 $NVDA", stance="BEAR")
    clock[0] += 3
    post(c, "$SPY")
    hot = feed(c, limit=1)["hot_symbols"]
    assert len(hot) == 5 and hot[1]["symbol"] == "SPY"
    assert hot[0] == {
        **first["mentions"][0],
        "mention_count": 3,
        "bull_count": 1,
        "relay_count": 1,
        "bear_count": 1,
    }
    assert c.delete(POST + "/" + first["message_id"], headers=cookie(ADMIN)).status_code == 200
    hot = feed(c)["hot_symbols"]
    assert hot[0]["mention_count"] == 2 and hot[0]["bull_count"] == 0
    db.execute("UPDATE barrage_messages SET created_at = ?", [service.utc_now() - timedelta(minutes=31)])
    assert not feed(c)["hot_symbols"] and len(feed(c)["items"]) == 3
    db.execute(
        "INSERT INTO barrage_reactions VALUES (?, ?, CURRENT_TIMESTAMP)", [first["message_id"], A.user_id]
    )
    db.execute("UPDATE barrage_messages SET created_at = ?", [service.utc_now() - timedelta(days=15)])
    service._prune(db, RedisRuntime(), service.utc_now())
    assert db.fetch_scalar("SELECT COUNT(*) FROM barrage_messages") == 0
    assert db.fetch_scalar("SELECT COUNT(*) FROM barrage_reactions") == 0


def test_reaction_and_admin_loop(lobby):
    c, db, clock = lobby
    mid = post(c, "讨论", is_anonymous=True)["message_id"]
    path = POST + "/" + mid
    react = path + "/react"
    admin = cookie(ADMIN)
    mute = {"message_id": mid, "reason": "刷屏", "duration": "10m"}
    for method, url, body in [
        ("DELETE", path, None),
        ("POST", MUTES, mute),
        ("GET", MUTES, None),
        ("DELETE", MUTES + "/" + A.user_id, None),
        ("GET", SETTINGS, None),
        ("PUT", SETTINGS, {"enabled": False}),
    ]:
        assert c.request(method, url, json=body, headers=cookie(B)).status_code == 403
    assert c.get(SETTINGS, headers=admin).json() == {"enabled": True, "strategy_signals_enabled": True}
    for user, count, liked in [(A, 1, True), (B, 2, True), (A, 1, False), (B, 0, False)]:
        assert c.post(react, headers=cookie(user)).json() == {
            "message_id": mid,
            "like_count": count,
            "liked_by_me": liked,
        }
        assert feed(c, user)["items"][0]["liked_by_me"] is liked
        assert db.fetch_scalar("SELECT COUNT(*) FROM barrage_reactions") == count
    for target in (ADMIN.user_id, "another"):
        assert c.post(MUTES, json={"user_id": target}, headers=admin).status_code == 403
    record = c.post(MUTES, json=mute, headers=admin).json()
    assert record["username"] == A.username and record["user_id"] == A.user_id and record["muted_until"]
    assert c.get(MUTES, headers=admin).json() == [record]
    assert feed(c, A)["mute_reason"] == "刷屏"
    clock[0] += 3
    denied = c.post(POST, headers=cookie(A), json={"content": "再次讨论"})
    assert denied.status_code == 403 and "刷屏" in denied.text and record["muted_until"] in denied.text
    assert c.delete(MUTES + "/" + A.user_id, headers=admin).json() == {"ok": True}
    assert post(c, "再次讨论")
    paused = {"enabled": False, "strategy_signals_enabled": True}
    assert c.put(SETTINGS, headers=admin, json={"enabled": False}).json() == paused
    assert not feed(c)["enabled"] and c.post(react, headers=cookie(A)).status_code == 403
    assert c.post(POST, headers=cookie(B), json={"content": "暂停"}).status_code == 403
    assert c.put(SETTINGS, headers=admin, json={"enabled": True}).json()["enabled"]
    assert post(c, "恢复", B)
    assert c.delete(path, headers=admin).json() == {"ok": True}
    assert c.post(react, headers=cookie(A)).status_code == 404
    assert mid not in [m["message_id"] for m in feed(c)["items"]]
    deleted_by = db.fetch_scalar("SELECT deleted_by FROM barrage_messages WHERE message_id=?", [mid])
    assert deleted_by == ADMIN.user_id
    assert db.fetchall_tuples(
        "SELECT action FROM audit_logs WHERE resource_type='barrage' AND actor_user_id=? ORDER BY created_at",
        [ADMIN.user_id],
    ) == [(f"barrage_{action}",) for action in ["mute", "unmute", "config", "config", "delete"]]


def test_permanent_and_expired_mute(lobby):
    c, db, clock = lobby
    for duration in ("24h", "permanent"):
        resp = c.post(MUTES, json={"user_id": A.user_id, "duration": duration}, headers=cookie(ADMIN))
        assert resp.status_code == 200 and (resp.json()["muted_until"] is None) == (duration == "permanent")
    assert feed(c, A)["mute_reason"] == "永久禁言"
    assert c.post(POST, headers=cookie(A), json={"content": "禁言"}).status_code == 403
    db.execute("UPDATE barrage_mutes SET muted_until = ?", [service.utc_now() - timedelta(seconds=1)])
    assert c.get(MUTES, headers=cookie(ADMIN)).json() == []
    assert post(c, "恢复")


def test_ws_origin_cookie_and_guest_read_only(lobby):
    c, db, _ = lobby
    with (
        pytest.raises(WebSocketDisconnect) as denied,
        c.websocket_connect(WS, headers={**cookie(A), "origin": "https://forbidden.example"}),
    ):
        pytest.fail("untrusted origin")
    assert denied.value.code == 1008
    assert c.get(FEED).status_code == 401
    for path, headers in ((WS, {}), (WS + "?token=disabled", cookie(A))):
        with pytest.raises(WebSocketDisconnect) as closed, c.websocket_connect(path, headers=headers) as ws:
            ws.receive_json()
        assert closed.value.code == 4001
    set_setting(db, KEY_ALLOW_GUEST_WORKSPACE, True)
    with c.websocket_connect(WS, headers={"cookie": f"{ACCESS_COOKIE_NAME}=expired"}) as ws:
        assert_logout(ws)
    with c.websocket_connect(WS) as ws:
        assert ws.receive_json()["type"] == "barrage_ready"
        assert c.get(FEED).status_code == 200
        assert c.post(POST, json={"content": "冒名"}).status_code == 401
        mid = post(c, "测试", is_anonymous=True)["message_id"]
        assert c.post(POST + "/" + mid + "/react").status_code == 401
        guest = ws.receive_json()
        assert not guest["item"]["is_self"]
        assert_private(guest)
        set_setting(db, KEY_ALLOW_GUEST_WORKSPACE, False)
        ws.send_json({"type": "ping"})
        assert_logout(ws)


def assert_logout(ws):
    assert ws.receive_json()["type"] == "force_logout"
    with pytest.raises(WebSocketDisconnect) as closed:
        ws.receive_json()
    assert closed.value.code == 4001


def test_ws_fanout_privacy_subscriptions_and_cleanup(lobby):
    c, db, clock = lobby
    headers = {**cookie(A), "origin": get_settings().cors_origin_list()[0]}
    with c.websocket_connect(WS, headers=headers) as a:
        ready = {"type": "barrage_ready", "enabled": True, "strategy_signals_enabled": True}
        assert a.receive_json() == {**ready, "online_count": 1}
        with c.websocket_connect(WS, headers=cookie(B)) as b:
            assert b.receive_json() == {**ready, "online_count": 2}
            b.send_json({"type": "channel", "channel": "US"})
            b.send_json({"type": "ping"})
            assert b.receive_json() == {"type": "pong", "online_count": 2}
            assert feed(c)["online_count"] == 2
            cn = post(c, "只发沪深", is_anonymous=True)
            assert a.receive_json()["item"] == cn
            clock[0] += 3
            item = post(c, "全站 $NVDA", channel="ALL", is_anonymous=True)
            for ws, me in ((a, True), (b, False)):
                frame = ws.receive_json()
                assert_private(frame)
                assert frame == {"type": "barrage_new", "channel": "ALL", "item": {**item, "is_self": me}}
            path = POST + "/" + item["message_id"]
            assert c.post(path + "/react", headers=cookie(B)).status_code == 200
            assert c.delete(path, headers=cookie(ADMIN)).status_code == 200
            assert c.put(SETTINGS, headers=cookie(ADMIN), json={"enabled": False}).status_code == 200
            for ws in (a, b):
                expected = {"message_id": item["message_id"], "channel": "ALL"}
                assert ws.receive_json() == {"type": "barrage_react", **expected, "like_count": 1}
                assert ws.receive_json() == {"type": "barrage_delete", **expected}
                assert ws.receive_json() == {**ready, "type": "barrage_config", "enabled": False}
        assert feed(c)["online_count"] == 1
    assert feed(c)["online_count"] == 0
    assert not get_redis_runtime()._local_multi_subs[BARRAGE_EVENTS_CHANNEL]


@pytest.mark.parametrize("kind", ["force_logout", "session_revoked", "user_revoked", "blacklist"])
def test_ws_revoke_only_the_matching_connection(lobby, kind):
    c, _, _ = lobby
    rt = get_redis_runtime()
    sid = "session-" + A.user_id
    with c.websocket_connect(WS, headers=cookie(A)) as ws:
        assert ws.receive_json()["type"] == "barrage_ready"
        rt.publish_force_logout(A.user_id, session_id="another")
        rt.publish_event({"type": "user_revoked", "user_id": B.user_id}, channel=CONTROL_EVENTS_CHANNEL)
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"
        if kind == "blacklist":
            rt.revoke_session_id(sid)
            ws.send_json({"type": "ping"})
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 1008
        else:
            rt.publish_event(
                {"type": kind, "user_id": A.user_id, "session_id": sid}, channel=CONTROL_EVENTS_CHANNEL
            )
            assert_logout(ws)


def test_separate_stores_no_market_cache_eviction(tmp_path):
    oltp = DuckDBClient(tmp_path / "writes.duckdb", DEFAULT_SCHEMA_PATH)
    olap = DuckDBClient(tmp_path / "market.duckdb", DEFAULT_SCHEMA_PATH)
    db = DualLayerStorageClient(olap, oltp)
    rt = RedisRuntime()
    try:
        db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES ('000001.SZ','000001','目录')")
        db.execute("INSERT INTO us_universe_symbols(symbol,name_cn) VALUES ('NVDA','核心池')")
        version = db.snapshot_version
        rt.acquire_throttle_slot("pgc:barrage:prune", ttl_seconds=300)
        body = BarragePostRequest(content="000001 $NVDA")
        item = service.post_barrage_message(db, rt, body, A)
        assert [m.name for m in item.mentions] == ["目录", "核心池"]
        assert db.snapshot_version == version
        assert oltp.fetch_scalar("SELECT COUNT(*) FROM barrage_messages") == 1
        assert olap.fetch_scalar("SELECT COUNT(*) FROM barrage_messages") == 0
    finally:
        db.close()


def test_alembic_0037_matches_fresh_schema_and_rolls_back():
    keys = {
        "barrage_messages": ("message_id",),
        "barrage_reactions": ("message_id", "user_id"),
        "barrage_mutes": ("user_id",),
    }
    assert keys.keys() <= OLTP_TABLES and keys.keys().isdisjoint(PUBLIC_CACHE_OLTP_TABLES)
    assert keys.items() <= _OLTP_CONFLICT_KEYS.items()
    base, head = "0036_simulation_receipts", "0037_global_barrage"
    out = StringIO()
    cfg = Config(output_buffer=out)
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    cfg.set_main_option("sqlalchemy.url", "postgresql://localhost/offline_only")
    command.upgrade(cfg, f"{base}:{head}", sql=True)
    forward = out.getvalue()
    fresh = DEFAULT_SCHEMA_PATH.read_text().split("-- 0037 · Global barrage (OLTP)")[1]
    normalized = " ".join(forward.split())
    for statement in fresh.strip().split(";")[:5]:
        assert " ".join(statement.split()) + ";" in normalized
    cfg.output_buffer = StringIO()
    command.downgrade(cfg, f"{head}:{base}", sql=True)
    with duckdb.connect(":memory:") as db:
        db.execute("CREATE TABLE alembic_version(version_num VARCHAR(32) PRIMARY KEY)")
        db.execute("INSERT INTO alembic_version VALUES (?)", [base])
        db.execute(forward)
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (head,)
        assert db.execute(
            "SELECT COUNT(*) FROM duckdb_indexes() WHERE table_name='barrage_messages'"
        ).fetchone() == (2,)
        db.execute(cfg.output_buffer.getvalue())
        assert db.execute("SHOW TABLES").fetchall() == [("alembic_version",)]
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (base,)
