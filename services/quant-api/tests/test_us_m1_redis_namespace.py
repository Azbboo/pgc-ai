"""M1 Tests: US Redis Namespace (pgc:us:*), Single-Flight Routing, Ring Buffer & Multi-Channel Pub/Sub."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest
import redis

from app.infra.redis_client import (
    US_ALERT_CHANNEL,
    US_ALL_CHANNELS,
    US_FLOW_CHANNEL,
    US_TICK_CHANNEL,
    RedisRuntime,
    us_chain_key,
    us_flow_recent_key,
    us_quote_key,
    us_sf_key,
    us_structure_key,
)


def test_us_redis_key_builders_and_sf_namespace_routing() -> None:
    assert us_quote_key(" nvda ") == "pgc:us:quote:NVDA"
    assert us_chain_key("spy", "2026-12-18") == "pgc:us:chain:SPY:2026-12-18"
    assert us_structure_key("qqq") == "pgc:us:structure:QQQ"
    assert us_flow_recent_key() == "pgc:us:flow:recent"
    assert us_sf_key("pgc:us:chain:NVDA:2026-12-18") == "pgc:us:sf:chain:NVDA:2026-12-18"
    assert us_sf_key("pgc:us:sf:quote:NVDA") == "pgc:us:sf:quote:NVDA"

    assert RedisRuntime.resolve_sf_lock_key("pgc:us:quote:SPY") == "pgc:us:sf:quote:SPY"
    assert RedisRuntime.resolve_sf_lock_key("kline:meoz:600519.SH:day:120") == "sf:lock:kline:meoz:600519.SH:day:120"


def test_us_single_flight_and_capped_json_list_in_memory() -> None:
    rt = RedisRuntime("")
    calls = 0
    lock = threading.Lock()

    def loader() -> dict[str, float]:
        nonlocal calls
        time.sleep(0.05)
        with lock:
            calls += 1
        return {"spot": 143.8}

    results: list[dict[str, float]] = []

    def worker() -> None:
        results.append(rt.single_flight(us_quote_key("NVDA"), loader, ttl_seconds=30.0))

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert calls == 1
    assert len(results) == 6
    assert all(r == {"spot": 143.8} for r in results)

    # delete_key clears cached entry
    rt.delete_key(us_quote_key("NVDA"))
    assert rt.get_json(us_quote_key("NVDA")) is None

    # Bounded flow list
    flow_key = us_flow_recent_key()
    for i in range(5):
        rt.append_capped_json(flow_key, {"id": i}, max_items=3, ttl_seconds=60.0)
    items = rt.get_json_list(flow_key)
    assert items == [{"id": 4}, {"id": 3}, {"id": 2}]
    assert rt.get_json_list(flow_key, limit=2) == [{"id": 4}, {"id": 3}]


def test_us_subscribe_multi_fanout_and_cleanup() -> None:
    rt = RedisRuntime("")
    received: list[tuple[str, dict]] = []

    async def _run() -> None:
        async def _consumer() -> None:
            async for ch, payload in rt.subscribe_multi(US_ALL_CHANNELS):
                received.append((ch, payload))
                if len(received) == 3:
                    break

        task = asyncio.create_task(_consumer())
        await asyncio.sleep(0.02)
        d1 = rt.publish_event({"symbol": "NVDA"}, channel=US_TICK_CHANNEL)
        d2 = rt.publish_event({"premium": 250000}, channel=US_FLOW_CHANNEL)
        d3 = rt.publish_event({"rule_id": "r1"}, channel=US_ALERT_CHANNEL)
        assert (d1, d2, d3) == (1, 1, 1)
        await asyncio.wait_for(task, timeout=2.0)

    asyncio.run(_run())
    assert received == [
        (US_TICK_CHANNEL, {"symbol": "NVDA"}),
        (US_FLOW_CHANNEL, {"premium": 250000}),
        (US_ALERT_CHANNEL, {"rule_id": "r1"}),
    ]
    assert all(len(subs) == 0 for subs in rt._local_multi_subs.values())


def test_single_flight_redis_mode_propagates_loader_exception_and_falls_back_on_redis_error() -> None:
    class _FakeSyncRedis:
        def __init__(self, *, fail_on_set: bool = False) -> None:
            self.store: dict[str, str] = {}
            self.fail_on_set = fail_on_set
            self.deleted_keys: list[str] = []

        def get(self, key: str):
            return self.store.get(key)

        def set(self, key: str, value: str, *, nx: bool = False, px: int | None = None) -> bool:
            if self.fail_on_set:
                raise redis.ConnectionError("redis down")
            if nx and key in self.store:
                return False
            self.store[key] = value
            return True

        def setex(self, key: str, _ttl: int, value: str) -> bool:
            self.store[key] = value
            return True

        def delete(self, key: str) -> int:
            self.deleted_keys.append(key)
            self.store.pop(key, None)
            return 1

    # 1. Loader exception must propagate cleanly with call_count == 1 and lock released
    rt_err = RedisRuntime("")
    fake_client = _FakeSyncRedis()
    rt_err._sync_client = fake_client  # type: ignore[assignment]
    calls = 0

    def failing_loader():
        nonlocal calls
        calls += 1
        raise ValueError("upstream boom")

    with pytest.raises(ValueError, match="upstream boom"):
        rt_err.single_flight(us_quote_key("NVDA"), failing_loader, ttl_seconds=30.0)

    assert calls == 1
    assert fake_client.deleted_keys == ["pgc:us:sf:quote:NVDA"]

    # 2. RedisError on lock acquisition still falls back cleanly to local loader once
    rt_fb = RedisRuntime("")
    rt_fb._sync_client = _FakeSyncRedis(fail_on_set=True)  # type: ignore[assignment]
    fb_calls = 0

    def ok_loader() -> dict[str, float]:
        nonlocal fb_calls
        fb_calls += 1
        return {"spot": 150.0}

    assert rt_fb.single_flight(us_quote_key("SPY"), ok_loader, ttl_seconds=30.0) == {"spot": 150.0}
    assert fb_calls == 1
