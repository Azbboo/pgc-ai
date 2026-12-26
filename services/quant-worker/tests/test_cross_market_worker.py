"""No network, PG or external Redis. Exercise real inbox writes and snapshot publication."""

import json
from datetime import UTC, datetime, timedelta
from threading import Event
from unittest.mock import Mock

import fakeredis
import pytest
from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.domains.admin.settings_store import set_barrage_strategy_signals_enabled
from app.domains.market.sessions import CN
from app.storage.duckdb_client import DuckDBClient
from app.storage.snapshot_publisher import publish_duckdb_snapshot

from worker import cross_market_sync as sync
from worker.ignition_monitor import scan_ignition

AT = datetime(2026, 12, 17, 10, 0, tzinfo=CN)
SYMS = ["002268.SZ", "688561.SH", "002439.SZ", "300369.SZ"]


class Runtime:
    def __init__(self):
        self.is_redis_enabled = True
        self.cache = {}
        self.redis = fakeredis.FakeRedis(decode_responses=True)
        self.sent = []
        self.tick(AT)

    def tick(self, at):
        self.cache["pgc:screener:last_sync:2026-12-17"] = dict(
            trade_date="2026-12-17", verified_symbols=SYMS, ts=at.timestamp(), is_closed_final=False
        )

    def get_json(self, key):
        return self.cache.get(key)

    def set_json(self, key, value, **kw):
        assert kw["shared"]
        self.cache[key] = value
        return True

    def publish_event(self, event, **kw):
        self.sent.append(event)

    @property
    def keys(self):
        return set(self.redis.keys("*:first")) | set(self.redis.keys("*:upgrade"))

    def eval_shared(self, script, keys, args):
        result = self.redis.eval(script, len(keys), *keys, *args)
        self.cache[keys[1]] = int(self.redis.get(keys[1]) or 0)
        return result


@pytest.fixture
def db(tmp_path):
    db = DuckDBClient(tmp_path / "worker.duckdb", DEFAULT_SCHEMA_PATH)
    for uid, status in [("member", "active"), ("disabled", "disabled"), ("user-demo-trader", "active")]:
        db.execute(
            """INSERT INTO users(user_id,username,display_name,password_hash,status,last_active_at)
            VALUES(?,?,?,'',?,?)""",
            [uid, uid, uid, status, AT.astimezone(UTC).replace(tzinfo=None)],
        )
    for sym in SYMS:
        db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES(?,?,'测试')", [sym, sym[:6]])
        db.execute(
            """INSERT INTO screener_daily_snapshot
            (trade_date,symbol,name,open,high,low,close,prev_close,vol,amount_yi,pct_chg)
            VALUES ('2026-12-17',?,'测试',10,10.2,10,10.2,10,200,8,2)""",
            [sym],
        )
        db.execute(
            """INSERT INTO strategy_intraday_signals
            (trade_date,symbol,name,strategy_id,first_grade,max_score,first_seen_at,last_seen_at,last_active_at,
            first_price,first_pct_chg,status,latest_pct_chg)
            VALUES ('2026-12-17',?,'测试','a','A',90,'09:58','09:59','09:59',10.1,1,'ACTIVE',2)""",
            [sym],
        )
    yield db
    db.close()


def test_two_phases_dedup_inbox_and_barrage(db):
    rt = Runtime()
    assert scan_ignition(db, rt, AT) == 1
    assert scan_ignition(db, rt, AT) == 0
    db.execute("UPDATE screener_daily_snapshot SET close=10.6,pct_chg=6")
    db.execute("UPDATE strategy_intraday_signals SET last_seen_at='10:04'")
    later = AT + timedelta(minutes=5)
    rt.tick(later)
    assert scan_ignition(db, rt, later) == 1
    assert scan_ignition(db, rt, later) == 0
    events = db.fetchall_dicts("select user_id,payload from user_alert_history order by first_at")
    assert len(events) == len(rt.sent) == db.fetch_scalar("select count(*) from barrage_messages") == 2
    for event, label in zip(events, ["初动异动", "共振升级"], strict=True):
        data = json.loads(event["payload"])
        assert event["user_id"] == "member" and data["source"] == "ignition" and label in data["message"]
    assert all("member" not in str(event) for event in rt.sent)
    from app.domains.barrage.service import recent_barrage
    from app.infra.redis_client import RedisRuntime

    reader = RedisRuntime("")
    try:
        read = {r.message_id: r.is_resonance for r in recent_barrage(db, reader, None, "CN_A", None, 20).items}
    finally:
        reader.close()
    for event, prefix, value in zip(rt.sent, ("sig_i_", "sig_r_"), (False, True), strict=True):
        item = event["item"]
        mid = item["message_id"]
        assert mid.startswith(prefix) and len(mid.encode()) == 28
        assert item["is_resonance"] is read[mid] is value
    # A restarted cache cannot duplicate the inbox message or its public announcement.
    rt = Runtime()
    later += timedelta(minutes=20)
    rt.tick(later)
    db.execute("UPDATE strategy_intraday_signals SET last_seen_at='10:24'")
    scan_ignition(db, rt, later)
    assert db.fetch_scalar("select count(*) from user_alert_history") == 2
    assert not rt.sent


