"""Exercise both routes with the registered workspace policy and isolated observations."""

from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.security import get_optional_user
from app.domains import registry
from app.domains.market import kline_service
from app.domains.market.chan_schemas import ChanOverlayResponse
from app.infra.redis_client import RedisRuntime
from app.storage.duckdb_client import DuckDBClient, get_db
from tests.test_chan_overlay_causal import waves
from tests.test_market_consistency import db as db

ROOT = "/api/v1/market/kline/"


@pytest.fixture
def client(db, monkeypatch):
    app = FastAPI()
    registry.register_domain_routers(app)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_optional_user] = lambda: None
    monkeypatch.setattr(registry, "guest_workspace_enabled", lambda _: True)
    monkeypatch.setattr(
        kline_service, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: False)
    )
    return TestClient(app)


@pytest.mark.parametrize("period", ["day", "week", "month"])
@pytest.mark.parametrize("adjust", ["qfq", "none"])
def test_identical_prices(client, db, monkeypatch, period, adjust):
    rows = [dict(b, vol=100, amount_yi=10, prev_close=b["close"], pct_chg=0) for b in waves()]
    monkeypatch.setattr(kline_service, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: True))
    monkeypatch.setattr(
        kline_service, "_fetch_real_meoz_kline", lambda *a, **kw: {"bars": rows, "is_current": True}
    )
    monkeypatch.setattr(
        kline_service, "fetch_adj_factors", lambda *a, **kw: {rows[0]["iso"]: 1.032, rows[-1]["iso"]: 1.77}
    )
    params = dict(period=period, adjust=adjust, range="all")
    path = ROOT + "600519.SH"
    response = client.get(path + "/chan", params=params)
    assert response.status_code == 200
    assert db.fetch_scalar("SELECT COUNT(*) FROM kline_cache") == 0
    d = ChanOverlayResponse.model_validate(response.json())
    chart = client.get(path, params=params).json()
    assert d.adj_applied == chart["adj_applied"] == (adjust == "qfq")
    assert d.period == chart["period"] == period and d.adjust_mode == chart["adjust_mode"] == adjust
    assert d.strokes and d.pivots and d.bar_count == len(chart["bars"])
    assert d.visible_price_digest
    last = chart["bars"][-1]
    assert (d.latest_bar_high, d.latest_bar_low, d.latest_bar_close) == (last["h"], last["l"], last["c"])
    prices = {bar["iso"]: (bar["l"], bar["h"]) for bar in chart["bars"]}
    for s in d.strokes:
        assert s.start_price in prices[s.start_date] and s.end_price in prices[s.end_date]
    for sig in d.signals:
        assert sig.price in prices[sig.anchor_date]
    for p in d.pivots:
        assert {p.zd, p.zg}.issubset({x for pair in prices.values() for x in pair})


def test_auth_validation_no_data(client, monkeypatch):
    path = ROOT + "600519.SH/chan"
    for params in ({"period": "intraday"}, {"adjust": "hfq"}, {"range": "2y"}, {"as_of": "2025-02-30"}):
        assert client.get(path, params=params).status_code == 422
    empty = client.get(path).json()
    assert empty["bar_count"] == 0 and not empty["anchors"] and empty["summary_cn"]
    monkeypatch.setattr(registry, "guest_workspace_enabled", lambda _: False)
    for route in (path, ROOT + "600519.SH"):
        assert client.get(route).status_code == 401
    client.app.dependency_overrides[get_optional_user] = lambda: SimpleNamespace(
        user_id="a", must_change_password=True
    )
    assert client.get(path).status_code == 403
    client.app.dependency_overrides[get_optional_user] = lambda: SimpleNamespace(
        user_id="a", must_change_password=False
    )
    assert client.get(path).status_code == 200


def test_index_and_cutoff(client, db):
    from app.domains.trading_agent.tool_readers_structure import stock_structure

    db.executemany(
        "INSERT INTO kline_cache VALUES ('000001.SH','day',?,?,?,?,?,10,1,NULL,1)",
        [(b["iso"], b["open"], b["high"], b["low"], b["close"]) for b in waves()],
    )
    day = "2025-02-24"
    d = client.get(ROOT + "000001.SH/chan", params={"as_of": day}).json()
    assert d["name"] == "上证指数" and d["latest_trade_date"] == day and not d["adj_applied"]
    assert d["strokes"] and all(s["end_date"] <= day for s in d["strokes"])
    fallback = stock_structure(db, "000001.SH", day)
    assert fallback["trade_date"] == day and fallback["chan"]["anchors"] == d["anchors"]


