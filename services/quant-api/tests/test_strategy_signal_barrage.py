"""End-to-end signal selection, transaction, public feed and administrator contracts."""

import json
import re
from hashlib import sha256
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.auth.security import ACCESS_COOKIE_NAME, AuthUser, create_access_token
from app.config import DEFAULT_SCHEMA_PATH
from app.domains.admin.settings_store import set_barrage_strategy_signals_enabled
from app.domains.barrage import strategy_signals as signals
from app.domains.barrage.mentions import compute_hot_symbols
from app.domains.strategy.repository import ensure_default_strategy_versions
from app.infra import oltp_store
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.infra.redis_keys import BARRAGE_EVENTS_CHANNEL
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.ws.barrage_ws import Subscription

TD = "2026-12-08"
X, Y, Z = "600001.SH", "000002.SZ", "920001.BJ"
FIRST, TREND, DIP = "first_board", "trend_core_dip_v2", "consumer_dividend_rotation"
ADMIN = AuthUser(user_id="mod-1", username="moderator", display_name="版主", role="admin")
TRADER = AuthUser(user_id="trader-1", username="member", display_name="股民")
BASE = "/api/v1/barrage"
PREVIEW, SETTINGS, RECENT = BASE + "/admin/test-signal", BASE + "/settings", BASE + "/recent"
MESSAGES = BASE + "/messages"


def headers(actor):
    token = create_access_token(actor, session_id="session-" + actor.user_id)
    return {"cookie": f"{ACCESS_COOKIE_NAME}={token}"}


@pytest.fixture
def db():
    client = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    yield client
    client.close()


@pytest.fixture
def http(db):
    reset_db_singleton(db)
    try:
        with TestClient(create_app()) as client:
            for user in (ADMIN, TRADER):
                db.execute(
                    """INSERT INTO users (user_id, username, display_name, role, password_hash)
                       VALUES (?, ?, ?, ?, 'test-only')""",
                    [user.user_id, user.username, user.display_name, user.role],
                )
            yield client
    finally:
        reset_db_singleton(None)


def hit(sym=X, grade="A", score=85, **kwargs):
    return {"symbol": sym, "name": "样本", "grade": grade, "score": score, **kwargs}


def row(sid, sym=X, grade="A", td=TD, *, hit_count=3, status="ACTIVE"):
    return {
        "trade_date": td,
        "strategy_id": sid,
        "symbol": sym,
        "first_grade": grade,
        "hit_count": hit_count,
        "status": status,
    }


def tick(db, rt, picks, *, prev=(), rows=None, bars=None):
    if rows is None:
        rows = [row(sid, h["symbol"], h["grade"]) for sid, hits in picks.items() for h in hits]
    if bars is None:
        bars = {r["symbol"]: {"close": 10, "pct_chg": 2.345} for r in rows}
    return signals.publish_intraday_strategy_signals(
        db,
        rt,
        trade_date=TD,
        prev_rows=list(prev),
        next_rows=rows,
        picks_by_sid=picks,
        bars_map=bars,
    )


def test_first_hit_only_normalized_grade_and_real_change(db):
    rt = Mock()
    picks = {FIRST: [hit(grade="s", score=90.7, factors={"dna_tag": "股性活跃"}, signal_tag="次选标签")]}
    assert tick(db, rt, picks, rows=[row(FIRST, td="2026-12-07")])["published"] == 0
    assert tick(db, rt, {}, rows=[row(FIRST)])["published"] == 0
    assert tick(db, rt, picks, prev=[row(FIRST, grade="B")])["published"] == 0
    assert tick(db, rt, picks, prev=[row(FIRST, td="2026-12-07")])["published"] == 1
    rt.publish_event.assert_called_once()
    assert rt.publish_event.call_args.kwargs == {"channel": BARRAGE_EVENTS_CHANNEL}
    event = rt.publish_event.call_args.args[0]
    item = event["item"]
    assert event == {
        "type": "barrage_new",
        "channel": "CN_A",
        "_sender_uid": "__system_strategy__",
        "item": item,
    }
    assert "is_self" not in item and item["stance"] == "SIGNAL" and not item["is_resonance"]
    assert item["author_label"] == "首板精选" and item["content"] == "S级 91分 · 股性活跃"
    assert item["mentions"] == [{"market": "CN_A", "name": "样本", "symbol": X, "pct_chg": 2.35}]
    assert item["message_id"] == "sig_s_" + sha256(f"{TD}|{X}|S".encode()).hexdigest()[:24]
    assert "pct_chg" not in db.fetch_scalar("SELECT mentions_json FROM barrage_messages")
    assert tick(db, rt, picks, prev=[row(FIRST)])["published"] == 0
    rt.publish_event.assert_called_once()