def test_fail_closed_on_stale_unverified_redis_and_lunch(db):
    rt = Runtime()
    rt.is_redis_enabled = False
    assert not scan_ignition(db, rt, AT)
    rt.is_redis_enabled = True
    assert not scan_ignition(db, rt, AT + timedelta(minutes=6))
    noon = AT.replace(hour=12)
    rt.tick(noon)
    assert not scan_ignition(db, rt, noon)
    rt.tick(AT)
    rt.cache["pgc:screener:last_sync:2026-12-17"]["verified_symbols"] = SYMS[:2]
    assert not scan_ignition(db, rt, AT)
    rt.tick(AT)
    db.execute("UPDATE strategy_intraday_signals SET status='FADED'")
    assert not scan_ignition(db, rt, AT)
    db.execute("UPDATE strategy_intraday_signals SET status='ACTIVE',latest_pct_chg=-1")
    assert not scan_ignition(db, rt, AT)
    db.execute(
        "UPDATE strategy_intraday_signals SET latest_pct_chg=2,last_seen_at='09:49',first_seen_at='09:48'"
    )
    assert not scan_ignition(db, rt, AT)
    assert not rt.keys and not rt.sent


def test_barrage_toggle_does_not_disable_inbox(db):
    set_barrage_strategy_signals_enabled(db, False)
    rt = Runtime()
    assert scan_ignition(db, rt, AT) == 1 and not rt.sent
    assert db.fetch_scalar("SELECT count(*) from user_alert_history") == 1


def test_sync_missing_publication_and_stop(db, tmp_path, monkeypatch):
    get = Mock(return_value=25)
    monkeypatch.setattr(sync, "sync_sector_history", get)
    monkeypatch.setattr(sync, "securities", lambda: {"CIBR": None, "SMH": None})
    db.execute("INSERT INTO us_sector_etf_daily(trade_date,symbol,close) VALUES('2026-12-16','SMH',12)")
    cfg = Settings(_env_file=None)
    stop = Event()
    assert sync.sync_missing(db, cfg, AT, stop) == 25
    assert get.call_args.kwargs["symbols"] == {"CIBR"}
    stop.set()
    assert not sync.sync_missing(db, cfg, AT, stop)
    monkeypatch.setattr(sync, "sync_subtheme_kpl_members", Mock(return_value=0))
    monkeypatch.setattr(sync, "get_redis_runtime", lambda cfg: Runtime())
    scheduler = sync.CrossMarketSync(db, cfg)
    scheduler._refresh(AT.replace(hour=17))
    path = tmp_path / "reader.duckdb"
    assert publish_duckdb_snapshot(db, path)
    reader = DuckDBClient(path, DEFAULT_SCHEMA_PATH, read_only=True)
    try:
        assert reader.fetch_scalar("select count(*) from subtheme_daily_pulse") == 18
        assert reader.fetch_scalar("select count(*) from us_sector_etf_daily") == 1
    finally:
        reader.close()
    scheduler.start()
    scheduler.close()
    assert not scheduler.thread.is_alive() and not scheduler.network.is_alive()


def test_jitter_uses_previous_slot_without_rounding_the_clock(db):
    rt = Runtime()
    at = AT.replace(hour=9, minute=36, second=6)
    db.execute("UPDATE users SET last_active_at='2026-12-17 01:30:00'")
    rt.tick(at)
    # 09:58 signals are not known at either scan.
    assert scan_ignition(db, rt, at) == 0
    key = "pgc:ignition:quotes:2026-12-17:"
    assert rt.cache[key + "09:35"] == {"ts": at.timestamp(), "quotes": dict.fromkeys(SYMS, 10.2)}
    assert key + "09:36" not in rt.cache
    db.execute("UPDATE screener_daily_snapshot SET close=10.6,pct_chg=6")
    later = at.replace(minute=40, second=6)
    rt.tick(later + timedelta(seconds=1))
    assert not scan_ignition(db, rt, later)
    rt.tick(later)
    assert scan_ignition(db, rt, later) == 1
    assert key + "09:40" in rt.cache
    assert rt.keys == {"pgc:ignition:2026-12-17:SUB:CYBERSEC:first"}
    data = json.loads(db.fetch_scalar("SELECT payload FROM user_alert_history"))
    assert "五分钟加速" in data["message"] and "策略集中" not in data["message"]
    assert not scan_ignition(db, rt, later)


