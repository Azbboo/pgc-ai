"""PGC-B15 backend tests: read-only bounded /chan?refresh=true admission & coalescing."""

from __future__ import annotations

import importlib
import importlib.util
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_optional_user
from app.connectors import meoz_flagship
from app.domains import registry
from app.domains.market import chan_service, kline_service
from app.infra.redis_client import RedisRuntime
from app.storage.duckdb_client import get_db
from tests.test_chan_overlay_causal import waves
from tests.test_market_chan_api import ROOT, _sample_history
from tests.test_market_consistency import db as db


def _guard_module():
    if importlib.util.find_spec("app.domains.market.chan_refresh_guard") is None:
        return None
    return importlib.import_module("app.domains.market.chan_refresh_guard")


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def fake_clock():
    return FakeClock()


@pytest.fixture
def guard_factory(monkeypatch, fake_clock):
    mod = _guard_module()

    def install(**kwargs):
        if mod is None:
            return None
        kwargs.setdefault("clock", fake_clock)
        g = mod.ChanRefreshGuard(**kwargs)
        monkeypatch.setattr(mod, "_DEFAULT_GUARD", g)
        monkeypatch.setattr(chan_service, "get_chan_refresh_guard", lambda: g)
        return g

    install()
    return install


@pytest.fixture
def client(db, monkeypatch, guard_factory):
    app = FastAPI()
    registry.register_domain_routers(app)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_optional_user] = lambda: None
    monkeypatch.setattr(registry, "guest_workspace_enabled", lambda _: True)
    monkeypatch.setattr(
        kline_service, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: False)
    )
    return TestClient(app)


def test_post_close_1610_stale_all_hot_and_readonly_refresh(client, db, monkeypatch, fake_clock):
    days, rows = _sample_history()
    day = days[-3]  # 2026-12-09
    rt = RedisRuntime("")
    ks = kline_service
    monkeypatch.setattr(ks, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: True))
    monkeypatch.setattr(ks, "get_redis_runtime", lambda _: rt)
    monkeypatch.setattr(ks, "_cst_now", lambda: datetime.fromisoformat(day + "T16:10:00+08:00"))
    monkeypatch.setattr(ks, "_ashare_session_meta", lambda: (False, True, day))
    monkeypatch.setattr(ks, "get_latest_real_trade_date", lambda *a, **kw: day)
    adapter = Mock()
    adapter.query.side_effect = lambda *a, params, **kw: [
        r for r in rows if params["startdate"] <= r["tradedate"] <= day.replace("-", "")
    ]
    monkeypatch.setattr(ks, "get_meoz_adapter", lambda *_: adapter)

    # 16:10: prime all-window hot key with price A (high=23.53, close=23.21).
    assert client.get(ROOT + "600410.SH", params={"range": "all", "adjust": "none"}).status_code == 200
    all_hot_key = f"{ks._hot_cache_key('600410.SH', 'day', ks.CHAN_FIXED_START)}:{day}:close"
    assert rt.get_json(all_hot_key)["bars"][-1]["high"] == 23.53

    # Upstream revises to B (23.93); first 6m kline read gets B.
    rows[-3].update(high=23.93, close=23.93)
    chart_6m = client.get(ROOT + "600410.SH", params={"range": "6m", "adjust": "none"}).json()
    assert chart_6m["bars"][-1]["c"] == 23.93

    # Default /chan and refresh=false still see stale hot A (high=23.53).
    stale_default = client.get(ROOT + "600410.SH/chan", params={"range": "6m", "adjust": "none"}).json()
    stale_false = client.get(
        ROOT + "600410.SH/chan", params={"range": "6m", "adjust": "none", "refresh": "false"}
    ).json()
    assert stale_default["latest_bar_high"] == stale_false["latest_bar_high"] == 23.53

    # Read-only refresh=true fetches B (23.93) without writing Redis or DuckDB.
    spy_rt = Mock(wraps=rt)
    monkeypatch.setattr(ks, "get_redis_runtime", lambda _: spy_rt)
    before_cache_rows = db.fetch_scalar("SELECT COUNT(*) FROM kline_cache")
    fresh = client.get(
        ROOT + "600410.SH/chan", params={"range": "6m", "adjust": "none", "refresh": "true"}
    )
    assert fresh.status_code == 200
    body = fresh.json()
    assert body["latest_bar_close"] == 23.93 and body["latest_bar_high"] == 23.93
    assert body["bar_count"] == len(chart_6m["bars"]) and body["data_origin"] == "live"
    assert body["visible_price_digest"] != stale_default["visible_price_digest"]
    # Zero Redis writes on market read path; old all hot key untouched; DuckDB untouched.
    assert {c[0] for c in spy_rt.method_calls}.issubset({"get_json"})
    assert rt.get_json(all_hot_key)["bars"][-1]["high"] == 23.53
    assert db.fetch_scalar("SELECT COUNT(*) FROM kline_cache") == before_cache_rows