def _sample_history():
    import random

    from app.domains.market import sessions

    days = sessions.recent_sessions("2026-12-11", 425)
    rng, price, rows = random.Random(0), 30, []
    for td in days:
        prev = price
        price = round(prev * rng.uniform(.965, 1.035), 2)
        rows.append(dict(
            tradedate=td.replace("-", ""), symbol="600410", open=prev, pre_close=prev, close=price,
            high=round(max(prev, price) + rng.random() * .24, 2),
            low=round(min(prev, price) - rng.random() * .24, 2), vol=500, amount=50000000,
        ))

    return days, rows


def test_stable_history_across_session_roll_and_ranges(client, monkeypatch):
    days, rows = _sample_history()
    starts = []

    class Adapter:
        def query(self, *args, params, **kwargs):
            starts.append(params["startdate"])
            return [r for r in rows if starts[-1] <= r["tradedate"] <= day.replace("-", "")]

        def close(self):
            pass

    ks = kline_service
    monkeypatch.setattr(ks, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: True))
    monkeypatch.setattr(ks, "_cst_now", lambda: datetime.fromisoformat(day + "T16:00:00+08:00"))
    monkeypatch.setattr(ks, "get_meoz_adapter", lambda _: Adapter())
    monkeypatch.setattr(ks, "get_latest_real_trade_date", lambda *a, **kw: day)
    monkeypatch.setattr(ks, "get_redis_runtime", lambda _: SimpleNamespace(get_json=lambda _: None))
    path = ROOT + "600410.SH/chan"

    def read(window):
        data = client.get(path, params={"adjust": "none", "range": window}).json()
        assert data["latest_trade_date"] == day
        return data

    def permanent(data, since):
        result = {}
        for key in ("strokes", "pivots", "signals", "divergence_pairs"):
            result[key] = [
                {k: v for k, v in item.items() if k != "clipped_left"}
                for item in data[key]
                if item.get("is_confirmed", True) and not item.get("is_extending")
                and (item.get("anchor_date") or item["end_date"]) >= since
            ]
        return result

    day = "2026-12-07"
    before = read("6m")
    day = "2026-12-08"
    after = read("6m")
    cutoff = days[days.index(day) - after["bar_count"] + 1]
    common = permanent(before, cutoff)
    assert all(common.values())
    for key, items in common.items():
        assert all(item in permanent(after, cutoff)[key] for item in items)
    for window in ("1y", "3y", "all"):
        assert permanent(after, cutoff) == permanent(read(window), cutoff)
    assert set(starts) == {"20150101"}
    third = next(s for s in common["signals"] if s["signal_id"] == "buy3-2026-11-12")
    assert (third["confirmed_date"], third["price"], third["invalidation_price"]) == (
        "2026-12-01", 23.12, 21.80
    )


def test_read_only_overlay_and_writable_short_history_preserve_fallback(client, db, monkeypatch):
    from unittest.mock import Mock

    from app.connectors import meoz_flagship
    from app.domains.market import sessions

    days = sessions.recent_sessions("2026-12-11", 320)
    rows = [dict(iso=d, open=10, close=10, low=9.9, high=10.1, vol=100, amount_yi=1,
                 prev_close=10, pct_chg=0) for d in days]
    key = "pgc:kline:stale:600410.SH:day"
    runtime = RedisRuntime("")
    runtime.set_json(key, dict(bars=rows))
    rt = Mock(wraps=runtime)
    cfg = SimpleNamespace(has_meoz_api_key=lambda: True)
    adapter = Mock()
    adapter.query.return_value = [dict(tradedate=days[0], adj_factor=1), dict(tradedate=days[-1], adj_factor=2)]
    monkeypatch.setattr(kline_service, "get_settings", lambda: cfg)
    monkeypatch.setattr(kline_service, "get_redis_runtime", lambda _: rt)
    monkeypatch.setattr(meoz_flagship, "get_redis_runtime", lambda _: rt)
    monkeypatch.setattr(meoz_flagship, "get_meoz_adapter", lambda _: adapter)
    monkeypatch.setattr(kline_service, "_fetch_real_meoz_kline_uncached",
                        Mock(side_effect=[[], rows[-205:], [], rows[-205:], []]))

    def read(window):
        return client.get(ROOT + "600410.SH/chan", params={"range": window}).json()

    assert read("all")["bar_count"] == 320
    short = read("6m")
    assert 0 < short["bar_count"] < 205 and short["adj_applied"]
    assert read("all")["bar_count"] == 320
    assert db.fetch_scalar("SELECT COUNT(*) FROM kline_cache") == 0
    adapter.query.side_effect = meoz_flagship.MeoZForbiddenError("forbidden")
    assert not meoz_flagship.fetch_adj_factors("600410.SH", days[0], cfg, cache_writes=False)
    assert {call[0] for call in rt.method_calls} == {"get_json"}
    # Normal cache writers must also preserve historical rows.
    kline_service._fetch_real_meoz_kline("600410.SH", "day", 307, cfg, cache_writes=True)
    assert runtime.get_json(key)["bars"] == rows and read("all")["bar_count"] == 320


