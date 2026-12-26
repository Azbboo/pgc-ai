"""Exercise actual Redis Lua and OLTP writes in isolated in-process fixtures."""

import fakeredis
import pytest
from app.domains.admin.settings_store import set_barrage_strategy_signals_enabled
from app.infra.redis_client import RedisRuntime
from test_cross_market_worker import AT, SYMS
from test_cross_market_worker import db as db
from test_ignition_latent import COUNT, DAY, pool

from worker import ignition_monitor as monitor

CODES = list(monitor.BY_CODE)
PREFIX = f"pgc:ignition:{DAY}:"


@pytest.fixture
def rt():
    runtime = RedisRuntime("")
    runtime._sync_client = fakeredis.FakeRedis(decode_responses=True)
    yield runtime
    runtime.close()


def send(db, rt, i=0, latent=False):
    return monitor._notify(db, rt, AT, CODES[i], False, 0, 2, latent_name="潜伏方向" if latent else None)


def test_p12_no_delivery_returns_reservation(db, rt):
    db.execute("UPDATE users SET status='disabled'")
    set_barrage_strategy_signals_enabled(db, False)
    for i in range(3):
        assert send(db, rt, i) == 0
    assert not int(rt._sync_client.get(COUNT) or 0)
    assert not rt._sync_client.get(PREFIX + CODES[0] + ":first")
    set_barrage_strategy_signals_enabled(db, True)
    assert [send(db, rt, i) for i in [0, 3, 4, 5]] == [1, 1, 1, 0]


def test_p12_redis_eval_outage_cannot_strand_first(db, rt, monkeypatch):
    def offline(*args):
        raise ConnectionError()

    with monkeypatch.context() as patch:
        patch.setattr(rt._sync_client, "eval", offline)
        assert not send(db, rt)
    assert send(db, rt) == 1 and int(rt._sync_client.get(COUNT)) == 1


def test_p12_error_before_delivery_releases_only_my_lease(db, rt, monkeypatch):
    db.execute("UPDATE users SET status='disabled'")
    key = PREFIX + CODES[0] + ":first"

    def replaced(*args, **kwargs):
        rt._sync_client.set(key, "different-owner")
        rt._sync_client.set(COUNT, 2)
        raise RuntimeError("not delivered")

    with monkeypatch.context() as patch:
        patch.setattr(monitor, "publish_ignition_signal", replaced)
        assert not send(db, rt)
    assert rt._sync_client.get(key) == "different-owner" and int(rt._sync_client.get(COUNT)) == 2


@pytest.mark.parametrize("public", [True, False])
def test_p13_count_eviction_and_full_cache_loss(db, rt, public):
    if public:
        db.execute("UPDATE users SET status='disabled'")
    else:
        set_barrage_strategy_signals_enabled(db, False)
    assert [send(db, rt, i) for i in range(3)] == [1, 1, 1]
    rt._sync_client.delete(COUNT)
    assert not send(db, rt, 3)
    rt._sync_client.flushall()
    assert not send(db, rt, 4)
    table = "barrage_messages" if public else "user_alert_history"
    assert db.fetch_scalar("SELECT count(*) FROM " + table) == 3


def test_p13_confirmation_and_first_are_one_identity(db, rt):
    assert send(db, rt, latent=True) == 1
    rt._sync_client.flushall()
    assert not send(db, rt)
    assert db.fetch_scalar("SELECT count(*) FROM user_alert_history") == 1
    assert db.fetch_scalar("SELECT count(*) FROM barrage_messages") == 1
    assert send(db, rt, 1) == 1 and int(rt._sync_client.get(COUNT)) == 2


def test_p13_persistence_failure_fails_closed(db, rt, monkeypatch):
    def unavailable(*args):
        raise RuntimeError("unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(db, "oltp_transaction", unavailable)
        assert not send(db, rt)
        assert not db.fetch_scalar("SELECT count(*) FROM user_alert_history")
    assert send(db, rt)


@pytest.mark.parametrize("latent", [True, False])
def test_p14_exact_five_minutes_precedes_nearby_import(db, latent):
    local = pool(db, AT)
    if not latent:
        local.cache.pop("pgc:cross_market:latent_pool:2026-12-16")
    key = PREFIX.replace("ignition:", "ignition:quotes:") + "09:55"
    local.cache[key]["quotes"] = dict.fromkeys(SYMS, 10.19)
    db.executemany(
        """INSERT INTO intraday_vwap_bars(trade_date,symbol,minute_label,price,vwap_price,import_batch)
                 VALUES(?,?,'09:56',10,10,'verified')""",
        [(DAY, s) for s in SYMS],
    )
    assert not monitor.scan_ignition(db, local, AT)
    # Both are fallbacks now. The cache is closer than the four-minute bar.
    local.cache[key]["ts"] -= 20
    assert not monitor.scan_ignition(db, local, AT)
    db.executemany(
        """INSERT INTO intraday_vwap_bars(trade_date,symbol,minute_label,price,vwap_price,import_batch)
                 VALUES(?,?,'09:55',10,10,'verified')""",
        [(DAY, s) for s in SYMS],
    )
    assert monitor.scan_ignition(db, local, AT) == 1


def test_p14_opening_precedes_four_minute_import_at_0935(db):
    at = AT.replace(hour=9, minute=35)
    rt = pool(db, at)
    rt.cache.pop(PREFIX.replace("ignition:", "ignition:quotes:") + "09:30")
    db.execute("UPDATE screener_daily_snapshot SET open=10.19 WHERE trade_date=?", [DAY])
    db.executemany(
        """INSERT INTO intraday_vwap_bars(trade_date,symbol,minute_label,price,vwap_price,import_batch)
                 VALUES(?,?,'09:31',10,10,'verified')""",
        [(DAY, s) for s in SYMS],
    )
    assert not monitor.scan_ignition(db, rt, at)
    db.execute("UPDATE screener_daily_snapshot SET open=10 WHERE trade_date=?", [DAY])
    assert monitor.scan_ignition(db, rt, at) == 1