@pytest.mark.parametrize("first_req", [("all", "none"), ("6m", "qfq")])
def test_eight_concurrent_mixed_window_and_adjust_coalesce_raw_and_factors(
    client, monkeypatch, first_req
):
    ks = kline_service
    cfg = SimpleNamespace(has_meoz_api_key=lambda: True)
    rt = RedisRuntime("")
    spy_rt = Mock(wraps=rt)
    raw_bars = [
        dict(iso="2025-12-09", open=10.0, high=10.2, low=9.8, close=10.0, prev_close=10.0, pct_chg=0.0, vol=100, amount_yi=1.0),
        dict(iso="2026-09-08", open=10.0, high=10.2, low=9.8, close=10.0, prev_close=10.0, pct_chg=0.0, vol=100, amount_yi=1.0),
        dict(iso="2026-12-09", open=10.0, high=10.2, low=9.8, close=10.0, prev_close=10.0, pct_chg=0.0, vol=100, amount_yi=1.0),
    ]
    raw_calls = 0
    factor_calls = 0
    leader_entered = Event()
    release_leader = Event()

    def slow_raw(*args, **kwargs):
        nonlocal raw_calls
        raw_calls += 1
        leader_entered.set()
        assert release_leader.wait(5)
        return list(raw_bars)

    def counted_factors(sym, start, settings=None, *, cache_writes=True):
        nonlocal factor_calls
        assert cache_writes is False
        factor_calls += 1
        return {"2025-12-09": 1.0, "2026-09-08": 2.0, "2026-12-09": 2.0}

    monkeypatch.setattr(ks, "get_settings", lambda: cfg)
    monkeypatch.setattr(ks, "get_redis_runtime", lambda _: spy_rt)
    monkeypatch.setattr(meoz_flagship, "get_redis_runtime", lambda _: spy_rt)
    monkeypatch.setattr(ks, "_cst_now", lambda: datetime.fromisoformat("2026-12-09T16:10:00+08:00"))
    monkeypatch.setattr(ks, "_ashare_session_meta", lambda: (False, True, "2026-12-09"))
    monkeypatch.setattr(ks, "_fetch_real_meoz_kline_uncached", slow_raw)
    monkeypatch.setattr(ks, "fetch_adj_factors", counted_factors)

    others = [
        ("all", "qfq"), ("6m", "qfq"), ("6m", "none"), ("all", "none"),
        ("6m", "qfq"), ("all", "qfq"), ("6m", "none"),
    ]
    plan = [first_req, *others]
    waiter_barrier = Barrier(len(others))

    def call_one(idx_pair):
        idx, (rng, adj) = idx_pair
        if idx > 0:
            assert leader_entered.wait(5)
            waiter_barrier.wait(5)
        res = client.get(
            ROOT + "600410.SH/chan",
            params={"range": rng, "adjust": adj, "refresh": "true"},
        )
        return rng, adj, res.status_code, res.json()

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(call_one, item) for item in enumerate(plan)]
        assert leader_entered.wait(5)
        Event().wait(0.12)
        release_leader.set()
        results = [f.result(10) for f in futs]

    assert raw_calls == 1
    assert factor_calls == 1
    assert {c[0] for c in spy_rt.method_calls}.issubset({"get_json"})
    for rng, adj, status, body in results:
        assert status == 200
        if rng == "all" and adj == "qfq":
            assert body["bar_count"] == 3 and body["adj_applied"] is True
        elif rng == "6m" and adj == "qfq":
            assert body["bar_count"] == 2 and body["adj_applied"] is False
        elif rng == "6m" and adj == "none":
            assert body["bar_count"] == 2 and body["adj_applied"] is False
        elif rng == "all" and adj == "none":
            assert body["bar_count"] == 3 and body["adj_applied"] is False