def test_exclusions_auction_open_and_label_safety(db):
    rt = Mock()
    excluded = {
        sid: [hit()] for sid in ("first_board_pullback", "weak_to_strong", "r09_anti_nuke", "auction_hunter", "mainline_leader_dip", "vol_breakout", "inst_vcp_breakout", "unknown")
    }
    excluded.update(
        {
            FIRST: [hit(grade="B"), hit(Y, grade="S", factors={"tail_hard_block": True}), hit("", "A")],
            TREND: [hit("TSLA"), hit(Z, grade="S+")],
        }
    )
    assert tick(db, rt, excluded)["published"] == 0
    for bar in (
        {},
        {"close": 0, "open": 10},
        {"close": float("nan")},
        {"close": 1, "trade_date": "2026-12-07"},
    ):
        assert tick(db, rt, {FIRST: [hit()]}, bars={X: bar})["published"] == 0
    rt.publish_event.assert_not_called()
    picks = {
        "r08_weak_to_strong": [
            hit(factors={"dna_tag": "DNA指标"}, signal_tag="竞价走强"),
            {
                **hit(
                    Y,
                    score=float("nan"),
                    signal_tag="scumbag DuckDB Redis API JSON MeoZ VWAP VBP SOP NaN undefined",
                ),
                "name": "undefined",
            },
        ]
    }
    bars = {X: {"open": 9.8, "pct_chg": float("inf")}, Y: {"close": 10}}
    assert tick(db, rt, picks, bars=bars)["published"] == 2
    items = [call.args[0]["item"] for call in rt.publish_event.call_args_list]
    assert items[0]["content"] == "A级 85分 · 竞价走强"
    assert items[1]["content"].endswith("盘中首次触发") and "nan" not in items[1]["content"].lower()
    assert items[1]["symbol_name"] == items[1]["mentions"][0]["name"] == Y
    assert all(item["mentions"][0]["pct_chg"] is None for item in items)


@pytest.mark.parametrize(
    "word", "DNA scumbag DuckDB Redis API JSON MeoZ VWAP VBP SOP NaN undefined Infinity".split()
)
def test_tag_rejects_embedded_technical_words(word):
    dirty = f"放量{word.swapcase()}突破"
    assert signals._tag({"factors": {"dna_tag": dirty}, "signal_tag": "早盘走强"}) == "早盘走强"
    assert signals._tag({"signal_tag": dirty, "first_signal_tag": dirty}) == "盘中首次触发"


@pytest.mark.parametrize(
    "markers",
    [
        {"first_reason": "尾段砸盘，暂不参与"},
        {"first_signal_tag": "竞价抢筹 · 尾段砸盘预警"},
    ],
)
def test_blocked_auction_does_not_create_later_resonance(db, markers):
    rt = Mock()
    auction = "r08_weak_to_strong"
    prev = [{**row(auction, grade="S"), "first_seen_at": "09:25", **markers}]
    assert tick(db, rt, {auction: [hit()]}, prev=prev)["published"] == 0
    assert tick(db, rt, {FIRST: [hit()]}, prev=prev)["published"] == 1
    single = rt.publish_event.call_args.args[0]["item"]
    assert not single["is_resonance"] and single["message_id"].startswith("sig_s_")
    assert single["author_label"] == "首板精选"
    assert tick(db, rt, {TREND: [hit()]}, prev=[*prev, row(FIRST)])["published"] == 1
    assert rt.publish_event.call_args.args[0]["item"]["content"].startswith("双策略共振（首板精选+趋势低吸）")