def test_previous_imported_bar_window_and_signal_lookback(db, monkeypatch):
    rt = Runtime()
    at = AT.replace(hour=9, minute=41)
    rt.tick(at)
    db.executemany(
        """INSERT INTO intraday_vwap_bars(trade_date,symbol,minute_label,price,vwap_price,import_batch)
           VALUES('2026-12-17',?,?,?,10,?)""",
        [
            (s, m, p, b)
            for s in SYMS
            for m, p, b in [
                ("09:33", 9, "batch"),
                ("09:34", 10.2, "batch"),
                ("09:35", 9.9, "batch"),
                ("09:36", 0, "batch"),
                ("09:37", 10.2, ""),
                ("09:38", 10.2, "batch"),
            ]
        ],
    )
    assert scan_ignition(db, rt, at) == 1
    assert rt.cache["pgc:ignition:2026-12-17:SUB:CYBERSEC:evidence"]["rapid"]
    db.execute("DELETE FROM intraday_vwap_bars WHERE minute_label BETWEEN '09:34' AND '09:37'")
    rt = Runtime()
    rt.tick(at)
    assert scan_ignition(db, rt, at) == 0
    # A cold cache cannot grant a second first notification. Use an unsent direction for lookback.
    monkeypatch.setattr("worker.ignition_monitor.constituents", lambda *_: {"SUB:XINCHUANG": SYMS})
    db.execute("UPDATE strategy_intraday_signals SET first_seen_at='09:35',last_seen_at='09:42'")
    assert not scan_ignition(db, rt, at)
    db.execute("UPDATE strategy_intraday_signals SET last_seen_at='09:35'")
    assert scan_ignition(db, rt, at) == 1
    assert rt.cache["pgc:ignition:2026-12-17:SUB:XINCHUANG:evidence"]["hits"] == 4


@pytest.mark.parametrize("written", [0, 5220])
def test_holiday_backoff_includes_repeated_historical_bars(db, monkeypatch, written):
    fetch = Mock(return_value=written)
    monkeypatch.setattr(sync, "sync_sector_history", fetch)
    job = sync.CrossMarketSync(db, Settings(_env_file=None))
    at = AT.replace(hour=7, minute=45)
    for i in range(6):
        job._download_once(at + timedelta(minutes=10 * i))
    assert fetch.call_count == 1
    assert job.retry_after >= at + timedelta(hours=1)
    # A different expected trading date bypasses a still-active cooldown.
    job.retry_after = at + timedelta(days=2)
    job._download_once(at + timedelta(days=1))
    assert fetch.call_count == 2


def test_partial_sync_continues_after_ten_minutes(db, monkeypatch):
    def fill(*args, **kw):
        db.execute(
            "INSERT OR IGNORE INTO us_sector_etf_daily(trade_date,symbol,close) VALUES('2026-12-16','CIBR',10)"
        )
        return 1

    fetch = Mock(side_effect=fill)
    monkeypatch.setattr(sync, "sync_sector_history", fetch)
    job = sync.CrossMarketSync(db, Settings(_env_file=None))
    at = AT.replace(hour=7, minute=45)
    job._download_once(at)
    job._download_once(at + timedelta(minutes=9))
    assert fetch.call_count == 1 and job.pending.is_set()
    job._download_once(at + timedelta(minutes=10))
    assert fetch.call_count == 2 and "CIBR" not in fetch.call_args.kwargs["symbols"]


@pytest.mark.parametrize(
    "start,end,expected",
    [
        ("09:39:57", "09:40:01", 0),
        ("09:35:00", "09:44:00", 0),
        ("09:36:00", "09:40:00", 1),
        ("09:35:00", "09:42:00", 1),
        ("09:35:00", "09:42:01", 0),
        ("11:30:00", "13:00:00", 0),
    ],
)
def test_quote_batch_time_not_just_minute_slot(db, start, end, expected):
    rt = Runtime()
    db.execute("DELETE FROM strategy_intraday_signals")

    def tick(clock):
        moment = datetime.fromisoformat("2026-12-17T" + clock).replace(tzinfo=CN)
        rt.tick(moment)
        return scan_ignition(db, rt, moment)

    assert tick(start) == 0
    db.execute("UPDATE screener_daily_snapshot SET close=10.6,pct_chg=6")
    assert tick(end) == expected
    assert len(rt.sent) == expected