def test_cooldown_budget_concurrency_degradation_and_recovery(
    client, monkeypatch, fake_clock, guard_factory
):
    ks = kline_service
    cfg = SimpleNamespace(has_meoz_api_key=lambda: True)
    rt = RedisRuntime("")
    rows = [dict(b, vol=100, amount_yi=10, prev_close=b["close"], pct_chg=0) for b in waves()]
    monkeypatch.setattr(ks, "get_settings", lambda: cfg)
    monkeypatch.setattr(ks, "get_redis_runtime", lambda _: rt)
    monkeypatch.setattr(ks, "_cst_now", lambda: datetime.fromisoformat("2026-12-09T16:10:00+08:00"))
    monkeypatch.setattr(ks, "_ashare_session_meta", lambda: (False, True, "2026-12-09"))
    monkeypatch.setattr(ks, "_fetch_real_meoz_kline_uncached", lambda *a, **kw: list(rows))

    # 1. Alias canonicalization: 600410.SH, 600410 and sh600410 share cooldown.
    r1 = client.get(ROOT + "600410.SH/chan", params={"adjust": "none", "refresh": "true"})
    assert r1.status_code == 200
    r2 = client.get(ROOT + "600410/chan", params={"adjust": "none", "refresh": "true"})
    assert r2.status_code == 429
    assert int(r2.headers["Retry-After"]) == 5
    assert "5 秒" in r2.json()["detail"]
    r3 = client.get(ROOT + "sh600410/chan", params={"adjust": "none", "refresh": "true"})
    assert r3.status_code == 429

    # Index 000001.SH vs stock 000001.SZ are distinct admission keys.
    assert client.get(ROOT + "000001.SH/chan", params={"adjust": "none", "refresh": "true"}).status_code == 200
    assert client.get(ROOT + "000001.SZ/chan", params={"adjust": "none", "refresh": "true"}).status_code == 200

    # Invalid/mismatched suffixes rejected with 422 on refresh=true, compatible on refresh=false.
    for bad in ("600410.XX", "600410.SZ", "NOTASTOCK"):
        assert client.get(ROOT + f"{bad}/chan", params={"adjust": "none", "refresh": "true"}).status_code == 422
        assert client.get(ROOT + f"{bad}/chan", params={"adjust": "none"}).status_code == 200

    # Cooldown recovers after 5s.
    fake_clock.advance(5.1)
    assert client.get(ROOT + "600410.SH/chan", params={"adjust": "none", "refresh": "true"}).status_code == 200

    # 2. Non-empty degraded fallback must NOT write 5s success cooldown.
    guard_factory()
    rt.set_json(ks._stale_cache_key("600519.SH", "day"), {"bars": rows[:20]})
    monkeypatch.setattr(ks, "_fetch_real_meoz_kline_uncached", lambda *a, **kw: [])
    deg1 = client.get(ROOT + "600519.SH/chan", params={"adjust": "none", "refresh": "true"})
    assert deg1.status_code == 200
    assert deg1.json()["data_origin"] == "cached"
    assert deg1.json()["stale_reason"] == "upstream_timeout_or_empty"
    deg2 = client.get(ROOT + "600519.SH/chan", params={"adjust": "none", "refresh": "true"})
    assert deg2.status_code == 200  # Not blocked by 5s cooldown!

    # 3. 20/60s sliding window budget across distinct symbols + failure does not refund budget.
    guard_factory()
    monkeypatch.setattr(ks, "_fetch_real_meoz_kline_uncached", lambda *a, **kw: list(rows))
    for i in range(19):
        sym = f"60{i:04d}.SH"
        assert client.get(ROOT + f"{sym}/chan", params={"adjust": "none", "refresh": "true"}).status_code == 200

    # 20th request raises an exception -> consumes the 20th slot and does NOT refund it.
    def boom(*a, **kw):
        raise RuntimeError("upstream boom")

    monkeypatch.setattr(ks, "_fetch_real_meoz_kline_uncached", boom)
    with pytest.raises(RuntimeError, match="upstream boom"):
        client.get(ROOT + "609998.SH/chan", params={"adjust": "none", "refresh": "true"})

    monkeypatch.setattr(ks, "_fetch_real_meoz_kline_uncached", lambda *a, **kw: list(rows))
    blocked = client.get(ROOT + "609999.SH/chan", params={"adjust": "none", "refresh": "true"})
    assert blocked.status_code == 429
    retry_after = int(blocked.headers["Retry-After"])
    assert retry_after >= 59 and f"{retry_after} 秒" in blocked.json()["detail"]

    fake_clock.advance(60.1)
    assert client.get(ROOT + "609999.SH/chan", params={"adjust": "none", "refresh": "true"}).status_code == 200