def test_same_tick_merge_later_upgrade_and_restart_dedup(tmp_path):
    path = tmp_path / "history.duckdb"
    rt = Mock()
    picks = {TREND: [hit(score=99)], FIRST: [hit(grade="S", score=80, signal_tag="低位首板")]}
    previous = [row("weak_to_strong"), row(DIP, grade="B"), row(DIP, td="2026-12-07")]
    db = DuckDBClient(path, DEFAULT_SCHEMA_PATH)
    try:
        assert tick(db, rt, picks, prev=previous)["published"] == 1
        item = rt.publish_event.call_args.args[0]["item"]
        assert item["author_label"] == "多策略共振" and item["is_resonance"]
        assert item["content"] == "双策略共振（趋势低吸+首板精选）· S级 80分 · 低位首板"
        assert item["message_id"] == "sig_r_" + sha256(f"{TD}|{X}|R".encode()).hexdigest()[:24]
        assert tick(db, rt, {FIRST: [hit(Y)]})["published"] == 1
        assert tick(db, rt, {TREND: [hit(Y)]}, prev=[row(FIRST, Y, "s")])["published"] == 1
        assert rt.publish_event.call_args.args[0]["item"]["content"].startswith(
            "双策略共振（首板精选+趋势低吸）"
        )
        assert tick(db, rt, {DIP: [hit(Y)]}, prev=[row(TREND, Y), row(FIRST, Y)])["published"] == 0
        assert rt.publish_event.call_count == 3
    finally:
        db.close()
    db = DuckDBClient(path, DEFAULT_SCHEMA_PATH)
    try:
        restarted = Mock()
        assert tick(db, restarted, picks)["published"] == 0
        assert tick(db, restarted, {DIP: [hit(Y)]})["published"] == 0
        restarted.publish_event.assert_not_called()
        assert db.fetch_scalar("SELECT COUNT(*) FROM barrage_messages") == 3
    finally:
        db.close()


def test_burst_quota_prioritizes_resonance_then_grade_score_and_symbol(db):
    rt = Mock()
    a, b, c, d, e, f = [f"60001{i}.SH" for i in range(6)]
    picks = {
        FIRST: [hit(c, "S", 99), hit(X, "S", 95), hit(Y, "A", 60)],
        TREND: [hit(d, "S", 97), hit(X, "A", 99), hit(Y, "A", 65)],
        DIP: [hit(f, "A", 97), hit(e, "A", 98), hit(Y, "A", 70, signal_tag="强" * 60)],
        "r08_weak_to_strong": [hit(b, "S", 86), hit(a, "S", 86)],
    }
    assert tick(db, rt, picks)["published"] == 5
    items = [call.args[0]["item"] for call in rt.publish_event.call_args_list]
    assert [i["symbol"] for i in items] == [X, Y, a, b, e]
    assert items[0]["content"].startswith("双策略共振（首板精选+趋势低吸）· S级 95分")
    assert items[1]["content"] == "3策略共振（首板精选+趋势低吸等3策略）· A级 70分"
    assert all(len(i["content"]) <= 60 and len(i["message_id"]) == 30 for i in items)


def test_source_symbol_hot_symbols_and_human_reactions(http, db):
    auth = headers(TRADER)
    db.execute("INSERT OR REPLACE INTO stock_directory(symbol,code,name) VALUES (?,?,'样本')", [Y, Y[:6]])
    human = http.post(MESSAGES, headers=auth, json={"content": "看好", "symbol": Y, "stance": "BULL"}).json()
    assert not human["is_resonance"]
    assert tick(db, get_redis_runtime(), {FIRST: [hit(), hit(Y)], TREND: [hit()]})["published"] == 2

    def feed(**params):
        return http.get(RECENT, headers=auth, params=params).json()

    assert len(feed()["items"]) == 3 and feed()["strategy_signals_enabled"]
    assert feed(source="TRADER")["items"] == [human]
    assert len(feed(source="SIGNAL")["items"]) == 2
    data = feed(source="SIGNAL", symbol=X[:6], limit=1)
    assert data["hot_symbols"] == feed(source="TRADER")["hot_symbols"]
    (hot,) = data["hot_symbols"]
    assert hot["symbol"] == Y and hot["mention_count"] == hot["bull_count"] == 1
    assert compute_hot_symbols([{"stance": "SIGNAL"}]) == []
    (signal,) = data["items"]
    assert signal["is_resonance"] and not signal["is_anonymous"] and not signal["is_self"]
    assert feed(channel="US", source="SIGNAL")["items"] == []
    assert http.get(RECENT, headers=auth, params={"source": "OTHER"}).status_code == 422
    path = f"{MESSAGES}/{signal['message_id']}/react"
    assert http.post(path, headers=auth).json()["like_count"] == 1
    assert feed(symbol=X)["items"][0]["liked_by_me"]
    assert not http.post(path, headers=auth).json()["liked_by_me"]


