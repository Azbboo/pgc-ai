"""S66B S1 red-to-green tests: MeoZ hotstock error classification & granular cooldowns, Jiuyan search isolation."""

from __future__ import annotations

import logging
import threading
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.connectors import intel_sources, kol_forum_base, kol_forum_sources
from app.connectors.meoz_adapter import MeoZAdapter, MeoZError
from app.infra.redis_client import RedisRuntime, get_redis_runtime, reset_redis_runtime

DAY = "2026-12-17"


@pytest.fixture(autouse=True)
def _clean_runtime():
    rt = RedisRuntime("")
    reset_redis_runtime(rt)
    kol_forum_sources.reset_kol_source_breakers()
    yield rt
    kol_forum_sources.reset_kol_source_breakers()
    rt.clear_local_state()


def _make_adapter(handler) -> MeoZAdapter:
    cfg = Settings(meoz_api_key="test-key-secret")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    ad = MeoZAdapter(cfg, http_client=client)
    ad.sync_manifest = lambda force=False: True  # type: ignore[method-assign]
    return ad


def test_s1_meoz_hotstock_pre_flattening_classification_and_granular_cooldown(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="pgc_ai.intel_sources")
    now = [10000.0]
    monkeypatch.setattr(intel_sources.time, "time", lambda: now[0])
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: True)

    calls: list[dict[str, Any]] = []
    wc_mode = ["html"]

    def handler(req: httpx.Request) -> httpx.Response:
        body = req.read().decode("utf-8")
        import json

        payload = json.loads(body)
        params = payload.get("params") or {}
        calls.append(params)
        kind = params.get("type")
        if kind == "wc&renqi":
            if wc_mode[0] == "html":
                return httpx.Response(200, text="<html>blocked</html>")
            if wc_mode[0] == "biz":
                return httpx.Response(200, json={"code": 40001, "msg": "SENSITIVE_UPSTREAM_MSG"})
            if wc_mode[0] == "empty_obj":
                return httpx.Response(200, json={})
            if wc_mode[0] == "all_filtered":
                return httpx.Response(200, json={"code": 0, "data": [{"bad_field": "x"}]})
            if wc_mode[0] == "valid_empty":
                return httpx.Response(200, json={"code": 0, "data": []})
            return httpx.Response(200, json={"code": 0, "data": [{"s": "600410", "n": "华胜天成", "rank": 1, "value": 99}]})
        if kind == "dfcf&guba":
            return httpx.Response(200, json={"code": 0, "data": [{"symbol": "300502", "name": "新易盛", "rank": 1, "value": 80}]})
        return httpx.Response(200, json={"code": 0, "data": [{"s": "603366", "n": "日出东方", "rank": 2, "value": 70}]})

    monkeypatch.setattr(intel_sources, "get_meoz_adapter", lambda cfg: _make_adapter(handler))
    fetcher = intel_sources.MeoZIntelFetcher(Settings(meoz_api_key="test-key-secret"))

    # 1. First failure on wc&renqi (non-JSON HTML): logs 1 WARNING, cools 15m; dfcf & xq STILL succeed!
    r1 = fetcher.fetch_hot_stocks(DAY)
    assert {x["symbol"] for x in r1} == {"300502.SZ", "603366.SH"}
    assert sum(1 for c in calls if c["type"] == "wc&renqi") == 1
    warns = [rec for rec in caplog.records if rec.levelno == logging.WARNING and "wc&renqi" in rec.message]
    assert len(warns) == 1

    # 2. Within 15m cooldown -> wc&renqi skipped (0 requests), dfcf & xq & historical=True still work!
    now[0] += 300.0
    r2 = fetcher.fetch_hot_stocks(DAY)
    assert {x["symbol"] for x in r2} == {"300502.SZ", "603366.SH"}
    assert sum(1 for c in calls if c["type"] == "wc&renqi") == 1

    # Historical query is independent of live wc&renqi cooldown!
    wc_mode[0] = "ok"
    r_hist = fetcher.fetch_hot_stocks(DAY, historical=True)
    assert [x["symbol"] for x in r_hist] == ["600410.SH"]

    # 3. Live wc&renqi cooldown expires at +901s -> single probe gets biz error (40001) -> DEBUG (not WARNING), cooldown 30m, secret msg never logged!
    wc_mode[0] = "biz"
    now[0] += 605.0
    fetcher.fetch_hot_stocks(DAY)
    assert sum(1 for c in calls if c["type"] == "wc&renqi") == 3  # 1 live + 1 hist + 1 probe
    warns_after = [rec for rec in caplog.records if rec.levelno == logging.WARNING and "wc&renqi" in rec.message]
    assert len(warns_after) == 1
    assert not any("SENSITIVE_UPSTREAM_MSG" in rec.message for rec in caplog.records)

    # Still cooling at +1000s (because 2nd failure is 30m = 1800s!).
    now[0] += 1000.0
    fetcher.fetch_hot_stocks(DAY)
    assert sum(1 for c in calls if c["type"] == "wc&renqi") == 3

    # 4. At +1805s probe gets valid data -> recovers with 1 INFO!
    wc_mode[0] = "ok"
    now[0] += 805.0
    r_rec = fetcher.fetch_hot_stocks(DAY)
    assert "600410.SH" in {x["symbol"] for x in r_rec}
    infos = [rec for rec in caplog.records if rec.levelno == logging.INFO and "recovered" in rec.message]
    assert len(infos) == 1

    # 5. Valid empty list {"code": 0, "data": []} does NOT trigger cooldown.
    wc_mode[0] = "valid_empty"
    c_before = sum(1 for c in calls if c["type"] == "wc&renqi")
    fetcher.fetch_hot_stocks(DAY)
    fetcher.fetch_hot_stocks(DAY)
    assert sum(1 for c in calls if c["type"] == "wc&renqi") == c_before + 2

    # 6. Unknown empty object {} raises invalid_schema before flattening and trips cooldown!
    ad_direct = _make_adapter(lambda req: httpx.Response(200, json={}))
    with pytest.raises(MeoZError) as exc_info:
        ad_direct.query("hotstock", params={"type": "wc&renqi", "tradedate": "20261217"})
    assert getattr(exc_info.value, "error_kind", None) == "invalid_schema"

    # 7. All-filtered non-empty rows trip cooldown.
    wc_mode[0] = "all_filtered"
    c_af = sum(1 for c in calls if c["type"] == "wc&renqi")
    fetcher.fetch_hot_stocks(DAY)
    fetcher.fetch_hot_stocks(DAY)
    assert sum(1 for c in calls if c["type"] == "wc&renqi") == c_af + 1