def test_global_concurrency_waiter_timeout_lru_and_as_of_auth(
    client, db, monkeypatch, fake_clock, guard_factory
):
    ks = kline_service
    cfg = SimpleNamespace(has_meoz_api_key=lambda: True)
    rt = RedisRuntime("")
    rows = [dict(b, vol=100, amount_yi=10, prev_close=b["close"], pct_chg=0) for b in waves()]
    monkeypatch.setattr(ks, "get_settings", lambda: cfg)
    monkeypatch.setattr(ks, "get_redis_runtime", lambda _: rt)
    monkeypatch.setattr(ks, "_cst_now", lambda: datetime.fromisoformat("2026-12-09T16:10:00+08:00"))
    monkeypatch.setattr(ks, "_ashare_session_meta", lambda: (False, True, "2026-12-09"))

    # 1. Global concurrency cap = 4 + waiter timeout does NOT evict leader slot.
    guard_factory(max_inflight=4, wait_timeout_seconds=0.08, max_tracked_keys=6)
    entered = [Event() for _ in range(4)]
    release = Event()
    idx_map = {f"60000{i}.SH": i for i in range(4)}

    def blocking_raw(symbol, *a, **kw):
        if symbol in idx_map:
            entered[idx_map[symbol]].set()
            assert release.wait(5)
        return list(rows)

    monkeypatch.setattr(ks, "_fetch_real_meoz_kline_uncached", blocking_raw)
    with ThreadPoolExecutor(max_workers=6) as pool:
        leaders = [
            pool.submit(client.get, ROOT + f"60000{i}.SH/chan", params={"adjust": "none", "refresh": "true"})
            for i in range(4)
        ]
        for ev in entered:
            assert ev.wait(5)
        # 5th distinct symbol blocked by global concurrency cap 4.
        fifth = client.get(ROOT + "600009.SH/chan", params={"adjust": "none", "refresh": "true"})
        assert fifth.status_code == 429
        # Waiter on active key 600000.SH times out cleanly without disturbing leader.
        timed_out = client.get(ROOT + "600000.SH/chan", params={"adjust": "none", "refresh": "true"})
        assert timed_out.status_code == 429
        release.set()
        assert all(f.result(5).status_code == 200 for f in leaders)

    # 2. Valid as_of ignores refresh=true (0 upstream, 0 factor, 0 budget consumed).
    upstream_spy = Mock(return_value=list(rows))
    factor_spy = Mock(return_value={"2025-01-01": 1.0})
    monkeypatch.setattr(ks, "_fetch_real_meoz_kline_uncached", upstream_spy)
    monkeypatch.setattr(ks, "fetch_adj_factors", factor_spy)
    db.executemany(
        "INSERT INTO kline_cache VALUES ('000001.SH','day',?,?,?,?,?,10,1,NULL,1)",
        [(b["iso"], b["open"], b["high"], b["low"], b["close"]) for b in waves()],
    )
    hist = client.get(ROOT + "000001.SH/chan", params={"as_of": "2025-02-24", "refresh": "true"})
    assert hist.status_code == 200
    assert hist.json()["data_origin"] == "offline" and hist.json()["adj_applied"] is False
    assert upstream_spy.call_count == 0 and factor_spy.call_count == 0

    # 3. Invalid refresh boolean and invalid as_of return 422; 401/403 preserved.
    assert client.get(ROOT + "600410.SH/chan", params={"refresh": "notabool"}).status_code == 422
    assert client.get(ROOT + "600410.SH/chan", params={"as_of": "2025-02-30", "refresh": "true"}).status_code == 422
    monkeypatch.setattr(registry, "guest_workspace_enabled", lambda _: False)
    assert client.get(ROOT + "600410.SH/chan", params={"refresh": "true"}).status_code == 401
    client.app.dependency_overrides[get_optional_user] = lambda: SimpleNamespace(
        user_id="u1", must_change_password=True
    )
    assert client.get(ROOT + "600410.SH/chan", params={"refresh": "true"}).status_code == 403

    # 4. Day/week/month refresh & no-API-key offline degradation (no cooldown).
    client.app.dependency_overrides[get_optional_user] = lambda: SimpleNamespace(
        user_id="u1", must_change_password=False
    )
    guard_factory()
    for p in ("day", "week", "month"):
        r = client.get(ROOT + "600410.SH/chan", params={"period": p, "adjust": "none", "refresh": "true"})
        assert r.status_code == 200 and r.json()["period"] == p
    monkeypatch.setattr(ks, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: False))
    off1 = client.get(ROOT + "600411.SH/chan", params={"adjust": "none", "refresh": "true"})
    off2 = client.get(ROOT + "600411.SH/chan", params={"adjust": "none", "refresh": "true"})
    assert off1.status_code == 200 and off2.status_code == 200
    assert off1.json()["data_origin"] == "unavailable" and off1.json()["stale_reason"] == "offline_empty"