def test_spoof_mute_delete_and_settings_broadcast(http, db):
    auth, user = headers(ADMIN), headers(TRADER)
    for actor in (auth, user):
        for extra in ({"stance": "SIGNAL"}, {"is_resonance": True}, {"author_label": "多策略共振"}):
            denied = http.post(MESSAGES, headers=actor, json={"content": "看好走势", **extra})
            assert denied.status_code == 422
    assert not db.fetch_scalar("SELECT COUNT(*) FROM barrage_messages")
    rt = get_redis_runtime()
    with http.websocket_connect("/ws/v1/barrage", headers=user) as ws:
        assert ws.receive_json()["strategy_signals_enabled"] is True
        assert tick(db, rt, {FIRST: [hit()]})["published"] == 1
        event = ws.receive_json()
        assert "__system_strategy__" not in str(event) and not event["item"]["is_self"]
        mid = event["item"]["message_id"]
        for body in ({"user_id": signals.STRATEGY_SIGNAL_USER_ID}, {"message_id": mid}):
            resp = http.post(BASE + "/mutes", headers=auth, json=body)
            assert (
                resp.status_code == 400
                and resp.json()["detail"] == "系统策略播报不可禁言，可在设置中关闭策略出股弹幕"
            )
        assert not db.fetch_scalar("SELECT COUNT(*) FROM barrage_mutes")
        assert http.delete(f"{MESSAGES}/{mid}", headers=auth).status_code == 200
        assert ws.receive_json()["type"] == "barrage_delete"
        assert tick(db, rt, {FIRST: [hit()]})["published"] == 0
        assert not http.get(RECENT, headers=user).json()["items"]
        for invalid in ({}, {"enabled": None}, {"enabled": 0}, {"strategy_signals_enabled": "true"}):
            assert http.put(SETTINGS, headers=auth, json=invalid).status_code == 422
        current = {"enabled": True, "strategy_signals_enabled": True}
        for change in (
            {"strategy_signals_enabled": False},
            {"enabled": False},
            {"strategy_signals_enabled": True},
        ):
            current.update(change)
            assert http.put(SETTINGS, headers=auth, json=change).json() == current
            assert http.get(SETTINGS, headers=auth).json() == current
            assert ws.receive_json() == {"type": "barrage_config", **change}
            assert tick(db, rt, {FIRST: [hit(Y)]}) == {"published": 0, "reason": "disabled"}
            assert (
                http.get(RECENT, headers=user).json()["strategy_signals_enabled"]
                == current["strategy_signals_enabled"]
            )
        assert http.post(PREVIEW, headers=auth).status_code == 403
        current = {"enabled": True, "strategy_signals_enabled": False}
        assert http.put(SETTINGS, headers=auth, json=current).json() == current
        assert ws.receive_json() == {"type": "barrage_config", **current}
        audit = db.fetch_scalar(
            "SELECT detail_json FROM audit_logs WHERE action='barrage_config' ORDER BY created_at DESC LIMIT 1"
        )
        assert json.loads(audit) == current
    partial = {"type": "barrage_config", "strategy_signals_enabled": False}
    assert Subscription().frame({**partial, "enabled": 0, "user_id": "private"}, "") == partial
    assert Subscription().frame({"type": "barrage_config", "enabled": 1}, "") is None