def test_contiguous_indices_skip_dirty_candles_before_and_inside_window(client, monkeypatch):
    rows = waves()
    rows[2]["close"] = rows[15]["close"] = 0
    monkeypatch.setattr(kline_service, "_load_duckdb_fallback_bars", lambda *a, **kw: rows)
    data = client.get(ROOT + "600410.SH/chan", params={"range": "all"}).json()
    assert data["strokes"] and data["pivots"]
    for kind, suffix in (("strokes", "idx"), ("pivots", "index")):
        for item in data[kind]:
            for side in ("start", "end"):
                raw = item[f"{side}_{suffix}"]
                assert raw not in (2, 15)
                assert item[f"valid_{side}_index"] == raw - (raw > 2) - (raw > 15)


@pytest.mark.parametrize("window", ["6m", "1y", "3y", "all"])
def test_short_chart_and_full_seed_use_identical_visible_adjustment(client, monkeypatch, window):
    from app.domains.market import sessions

    days = sessions.recent_sessions("2026-12-11", 425)
    rows = [dict(b, iso=day, vol=100, amount_yi=1, prev_close=b["close"], pct_chg=0)
            for day, b in zip(days, waves() * 8, strict=False)]
    assert len(rows) == len(days)

    def read(*args, **kw):
        size = {"6m": 205, "1y": 330}.get(window, 425)
        return dict(bars=rows if not kw["cache_writes"] else rows[-size:], is_current=True)

    ks = kline_service
    monkeypatch.setattr(ks, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: True))
    monkeypatch.setattr(ks, "_fetch_real_meoz_kline", read)
    monkeypatch.setattr(ks, "fetch_adj_factors", lambda sym, start, **kw: {
        d: factor for d, factor in ((days[0], 1), (days[-50], 1.6)) if d >= start
    })
    path = ROOT + "600410.SH"
    chart, overlay = [client.get(path + suffix, params={"range": window}).json() for suffix in ("", "/chan")]
    assert overlay["latest_trade_date"] == chart["latest_trade_date"] == days[-1]
    assert overlay["adj_applied"] and chart["adj_applied"]
    assert chart["bars"][-51]["c"] == round(rows[-51]["close"] / 1.6, 2)
    prices = {b["iso"]: (b["l"], b["h"]) for b in chart["bars"]}
    assert len(prices) == overlay["bar_count"] and overlay["strokes"]
    for stroke in overlay["strokes"]:
        assert stroke["end_price"] in prices[stroke["end_date"]]
        if not stroke["clipped_left"]:
            assert stroke["start_price"] in prices[stroke["start_date"]]