def test_real_quote_time_can_differ_from_scan_time(db):
    rt = Runtime()
    db.execute("DELETE FROM strategy_intraday_signals")
    rt.tick(AT)
    assert not scan_ignition(db, rt, AT)
    db.execute("UPDATE screener_daily_snapshot SET close=10.6,pct_chg=6")
    rt.tick(AT + timedelta(seconds=40))
    assert not scan_ignition(db, rt, AT + timedelta(minutes=5))
    assert not rt.sent


def test_public_failure_does_not_abort_next_sector_or_retry_private_inbox(db, monkeypatch, caplog):
    from worker import ignition_monitor as monitor

    rt = Runtime()
    monkeypatch.setattr(monitor, "constituents", lambda *a: {"SUB:CYBERSEC": SYMS, "SUB:XINCHUANG": SYMS})
    send = Mock(side_effect=[RuntimeError("isolated"), True])
    monkeypatch.setattr(monitor, "publish_ignition_signal", send)
    assert scan_ignition(db, rt, AT) == 2
    assert send.call_count == 2 and "day=2026-12-17 sector=SUB:CYBERSEC phase=first" in caplog.text
    assert not scan_ignition(db, rt, AT)
    assert db.fetch_scalar("SELECT count(*) FROM user_alert_history") == 2


@pytest.mark.parametrize("vol", [0, None, float("nan"), float("inf")])
def test_bad_volume_stops_cluster_notification(db, vol):
    rt = Runtime()
    db.execute("DELETE FROM screener_daily_snapshot WHERE symbol=?", [SYMS[-1]])
    db.execute("UPDATE screener_daily_snapshot SET vol=? WHERE symbol=?", [vol, SYMS[0]])
    assert not scan_ignition(db, rt, AT)
    assert not rt.sent and not db.fetch_scalar("SELECT count(*) FROM user_alert_history")


def test_wait_receipts_only_go_to_current_eligible_members(db, monkeypatch):
    from app.domains.monitor.discovery_feed import DiscoveryChoice, decide, read_feed
    from app.domains.monitor.preferences import (
        AlertSettings,
        PreferenceChange,
        change_preferences,
        preferences,
    )

    from worker import discovery_checks

    at = AT.replace(hour=16)
    close = at.replace(hour=15, minute=10) + timedelta(days=1)
    db.execute("""INSERT INTO subtheme_daily_pulse(trade_date,subtheme_code,subtheme_name,stage,rank_today,avg_pct,
              red_ratio_pct,strategy_cluster_cnt,updated_at,top_members_json)
              VALUES ('2026-12-17','SUB:CYBERSEC','网络安全','EARLY_IGNITION',1,2,80,3,'2026-12-17 02:30:00','[]')""")
    db.execute("""INSERT INTO screener_daily_snapshot
              SELECT * REPLACE (DATE '2026-12-18' AS trade_date) FROM screener_daily_snapshot""")
    db.execute("INSERT INTO users(user_id,username,display_name,password_hash) VALUES('off','off','off','')")
    db.execute("UPDATE users SET status='active'")
    for owner in ("member", "off", "disabled"):
        item = read_feed(db, owner, now=at)["items"][0]
        decide(
            db,
            owner,
            DiscoveryChoice(event_id=item["id"], receipt=item["receipt"], revision=0, choice="wait"),
            now=at,
        )
    db.execute("UPDATE users SET status='disabled' WHERE user_id='disabled'")
    change_preferences(
        db,
        "off",
        PreferenceChange(
            market="CN_A",
            revision=preferences(db, "off")["revision"],
            action="configure",
            settings=AlertSettings(discoveries=0),
        ),
    )
    rt = Runtime()
    rt.cache["pgc:screener:last_sync:2026-12-18"] = dict(
        trade_date="2026-12-18", ts=close.timestamp(), verified_symbols=SYMS, is_closed_final=True
    )
    monkeypatch.setattr(discovery_checks, "get_redis_runtime", lambda: rt)
    assert discovery_checks.evaluate_market_shifts(db, now_cn=close) == 1
    assert db.fetchall_tuples("SELECT user_id FROM user_alert_history") == [("member",)]
    assert db.fetch_scalar("SELECT count(*) FROM user_discovery_decisions WHERE choice='wait'") == 3