def add_pick(db, sym, score, factors, *, sid=FIRST):
    version = db.fetch_scalar(
        "SELECT version_id FROM strategy_versions WHERE strategy_id=? AND status='ACTIVE'", [sid]
    )
    db.execute(
        """INSERT INTO strategy_daily_picks (trade_date, version_id, strategy_id, symbol, name, score,
           grade, entry_close, factors_json) VALUES (?, ?, ?, ?, '样本', ?, 'S', 10, ?)""",
        [TD, version, sid, sym, score, json.dumps(factors, ensure_ascii=False)],
    )


def test_admin_preview_real_pick_audit_and_throttle(http, db):
    assert http.post(PREVIEW, headers=headers(TRADER)).status_code == 403
    set_barrage_strategy_signals_enabled(db, False)
    add_pick(db, Y, 99, {"tail_hard_block": True})
    add_pick(db, Z, 100, {}, sid="vol_breakout")
    add_pick(db, X, 92, {"dna_tag": "股性干净稳健"})
    db.execute(
        """INSERT INTO daily_quotes (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,
           turnover_yi,vol_mult_5d,ma5,ma10,ma20,boll_up,boll_low)
           VALUES (?,?,'样本',10,11,9,10,10,-1.235,1,1,1,1,1,1,1)""",
        [TD, X],
    )
    with http.websocket_connect("/ws/v1/barrage", headers=headers(TRADER)) as ws:
        assert not ws.receive_json()["strategy_signals_enabled"]
        denied = http.post(PREVIEW, headers=headers(ADMIN))
        assert (
            denied.status_code == 403
            and denied.json()["detail"] == "策略出股弹幕当前已暂停，请先开启后再试播"
        )
        assert not db.fetch_scalar("SELECT COUNT(*) FROM barrage_messages")
        assert not db.fetch_scalar("SELECT COUNT(*) FROM audit_logs WHERE action='barrage_test_signal'")
        enabled = http.put(SETTINGS, headers=headers(ADMIN), json={"strategy_signals_enabled": True})
        assert enabled.status_code == 200
        assert ws.receive_json() == {"type": "barrage_config", "strategy_signals_enabled": True}
        response = http.post(PREVIEW, headers=headers(ADMIN))
        assert response.status_code == 200
        item = response.json()
        assert re.fullmatch(r"sig_t_[0-9a-f]{24}", item["message_id"])
        assert item["stance"] == "SIGNAL" and not item["is_resonance"] and item["symbol"] == X
        assert item["content"] == "实盘示例 · S级 92分 · 股性干净稳健"
        assert item["mentions"][0]["pct_chg"] == -1.24 and item["author_label"] == "首板精选"
        assert ws.receive_json() == {"type": "barrage_new", "channel": "CN_A", "item": item}
    audit = db.fetchone_dict("SELECT * FROM audit_logs WHERE action='barrage_test_signal'")
    assert audit["actor_user_id"] == ADMIN.user_id and audit["resource_type"] == "barrage"
    assert audit["resource_id"] == item["message_id"]
    assert json.loads(audit["detail_json"]) == {"strategy_id": FIRST, "symbol": X, "trade_date": TD}
    retry = http.post(PREVIEW, headers=headers(ADMIN))
    assert retry.status_code == 429 and retry.json()["detail"] == "操作过于频繁，请 5 秒后再试"
    assert db.fetch_scalar("SELECT COUNT(*) FROM barrage_messages") == 1


@pytest.mark.parametrize("reason,tag", [("尾段砸盘，暂不参与", "竞价抢筹"), ("", "竞价抢筹 · 尾段砸盘")])
def test_preview_skips_tail_blocked_intraday_samples(http, db, reason, tag):
    sql = """INSERT INTO strategy_intraday_signals (trade_date,strategy_id,symbol,first_seen_at,
             first_price,first_pct_chg,first_grade,first_score,first_reason,first_signal_tag,last_seen_at,last_active_at)
             VALUES (?, 'r08_weak_to_strong', ?, '09:25', 10, 2, 'S', ?, ?, ?, '09:25', '09:25')"""
    db.execute(sql, [TD, X, 99, reason, tag])
    denied = http.post(PREVIEW, headers=headers(ADMIN))
    assert denied.status_code == 404 and denied.json()["detail"] == "暂无可用实盘策略出股样本"
    assert db.fetch_scalar("SELECT COUNT(*) FROM barrage_messages") == 0
    db.execute(sql, [TD, Y, 94, "", "竞价抢筹"])
    sent = http.post(PREVIEW, headers=headers(ADMIN))
    assert sent.status_code == 200 and sent.json()["symbol"] == Y