def test_s1_meoz_eval_shared_distinguishes_busy_vs_redis_down(monkeypatch):
    # Fake shared runtime where eval_shared returns 'busy' -> must skip network WITHOUT falling back to local!
    rt = get_redis_runtime()
    rt.redis_url = "redis://fake:6379/0"
    calls = []
    monkeypatch.setattr(Settings, "has_meoz_api_key", lambda self: True)
    monkeypatch.setattr(
        intel_sources,
        "get_meoz_adapter",
        lambda cfg: _make_adapter(lambda req: calls.append(req) or httpx.Response(200, json={"code": 0, "data": []})),
    )
    monkeypatch.setattr(rt, "eval_shared", lambda script, keys, args: ["busy", "1", "100.0"])
    fetcher = intel_sources.MeoZIntelFetcher(Settings(meoz_api_key="test-key-secret"))
    fetcher.fetch_hot_stocks(DAY)
    assert len(calls) == 0

    # Genuine Redis ConnectionError falls back to bounded in-process cooldown (never spams).
    monkeypatch.setattr(rt, "eval_shared", lambda *a, **kw: (_ for _ in ()).throw(ConnectionError("redis down")))
    bad_calls = []
    monkeypatch.setattr(
        intel_sources,
        "get_meoz_adapter",
        lambda cfg: _make_adapter(lambda req: bad_calls.append(req) or httpx.Response(200, text="<html>err</html>")),
    )
    fetcher.fetch_hot_stocks(DAY)
    fetcher.fetch_hot_stocks(DAY)
    # 3 kinds failed once each, second call skipped all 3 via bounded local cooldown!
    assert len(bad_calls) == 3


