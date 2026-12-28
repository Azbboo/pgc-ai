"""Exercise real adapter flattening, atomic Lua commits, outage fallback and stale threads."""

import json
import threading
import time
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock

import fakeredis
import httpx
import pytest

from app.config import Settings
from app.connectors import intel_sources as intel
from app.connectors import kol_forum_sources as forum
from app.infra.redis_client import RedisRuntime
from tests.test_s66b_source_cooldowns import DAY, _make_adapter


@pytest.mark.parametrize(
    "invalid",
    [
        {"data": [None, "bad"]},
        {"data": {"records": [1, 2]}},
        {"data": {"items": [1]}},
        {"data": {"fields": ["symbol"], "items": [1]}},
        {"data": {"fields": [["symbol"]], "items": [["600001"]]}},
        {"code": "--1", "msg": "private-response"},
        {"code": 1, "msg": "private-response", "data": []},
        "transport",
    ],
)
def test_bad_page_cools_only_one_kind(monkeypatch, invalid, caplog):
    rt = RedisRuntime("")
    hits = Counter()

    def reply(req):
        kind = json.loads(req.content)["params"]["type"]
        hits[kind] += 1
        if kind == "wc&renqi" and invalid == "transport":
            raise httpx.ReadError("private-response")
        return httpx.Response(200, json=invalid if kind == "wc&renqi" else [{"s": "601609"}])

    monkeypatch.setattr(intel, "get_redis_runtime", lambda *_: rt)
    monkeypatch.setattr(intel, "get_meoz_adapter", lambda *_: _make_adapter(reply))
    fetcher = intel.MeoZIntelFetcher(Settings(meoz_api_key="fixture"))
    results, errors = [], []
    for _ in range(2):
        try:
            results.append([r["symbol"] for r in fetcher.fetch_hot_stocks(DAY)])
        except (TypeError, ValueError, httpx.ReadError) as exc:
            errors.append(type(exc).__name__)
    assert hits == {"wc&renqi": 1, "dfcf&guba": 2, "xq&resou": 2}
    assert results == [["601609.SH"]] * 2 and not errors
    assert rt.get_json(intel._hot_keys("wc&renqi", False, DAY.replace("-", ""))[0])["streak"] == 1
    assert "private-response" not in caplog.text
    if invalid == "transport":
        category = "transport"
    elif "code" in invalid:
        category = "biz_rejected"
    elif isinstance(invalid["data"], dict) and invalid["data"].get("fields") == [["symbol"]]:
        category = "invalid_schema"
    else:
        category = "all_filtered"
    assert "kind=" + category in caplog.text


@pytest.mark.parametrize("ok", [True, False])
def test_fractional_redis_receipt_and_expired_probe(ok):
    rt = RedisRuntime("")
    rt._sync_client = fakeredis.FakeRedis(decode_responses=True)
    sk, pk = intel._hot_keys("wc&renqi", False, "20261204")
    base = 1798012345.123421
    intel._commit_hotstock(
        rt,
        sk,
        pk,
        ok=False,
        tok="init",
        exp_upd=0,
        is_probe=False,
        shared=True,
        next_streak=1,
        cooldown_s=900,
        now=base,
    )
    lost = intel._claim_hotstock(rt, sk, pk, base + 901, "lost")
    assert lost[0] == "probe"
    assert intel._claim_hotstock(rt, sk, pk, base + 902, "other")[0] == "busy"
    rt._sync_client.delete(pk)
    owner = intel._claim_hotstock(rt, sk, pk, base + 933, "owner")
    intel._commit_hotstock(rt, sk, pk, ok=True, tok="lost", exp_upd=lost[2], is_probe=True, shared=True)
    assert rt._sync_client.get(pk) == "owner"
    intel._commit_hotstock(
        rt,
        sk,
        pk,
        ok=ok,
        tok="owner",
        exp_upd=owner[2],
        is_probe=True,
        shared=True,
        next_streak=2,
        cooldown_s=1800,
        now=base + 934,
    )
    claim = intel._claim_hotstock(rt, sk, pk, base + 935, "after")
    assert claim[:2] == (("ok", 0) if ok else ("cooling", 2))
    if not ok:
        assert intel._claim_hotstock(rt, sk, pk, base + 2735, "new")[0] == "probe"


