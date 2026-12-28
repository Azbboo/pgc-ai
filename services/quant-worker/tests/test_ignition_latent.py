"""Run the worker against isolated snapshots and the production quota script on fake Redis."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import Mock

import fakeredis
import pytest
from app.config import Settings
from app.domains.market import sessions
from app.infra.redis_client import RedisRuntime
from test_cross_market_worker import AT, SYMS, Runtime
from test_cross_market_worker import db as db

from worker import cross_market_sync as sync
from worker import ignition_monitor as monitor

DAY = str(AT.date())
PREV = sessions.prior_session(DAY)
KEY = "pgc:cross_market:latent_pool:" + PREV
COUNT = f"pgc:ignition:{DAY}:daily_count"


def pool(db, at, cached=True, dynamic=False):
    rt = Runtime()
    rt.tick(at)
    db.execute("DELETE FROM strategy_intraday_signals")
    more = [f"60500{i}.SH" for i in range(6)]
    db.executemany(
        """INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        VALUES (?,?,'基准',10,10,10,10,10,0,100,1)""",
        [(DAY, s) for s in more],
    )
    rt.cache["pgc:screener:last_sync:" + DAY]["verified_symbols"] = SYMS + more
    db.executemany(
        """INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,vol,amount_yi)
        VALUES (?,?,'测试',10,10,10,10,10,0,500,2)""",
        [(td, SYMS[0]) for td in sessions.recent_sessions(PREV, 5)],
    )
    old = at - timedelta(minutes=5)
    rt.cache[f"pgc:ignition:quotes:{DAY}:" + old.strftime("%H:%M")] = dict(
        ts=old.timestamp(), quotes=dict.fromkeys(SYMS, 10.1)
    )
    if cached:
        rt.cache[KEY] = [
            dict(
                code="gas" if dynamic else "SUB:CYBERSEC",
                name="燃气轮机" if dynamic else "网络安全",
                members=SYMS,
                picks=[dict(symbol=SYMS[0])],
            )
        ]
    else:
        members = [dict(symbol=s, latent_selected=i == 0) for i, s in enumerate(SYMS)]
        db.execute(
            """INSERT INTO subtheme_daily_pulse(trade_date,subtheme_code,subtheme_name,top_members_json)
                   VALUES (?,'SUB:CYBERSEC','网络安全',?)""",
            [PREV, json.dumps(members)],
        )
    return rt


@pytest.mark.parametrize("hour,minute,cached", [(9, 35, True), (10, 15, False)])
def test_window_cache_and_fallback(db, hour, minute, cached):
    at = AT.replace(hour=hour, minute=minute)
    db.execute("UPDATE users SET last_active_at='2026-12-17 01:30:00'")
    rt = pool(db, at, cached, dynamic=cached)
    assert monitor.scan_ignition(db, rt, at) == 1
    assert monitor.scan_ignition(db, rt, at) == 0
    assert len(rt.sent) == 1 and "潜伏早盘确认" in rt.sent[0]["item"]["content"]
    assert "燃气轮机" in rt.sent[0]["item"]["content"] if cached else "网络安全" in rt.sent[0]["item"]["content"]
    payload = json.loads(db.fetch_scalar("SELECT payload FROM user_alert_history"))
    assert payload["phase"] == "latent_confirm" and rt.cache[COUNT] == 1


def test_stale_missing_high_open_and_thin_volume_fail_closed(db):
    rt = pool(db, AT)
    assert not monitor.scan_ignition(db, rt, AT + timedelta(minutes=6))
    meta = rt.cache["pgc:screener:last_sync:" + DAY]
    meta["verified_symbols"].remove(SYMS[2])
    meta["verified_symbols"].remove(SYMS[3])
    assert not monitor.scan_ignition(db, rt, AT)
    meta["verified_symbols"].extend(SYMS[2:])
    for opening, volume in [(10.51, 200), (10.3, 200), (10, 70)]:
        db.execute(
            "UPDATE screener_daily_snapshot SET open=?,vol=? WHERE trade_date=? AND symbol=?",
            [opening, volume, DAY, SYMS[0]],
        )
        assert not monitor.scan_ignition(db, rt, AT)
    db.execute("UPDATE screener_daily_snapshot SET open=10,vol=80 WHERE trade_date=?", [DAY])
    assert monitor.scan_ignition(db, rt, AT) == 1


def test_atomic_shared_quota_and_outage(db, monkeypatch):
    rt = RedisRuntime("")
    rt._sync_client = fakeredis.FakeRedis(decode_responses=True)
    db.execute("UPDATE users SET status='disabled'")
    publish = Mock(wraps=monitor.publish_ignition_signal)
    monkeypatch.setattr(monitor, "publish_ignition_signal", publish)
    codes = list(monitor.BY_CODE)

    def notify(code):
        return monitor._notify(db, rt, AT, code, False, 2, 2)

    with ThreadPoolExecutor(max_workers=6) as executor:
        assert sum(executor.map(notify, codes[:12])) == 3
    assert db.fetch_scalar("SELECT count(*) FROM barrage_messages") == 3
    assert publish.call_count == 3 and int(rt._sync_client.get(COUNT)) == 3
    assert 100790 <= rt._sync_client.ttl(COUNT) <= 100800
    monkeypatch.setattr(rt._sync_client, "eval", Mock(side_effect=ConnectionError()))
    assert not notify(codes[-1]) and publish.call_count == 3
    rt.close()


def test_two_intraday_hits_require_non_defensive(db):
    rt = Runtime()
    db.execute("UPDATE strategy_intraday_signals SET status='FADED' WHERE symbol IN (?,?)", SYMS[2:])
    db.execute("UPDATE strategy_intraday_signals SET strategy_id='consumer_dividend_rotation'")
    assert not monitor.scan_ignition(db, rt, AT)
    db.execute("UPDATE strategy_intraday_signals SET strategy_id='inst_vcp_breakout' WHERE symbol=?", [SYMS[0]])
    assert monitor.scan_ignition(db, rt, AT) == 1


def test_close_without_receipt_retains_pulses_only(db, monkeypatch):
    rt = Runtime()
    client = Mock()
    monkeypatch.setattr(sync, "MeoZAdapter", lambda _: client)
    monkeypatch.setattr(sync, "get_redis_runtime", lambda _: rt)
    write = Mock(wraps=rt.set_json)
    rt.set_json = write
    failing = Mock(side_effect=RuntimeError("offline"))
    monkeypatch.setattr(sync, "sync_subtheme_kpl_members", failing)
    scheduler = sync.CrossMarketSync(db, Settings(_env_file=None))
    scheduler._refresh(AT)
    assert not failing.called and not write.called
    scheduler._refresh(AT.replace(hour=17))
    assert failing.call_count == 1 and client.close.called
    assert db.fetch_scalar("SELECT count(*) FROM subtheme_daily_pulse") == 18
    write.assert_not_called()
    assert not db.fetch_scalar("SELECT count(*) FROM sector_close_archive WHERE level LIKE 'LP:%'")


def test_confirmation_time_speed_and_wide_open(db):
    from worker.ignition_latent import scan_latent_confirm

    rt = pool(db, AT)
    snap = rt.cache["pgc:screener:last_sync:" + DAY]
    directions = rt.cache[KEY]
    bars = {
        s: dict(symbol=s, prev_close=10, open=10, close=10.2, pct_chg=2, vol=200, vwap=None, earlier=10)
        for s in SYMS
    }

    def scan(h, m):
        at = AT.replace(hour=h, minute=m)
        return scan_latent_confirm(db, at, dict(snap, ts=at.timestamp()), directions, bars, {})

    assert not scan(9, 34) and not scan(10, 16) and scan(9, 35)
    for earlier in (9.8, 10.19, None):
        for row in bars.values():
            row.update(earlier=earlier)
        assert not scan(10, 0)
    assert scan(9, 35)
    db.execute(
        "UPDATE screener_daily_snapshot SET symbol=? WHERE symbol=? AND trade_date<?", [SYMS[1], SYMS[0], DAY]
    )
    directions[0]["picks"][0]["symbol"] = SYMS[1]
    for row in bars.values():
        row.update(earlier=10)
    bars[SYMS[1]].update(open=10.8, vwap=10.2)
    assert scan(10, 0)
    bars[SYMS[1]].update(open=10.81)
    assert not scan(10, 0)
