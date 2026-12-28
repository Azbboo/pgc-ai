"""Provider totals, typed hot-list rows and six-hour protection across outages."""

import json
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock

import fakeredis
import httpx
import pytest

from app.config import Settings
from app.connectors import intel_sources as intel
from app.domains.trading_agent import daily_orchestrator as daily
from app.domains.trading_agent import funnel_synthesis as synthesis
from app.infra.redis_client import RedisRuntime
from tests.test_s66b_llm_metering import CHAIN, DAY, _patch_http
from tests.test_s66b_llm_metering import l1_env as l1_env
from tests.test_s66b_source_cooldowns import _make_adapter


@pytest.mark.parametrize(
    "gemini,split,backup",
    [
        (False, False, False),
        (False, False, True),
        (True, False, True),
        (False, True, True),
        (True, True, False),
    ],
)
async def test_real_total_survives_rejected_body(l1_env, monkeypatch, gemini, split, backup):
    calls = []
    usage = {"totalTokenCount" if gemini else "total_tokens": 52}
    if split:
        usage["promptTokenCount" if gemini else "prompt_tokens"] = 44

    def reply(req):
        calls.append(1)
        if len(calls) > 1:
            return httpx.Response(403)
        return httpx.Response(
            200,
            json={
                "usageMetadata" if gemini else "usage": usage,
                "choices": [{"finish_reason": "content_filter", "message": {"content": ""}}],
            },
        )

    monkeypatch.setattr(synthesis, "resolve_llm_route_chain", lambda *a, **kw: CHAIN if backup else CHAIN[:1])
    _patch_http(monkeypatch, reply)
    await daily.run_scheduled_slot(l1_env, slot_kind="AUCTION_0926", trade_date=DAY, bypass_lock=True)
    events = l1_env.fetchall_dicts("SELECT * FROM ai_usage_events")
    assert len(events) == 1 and len(calls) == 1 + int(backup)
    row = events[0]
    assert (row["total_tokens"], row["model_name"], row["status"]) == (52, "primary-model", "OK")
    assert (row["prompt_tokens"], row["completion_tokens"]) == ((44, 8) if split else (0, 0))
    assert row["credits_charged"] == 0 and row["user_id"] is None
    assert (row["est_cost_cny"] > 0) == split


@pytest.mark.parametrize(
    "bad",
    [
        [{"symbol": ["600001"]}],
        [{"symbol": "600001.bad"}],
        {"fields": ["symbol"], "items": [[{"id": "600001"}]]},
        {"fields": ["symbol", "name"], "items": [["600001"]]},
        [{"symbol": "600001", "rank": 10**400}],
        [{"symbol": "600001", "name": ["bad"]}],
        [{"symbol": "600001", "value": {"score": 4}}],
    ],
)
def test_validate_before_clearing_probe(monkeypatch, bad):
    rt = RedisRuntime("")
    hits = Counter()
    clock = SimpleNamespace(time=lambda: 1000.0)

    def reply(req):
        kind = json.loads(req.content)["params"]["type"]
        hits[kind] += 1
        data = bad if kind == "wc&renqi" else [{"s": "601609"}]
        if kind == "wc&renqi" and hits[kind] == 1:
            data = [{"invalid": True}]
        return httpx.Response(200, json={"data": data})

    monkeypatch.setattr(intel, "time", clock)
    monkeypatch.setattr(intel, "get_redis_runtime", lambda *_: rt)
    monkeypatch.setattr(intel, "get_meoz_adapter", lambda *_: _make_adapter(reply))
    fetcher = intel.MeoZIntelFetcher(Settings(meoz_api_key="fixture"))
    records = []
    for now in (1000.0, 1901.0, 1902.0):
        clock.time = lambda now=now: now
        try:
            records.append([r["symbol"] for r in fetcher.fetch_hot_stocks(DAY)])
        except OverflowError:
            records.append([])
    assert records == [["601609.SH"]] * 3 and hits == {"wc&renqi": 2, "dfcf&guba": 3, "xq&resou": 3}
    assert intel._claim_hotstock(
        rt, *intel._hot_keys("wc&renqi", False, DAY.replace("-", "")), 1903, "after"
    )[:2] == ("cooling", 2)


@pytest.mark.parametrize("outage_first", [True, False])
def test_403_deadline_survives_both_switches(monkeypatch, outage_first):
    intel.reset_hotstock_local_cooldowns()
    rt = RedisRuntime("")
    rt.redis_url = "offline"
    redis = fakeredis.FakeRedis(decode_responses=True)
    offline = Mock()
    offline.get.side_effect = offline.setex.side_effect = offline.eval.side_effect = ConnectionError
    hits = []

    def reply(req):
        hits.append(1)
        return httpx.Response(403)

    monkeypatch.setattr(intel, "get_redis_runtime", lambda *_: rt)
    monkeypatch.setattr(intel, "get_meoz_adapter", lambda *_: _make_adapter(reply))
    fetcher = intel.MeoZIntelFetcher(Settings(meoz_api_key="fixture"))
    clock = SimpleNamespace()
    monkeypatch.setattr(intel, "time", clock)
    try:
        for delta, outage in [
            (0, outage_first),
            (1, outage_first),
            (120, not outage_first),
            (130, False),
            (21599, True),
        ]:
            clock.time = lambda delta=delta: 1800000000.0 + delta
            rt._sync_client = offline if outage else redis
            fetcher.fetch_hot_stocks(DAY)
            assert len(hits) == 1
            if delta == 130:
                key = intel._cap_block_key("hotstock")
                assert 0 < redis.ttl(key) <= (21480 if outage_first else 21600)
                assert json.loads(redis.get(key)).get("until_ms") == 1800021600000
        clock.time = lambda: 1800021601.0
        rt._sync_client = offline
        fetcher.fetch_hot_stocks(DAY)
        assert len(hits) == 2
    finally:
        intel.reset_hotstock_local_cooldowns()