def test_failed_shared_commit_has_bounded_process_backoff():
    intel.reset_hotstock_local_cooldowns()
    sk, pk = intel._hot_keys("wc&renqi", False, "20261204")
    rt = SimpleNamespace(
        redis_url="offline",
        is_redis_enabled=True,
        eval_shared=Mock(
            side_effect=[
                ["probe", "1", "10000"],
                ConnectionError(),
                ConnectionError(),
                ConnectionError(),
                ConnectionError(),
            ]
        ),
    )
    now = time.time()
    try:
        claim = intel._claim_hotstock(rt, sk, pk, now, "valid")
        intel._commit_hotstock(
            rt,
            sk,
            pk,
            ok=False,
            tok="valid",
            exp_upd=claim[2],
            is_probe=True,
            shared=True,
            next_streak=2,
            cooldown_s=1800,
            now=now,
        )
        assert intel._claim_hotstock(rt, sk, pk, now + 1, "retry")[:2] == ("cooling", 2)
        assert intel._claim_hotstock(rt, sk, pk, now + 1801, "owner")[0] == "probe"
        assert intel._claim_hotstock(rt, sk, pk, now + 1802, "loser")[0] == "busy"
        rt.eval_shared.side_effect = [
            ["probe", "2", "12000"],
            ConnectionError(),
            ConnectionError(),
            ["probe", "2", "13000"],
            ConnectionError(),
            ConnectionError(),
        ]
        for offset, token, expected in ((1803, "interrupted", "busy"), (1840, "new", "cooling")):
            claim = intel._claim_hotstock(rt, sk, pk, now + offset, token)
            assert claim[0] == "probe"
            intel._commit_hotstock(
                rt,
                sk,
                pk,
                ok=False,
                tok=token,
                exp_upd=claim[2],
                is_probe=True,
                shared=True,
                next_streak=3,
                cooldown_s=3600,
                now=now + offset,
            )
            assert intel._claim_hotstock(rt, sk, pk, now + offset + 1, "late")[0] == expected
    finally:
        intel.reset_hotstock_local_cooldowns()


@pytest.mark.parametrize("kind", ["dfcf&guba", "xq&resou"])
def test_day_specific_cooldown_and_probe(kind):
    old = intel._hot_keys(kind, False, "20261204")
    new = intel._hot_keys(kind, False, "20261207")
    assert old[0] != new[0] and old[1] != new[1]


@pytest.mark.parametrize("reset", [True, False])
def test_jiuyan_reverse_completion_and_reset(monkeypatch, reset):
    adapter = forum.JiuyanPublicAdapter()
    adapter.search_resilience._min_interval = 0
    started, resume = threading.Event(), threading.Event()
    real_client, hits = httpx.Client, Counter()

    def reply(req):
        if req.url.host.startswith("www."):
            hits["home"] += 1
            return httpx.Response(200, text="<html></html>")
        hits["search"] += 1
        if hits["search"] == 1:
            started.set()
            resume.wait(3)
            return httpx.Response(403) if reset else httpx.Response(200, json={"data": []})
        return httpx.Response(200, json={"data": []}) if reset else httpx.Response(403)

    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: real_client(transport=httpx.MockTransport(reply)))

    def search():
        adapter.fetch_stock_posts("002474.SZ", "榕基软件")

    first = threading.Thread(target=search)
    first.start()
    try:
        assert started.wait(2)
        if reset:
            adapter.search_resilience.reset()
        adapter.fetch_home_feed()
        search()
        assert adapter.search_resilience.is_open() is not reset
    finally:
        resume.set()
        first.join(5)
    assert not first.is_alive()
    assert adapter.search_resilience.is_open() is not reset
    search()
    assert hits == {"search": 3 if reset else 2, "home": 1}


def test_recheck_breaker_after_rate_queue(monkeypatch):
    adapter = forum.JiuyanPublicAdapter()
    breaker = adapter.search_resilience
    entered, release = threading.Event(), threading.Event()
    real_client, hits = httpx.Client, []

    def wait():
        if not entered.is_set():
            entered.set()
            release.wait(3)

    def reply(req):
        hits.append(req.url.host)
        return httpx.Response(403)

    monkeypatch.setattr(breaker, "wait_rate_slot", wait)
    monkeypatch.setattr(httpx, "Client", lambda *a, **kw: real_client(transport=httpx.MockTransport(reply)))
    args = ("002474.SZ", "榕基软件")
    first = threading.Thread(target=adapter.fetch_stock_posts, args=args)
    first.start()
    try:
        assert entered.wait(2)
        adapter.fetch_stock_posts(*args)
    finally:
        release.set()
        first.join(5)
    assert len(hits) == 1 and breaker.is_open()


def test_rejected_redis_commit_cannot_log_recovery(monkeypatch, caplog):
    rt = RedisRuntime("")
    rt.redis_url = "offline"
    monkeypatch.setattr(rt, "eval_shared", Mock(side_effect=[["probe", "1", "10000"], 0]))
    monkeypatch.setattr(intel, "get_redis_runtime", lambda *_: rt)
    monkeypatch.setattr(
        intel, "get_meoz_adapter", lambda *_: _make_adapter(lambda req: httpx.Response(200, json=[]))
    )
    caplog.set_level("INFO", logger=intel.logger.name)
    intel.MeoZIntelFetcher(Settings(meoz_api_key="fixture")).fetch_hot_stocks(DAY, historical=True)
    assert rt.eval_shared.call_count == 2
    assert "recovered" not in caplog.text