def test_p1_01_factor_phase_holds_concurrency_slot_and_recovers_from_error(
    client, monkeypatch, fake_clock, guard_factory
):
    ks = kline_service
    cfg = SimpleNamespace(has_meoz_api_key=lambda: True)
    rt = RedisRuntime("")
    rows = [
        dict(iso="2025-12-09", open=10.0, high=10.2, low=9.8, close=10.0, prev_close=10.0, pct_chg=0.0, vol=100, amount_yi=1.0),
        dict(iso="2026-12-09", open=10.0, high=10.2, low=9.8, close=10.0, prev_close=10.0, pct_chg=0.0, vol=100, amount_yi=1.0),
    ]
    monkeypatch.setattr(ks, "get_settings", lambda: cfg)
    monkeypatch.setattr(ks, "get_redis_runtime", lambda _: rt)
    monkeypatch.setattr(ks, "_cst_now", lambda: datetime.fromisoformat("2026-12-09T16:10:00+08:00"))
    monkeypatch.setattr(ks, "_ashare_session_meta", lambda: (False, True, "2026-12-09"))
    monkeypatch.setattr(ks, "_fetch_real_meoz_kline_uncached", lambda *a, **kw: list(rows))

    g = guard_factory(max_inflight=4, wait_timeout_seconds=0.1)
    entered = [Event() for _ in range(4)]
    release = Event()
    idx_map = {f"60000{i}.SH": i for i in range(4)}

    def slow_factors(sym, *a, **kw):
        if sym in idx_map:
            entered[idx_map[sym]].set()
            assert release.wait(5)
        return {"2025-12-09": 1.0, "2026-12-09": 2.0}

    monkeypatch.setattr(ks, "fetch_adj_factors", slow_factors)
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [
            pool.submit(client.get, ROOT + f"60000{i}.SH/chan", params={"adjust": "qfq", "range": "all", "refresh": "true"})
            for i in range(4)
        ]
        for ev in entered:
            assert ev.wait(5)
        # All 4 slots must remain active during slow factor phase; 5th symbol is rejected (429).
        assert len(g._inflight) == 4 and len(g._cooldowns) == 0
        fifth = client.get(ROOT + "600004.SH/chan", params={"adjust": "qfq", "range": "all", "refresh": "true"})
        assert fifth.status_code == 429
        # Same key during slow factor phase coalesces and hits bounded wait timeout (not premature 5s cooldown).
        same_wait = client.get(ROOT + "600000.SH/chan", params={"adjust": "qfq", "range": "all", "refresh": "true"})
        assert same_wait.status_code == 429 and int(same_wait.headers["Retry-After"]) == 2
        release.set()
        assert all(f.result(5).status_code == 200 and f.result(5).json()["adj_applied"] is True for f in futs)
    assert len(g._inflight) == 0 and len(g._cooldowns) == 4

    # Factor exception degrades cleanly to adj_applied=False, releases slot, and next refresh recovers.
    guard_factory()
    monkeypatch.setattr(ks, "fetch_adj_factors", Mock(side_effect=RuntimeError("factor down")))
    r_err = client.get(ROOT + "600519.SH/chan", params={"adjust": "qfq", "range": "all", "refresh": "true"})
    assert r_err.status_code == 200 and r_err.json()["adj_applied"] is False
    fake_clock.advance(5.1)
    monkeypatch.setattr(ks, "fetch_adj_factors", lambda *a, **kw: {"2025-12-09": 1.0, "2026-12-09": 2.0})
    r_ok = client.get(ROOT + "600519.SH/chan", params={"adjust": "qfq", "range": "all", "refresh": "true"})
    assert r_ok.status_code == 200 and r_ok.json()["adj_applied"] is True