def test_s1_jiuyan_search_403_isolated_from_home_and_single_probe_json_recovery(monkeypatch):
    now = [20000.0]
    monkeypatch.setattr(kol_forum_base.time, "time", lambda: now[0])
    monkeypatch.setattr(kol_forum_base.time, "sleep", lambda *_: None)
    monkeypatch.setattr(kol_forum_sources.time, "time", lambda: now[0])

    hits = {"search": 0, "home": 0, "tgb": 0}
    search_reply = ["403"]

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if "app.jiuyangongshe.com" in url:
            hits["search"] += 1
            if search_reply[0] == "403":
                return httpx.Response(403, text="forbidden")
            if search_reply[0] == "bad_json":
                return httpx.Response(200, text="<html>not json</html>")
            if search_reply[0] == "empty_ok":
                return httpx.Response(200, json={"data": []})
            return httpx.Response(
                200,
                json={"data": [{"article_id": "a1", "author": "公社", "title": "逻辑", "content": "华胜天成逻辑拆解"}]},
            )
        if "www.jiuyangongshe.com" in url:
            hits["home"] += 1
            return httpx.Response(
                200,
                text='article_id:"abc1",title:"主线复盘观察",nickname:"作者甲",create_time:"2026-12-17 09:00:00",content:"这是一段超过二十个字符的完整盘后复盘逻辑内容说明。"',
            )
        hits["tgb"] += 1
        return httpx.Response(200, json={"dto": []})

    real_client = httpx.Client
    transport = httpx.MockTransport(handler)

    def _patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        kwargs.pop("verify", None)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", _patched_client)

    jy = kol_forum_sources._JIUYAN
    # 1. Search gets 403 -> opens search breaker immediately (30m), subsequent search skips network!
    assert jy.fetch_stock_posts("600410.SH", "华胜天成") == []
    assert hits["search"] == 1
    now[0] += 600.0
    assert jy.fetch_stock_posts("600410.SH", "华胜天成") == []
    assert hits["search"] == 1

    # 2. Home feed STILL succeeds AND does NOT reset search breaker!
    home_posts = jy.fetch_home_feed(limit=5)
    assert len(home_posts) == 1 and hits["home"] == 1
    assert jy.fetch_stock_posts("600410.SH", "华胜天成") == []
    assert hits["search"] == 1

    # 3. After 30m expires, bad JSON probe MUST NOT reset search breaker (doubles cooldown to 60m!).
    now[0] += 1300.0
    search_reply[0] = "bad_json"
    assert jy.fetch_stock_posts("600410.SH", "华胜天成") == []
    assert hits["search"] == 2
    now[0] += 2000.0  # < 3600s -> still cooling!
    assert jy.fetch_stock_posts("600410.SH", "华胜天成") == []
    assert hits["search"] == 2

    # 4. After 60m expires, concurrent callers send ONLY 1 probe; valid empty JSON {"data": []} resets breaker!
    now[0] += 1700.0
    search_reply[0] = "empty_ok"
    gate = threading.Barrier(2)
    orig_handler = handler

    def slow_handler(req: httpx.Request) -> httpx.Response:
        if "app.jiuyangongshe.com" in str(req.url):
            try:
                gate.wait(timeout=0.05)
            except threading.BrokenBarrierError:
                pass
        return orig_handler(req)

    transport_slow = httpx.MockTransport(slow_handler)
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda *a, **kw: real_client(*a, **{k: v for k, v in kw.items() if k != "verify"}, transport=transport_slow),
    )
    t1 = threading.Thread(target=lambda: jy.fetch_stock_posts("600410.SH", "华胜天成"))
    t2 = threading.Thread(target=lambda: jy.fetch_stock_posts("600410.SH", "华胜天成"))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert hits["search"] == 3  # Only 1 probe fired!

    # Now breaker is reset -> next search call executes normally!
    search_reply[0] = "ok"
    posts = jy.fetch_stock_posts("600410.SH", "华胜天成")
    assert len(posts) == 1 and hits["search"] == 4

    # 5. reset_kol_source_breakers() resets search breaker too!
    search_reply[0] = "403"
    assert jy.fetch_stock_posts("600410.SH", "华胜天成") == []
    kol_forum_sources.reset_kol_source_breakers()
    search_reply[0] = "ok"
    assert len(jy.fetch_stock_posts("600410.SH", "华胜天成")) == 1