def test_admin_preview_empty_does_not_consume_cooldown(http, db):
    result = http.post(PREVIEW, headers=headers(ADMIN))
    assert result.status_code == 404 and result.json()["detail"] == "暂无可用实盘策略出股样本"
    assert not db.fetch_scalar("SELECT COUNT(*) FROM barrage_messages")
    add_pick(db, X, 91, {})
    sent = http.post(PREVIEW, headers=headers(ADMIN))
    assert sent.status_code == 200
    retry = http.post(PREVIEW, headers=headers(ADMIN))
    assert retry.status_code == 429


def test_preview_audit_failure_rolls_back_before_publish(db, monkeypatch):
    ensure_default_strategy_versions(db)
    add_pick(db, X, 91, {})
    rt = Mock()
    execute = db.execute

    def fail_audit(sql, params=None):
        if "INSERT INTO audit_logs" in sql:
            raise RuntimeError("unavailable")
        execute(sql, params)

    monkeypatch.setattr(db, "execute", fail_audit)
    with pytest.raises(RuntimeError, match="Audit persistence unavailable"):
        signals.publish_admin_test_strategy_signal(db, rt, ADMIN)
    rt.publish_event.assert_not_called()
    assert not db.fetch_scalar("SELECT COUNT(*) FROM barrage_messages")


def test_separate_stores_and_intraday_fallback(monkeypatch):
    olap = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    oltp = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    db = oltp_store.DualLayerStorageClient(olap, oltp)
    classify = oltp_store.classify_sql_layer
    layers = []

    def watch(sql):
        layers.append(classify(sql))
        return layers[-1]

    monkeypatch.setattr(oltp_store, "classify_sql_layer", watch)
    try:
        ensure_default_strategy_versions(db)
        add_pick(db, Y, 99, {"tail_hard_block": True})
        db.execute(
            """INSERT INTO strategy_intraday_signals (trade_date,strategy_id,symbol,name,first_seen_at,
               first_price,first_pct_chg,first_grade,first_score,first_signal_tag,last_seen_at,last_active_at)
               VALUES (?,?,?,'样本','09:48',10,2,'A',84,'放量上攻','09:49','09:49')""",
            [TD, TREND, X],
        )
        item = signals.publish_admin_test_strategy_signal(db, RedisRuntime(), ADMIN)
        assert item.symbol == X and item.content == "实盘示例 · A级 84分 · 放量上攻"
        assert item.mentions[0].pct_chg is None
        assert tick(db, Mock(), {FIRST: [hit()]})["published"] == 1
        assert oltp.fetch_scalar("SELECT COUNT(*) FROM barrage_messages") == 2
        assert not olap.fetch_scalar("SELECT COUNT(*) FROM barrage_messages")
        assert set(layers) == {"oltp", "olap"}
    finally:
        db.close()


def test_native_conflict_returning_and_postgres_translation(db):
    sql = signals._INSERT
    args = [
        "sig_s_123",
        "CN_A",
        signals.STRATEGY_SIGNAL_USER_ID,
        "首板精选",
        False,
        "低位首板",
        "SIGNAL",
        X,
        "样本",
        "CN_A",
        "[]",
        "2026-12-08 09:30:00",
    ]
    with db.oltp_transaction() as tx:
        assert tx.execute_returning_one(sql, args) == {"message_id": args[0]}
        assert tx.execute_returning_one(sql, args) is None
    translated, binds = oltp_store.translate_duckdb_sql_to_postgres(sql, args)
    assert oltp_store.classify_sql_layer(sql) == oltp_store.classify_sql_layer(translated) == "oltp"
    assert " ".join(translated.split()).endswith("ON CONFLICT (message_id) DO NOTHING RETURNING message_id")
    assert translated.count("ON CONFLICT") == 1 and "?" not in translated
    assert binds == {f"p{i}": arg for i, arg in enumerate(args)}