def test_p1_02_non_ascii_and_invalid_prefix_rejected_422_before_budget(client, monkeypatch, guard_factory):
    ks = kline_service
    cfg = SimpleNamespace(has_meoz_api_key=lambda: True)
    rt = RedisRuntime("")
    raw_spy = Mock(return_value=[])
    monkeypatch.setattr(ks, "get_settings", lambda: cfg)
    monkeypatch.setattr(ks, "get_redis_runtime", lambda _: rt)
    monkeypatch.setattr(ks, "_fetch_real_meoz_kline_uncached", raw_spy)
    g = guard_factory()

    for bad in ("６００４１０.SH", "９９９９９９", "123456.BJ", "123456", "999999.BJ", "000000.SZ"):
        res = client.get(ROOT + f"{bad}/chan", params={"adjust": "none", "refresh": "true"})
        assert res.status_code == 422, bad
        # Ordinary read compatibility must remain unaffected.
        assert client.get(ROOT + f"{bad}/chan", params={"adjust": "none"}).status_code == 200, bad
    assert raw_spy.call_count == 6  # Only the 6 ordinary reads touched upstream; 0 refresh calls!
    assert len(g._budget_hits) == 0


@pytest.mark.parametrize("code", ["399001", "399005", "399006", "399300", "899050"])
def test_r2_bare_index_aliases_share_budget_and_cooldown(client, monkeypatch, fake_clock, guard_factory, code):
    exchange = "BJ" if code == "899050" else "SZ"
    canonical = f"{code}.{exchange}"
    rows = [dict(b, vol=100, amount_yi=10, prev_close=b["close"], pct_chg=0) for b in waves()]
    raw = Mock(return_value=rows)
    monkeypatch.setattr(kline_service, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: True))
    monkeypatch.setattr(kline_service, "get_redis_runtime", lambda _: RedisRuntime(""))
    monkeypatch.setattr(kline_service, "_ashare_session_meta", lambda: (False, True, "2026-12-09"))
    monkeypatch.setattr(kline_service, "_fetch_real_meoz_kline_uncached", raw)
    guard = guard_factory()

    def refresh(symbol):
        return client.get(ROOT + f"{symbol}/chan", params={"adjust": "none", "refresh": "true"})

    first = refresh(code)
    assert first.status_code == 200
    assert first.json()["symbol"] == canonical
    for alias in (exchange.lower() + code, canonical):
        blocked = refresh(alias)
        assert (blocked.status_code, blocked.headers.get("Retry-After")) == (429, "5")
    for bad in ("399999", "899999", f"{code}.SH"):
        assert refresh(bad).status_code == 422
    assert len(guard._budget_hits) == raw.call_count == 1
    fake_clock.advance(5)
    assert refresh(canonical).status_code == 200
    assert refresh(code).status_code == 429
    assert len(guard._budget_hits) == raw.call_count == 2
    assert refresh("000001").json()["symbol"] == "000001.SZ"
    assert refresh("000001.SH").json()["symbol"] == "000001.SH"