@pytest.mark.parametrize("remote", [False, True], ids=["memory", "two-redis-clients"])
def test_concurrent_writers_preserve_long_history(client, db, monkeypatch, request, remote):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from unittest.mock import Mock

    import fakeredis

    from app.domains.market import sessions

    db.close()
    ro = DuckDBClient(db.db_path, db.schema_sql_path, read_only=True)
    request.addfinalizer(ro.close)
    client.app.dependency_overrides[get_db] = lambda: ro
    short = RedisRuntime("")
    long = short
    if remote:
        server = fakeredis.FakeServer()
        long = RedisRuntime("")
        for runtime in (short, long):
            runtime._sync_client = fakeredis.FakeRedis(server=server, decode_responses=True)
    days = sessions.recent_sessions("2026-12-11", 320)
    rows = [dict(iso=d, open=10, close=10, low=9.9, high=10.1, vol=100, amount_yi=1,
                 prev_close=10, pct_chg=0) for d in days]
    ks = kline_service
    cfg = SimpleNamespace(has_meoz_api_key=lambda: True)
    monkeypatch.setattr(ks, "get_settings", lambda: cfg)
    monkeypatch.setattr(ks, "get_redis_runtime", lambda _: short)
    monkeypatch.setattr(ks, "_ashare_session_meta", lambda: (False, True, days[-1]))
    monkeypatch.setattr(ks, "_fetch_real_meoz_kline_uncached",
                        lambda s, p, n, *a, **kw: rows[-205:] if n == 307 else rows)
    key = ks._stale_cache_key("600410.SH", "day")
    short.set_json(key, {"bars": rows[-150:]})
    read = short.get_json
    paused, resume = Event(), Event()

    def interleave(k):
        value = read(k)
        if k == key and not paused.is_set():
            assert len(value["bars"]) == 150
            paused.set()
            assert resume.wait(10)
        return value

    def get(window, suffix=""):
        res = client.get(ROOT + "600410.SH" + suffix, params={"range": window, "adjust": "none"})
        assert res.status_code == 200
        return res.json()

    monkeypatch.setattr(short, "get_json", interleave)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(get, "6m")
        try:
            assert paused.wait(5)
            monkeypatch.setattr(ks, "get_redis_runtime", lambda _: long)
            assert len(get("all")["bars"]) == len(read(key)["bars"]) == 320
        finally:
            resume.set()
        assert len(future.result(5)["bars"]) == 125
    assert long.get_json(key)["bars"] == rows
    monkeypatch.setattr(ks, "_ashare_session_meta", lambda: (False, True, "2026-12-14"))
    monkeypatch.setattr(ks, "_fetch_real_meoz_kline_uncached", lambda *a, **kw: [])
    spy = Mock(wraps=long)
    monkeypatch.setattr(ks, "get_redis_runtime", lambda _: spy)
    assert get("all", "/chan")["bar_count"] == 320
    assert {call[0] for call in spy.method_calls} == {"get_json"}
    assert ro.fetch_scalar("SELECT COUNT(*) FROM kline_cache") == 0


def test_same_day_hot_snapshot_and_force_refresh(client, monkeypatch):
    from unittest.mock import Mock

    days, rows = _sample_history()
    day = days[-3]
    assert day == "2026-12-09"
    rt = RedisRuntime("")
    ks = kline_service
    monkeypatch.setattr(ks, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: True))
    monkeypatch.setattr(ks, "get_redis_runtime", lambda _: rt)
    monkeypatch.setattr(ks, "_cst_now", lambda: datetime.fromisoformat(day + "T14:03:00+08:00"))
    monkeypatch.setattr(ks, "_ashare_session_meta", lambda: (True, False, day))
    monkeypatch.setattr(ks, "get_latest_real_trade_date", lambda *a, **kw: day)
    adapter = Mock()
    adapter.query.side_effect = lambda *a, params, **kw: [
        r for r in rows if params["startdate"] <= r["tradedate"] <= day.replace("-", "")
    ]
    monkeypatch.setattr(ks, "get_meoz_adapter", lambda *_: adapter)

    def get(suffix="", refresh=False):
        params = {"range": "6m", "adjust": "none", "refresh": refresh}
        reply = client.get(ROOT + "600410.SH" + suffix, params=params)
        assert reply.status_code == 200
        return reply.json()

    old = get()
    # Prime the fixed-history hot key too. A stale all-window chart must not
    # convince the read-only overlay that the old short-window price is current.
    assert client.get(ROOT + "600410.SH", params={"range": "all", "adjust": "none"}).status_code == 200
    prior = get("/chan")
    assert old["bars"][-1]["h"] == prior["latest_bar_high"] == 23.53
    rows[-3].update(high=23.93, close=23.93)
    short = get()
    overlay = get("/chan")
    for key in ("symbol", "period", "range", "adjust_mode", "latest_trade_date", "bar_count", "adj_applied"):
        assert short[key] == overlay[key]
    assert short["bars"] == old["bars"] and len(short["bars"]) == 125
    assert overlay["visible_price_digest"] != prior["visible_price_digest"]
    assert overlay["latest_bar_high"] == overlay["strokes"][-1]["end_price"] == 23.93
    fresh = get(refresh=True)
    assert fresh["bars"] == get()["bars"]
    assert fresh["bars"][-1]["h"] == fresh["bars"][-1]["c"] == overlay["latest_bar_close"] == 23.93
    rows[-6]["high"] += .1
    revised = get("/chan")
    assert revised["latest_bar_high"] == overlay["latest_bar_high"]
    assert revised["visible_price_digest"] != overlay["visible_price_digest"]
