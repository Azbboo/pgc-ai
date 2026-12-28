"""Offline compose contract. Set S66A_REDIS_SERVER to run the isolated two-process OOM probe."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
import redis

from app.infra.redis_client import RedisRuntime

ROOT = Path(__file__).resolve().parents[3]
KEY = "pgc:cross_market:latent_pool:2026-12-18"
DAY = "2026-12-18"


def _process(url, phase):
    from app.infra.research_quota import adjust

    sys.path.insert(0, str(ROOT / "services/quant-worker"))
    from worker.ignition_delivery import _RESERVE, TTL

    rt = RedisRuntime(url)
    try:
        prefix = "pgc:ignition:" + phase
        try:
            reserved = rt.eval_shared(_RESERVE, (prefix + ":first", prefix + ":count", prefix + ":pending"),
                                      ("writer", 0, 3, TTL, ""))
        except redis.RedisError:
            reserved = "unavailable"
        return dict(
            pid=os.getpid(), inbox=reserved, lease=bool(rt.acquire_lease("lease:" + phase, 120)),
            quota=rt.consume_quota("quota:" + phase, limit=1, shared=True)[0],
            dual=rt.consume_dual_quota("hour:" + phase, 1, "day:" + phase, 1)[0],
            budget=rt.record_ai_budget_spend(DAY, cost_cny=1.25, total_tokens=30),
            research=adjust(rt, phase, "a", "hold", 1, 1, 1),
            shared=rt.set_json("meta:" + phase, [1], shared=True),
            previous=rt.get_json(KEY),
        )
    finally:
        rt.close()


def _stats(client):
    info = client.info()
    return {
        **{k: info[k] for k in ("used_memory", "used_memory_peak", "used_memory_rss",
                                "mem_not_counted_for_evict", "evicted_keys", "aof_enabled", "maxmemory")},
        "oom": client.info("errorstats").get("errorstat_OOM", {}).get("count", 0),
        "rejected": sum(v["rejected_calls"] for v in client.info("commandstats").values()),
    }


def _verify(url):
    rt = RedisRuntime(url)
    client = rt._sync_client
    assert client.info("server")["redis_version"].startswith("7.")
    report = {}
    assert client.config_get("maxmemory-policy")["maxmemory-policy"] == "noeviction"
    assert rt.set_json(KEY, ["saved"], shared=True, ttl_seconds=1209600)
    assert rt.set_json("session", ["member"], shared=True)
    assert 1209590 <= client.ttl(KEY) <= 1209600

    def pair(phase):
        processes = [subprocess.Popen([sys.executable, __file__, url, phase], stdout=subprocess.PIPE,
                                      text=True, env={**os.environ, "PYTHONPATH": str(ROOT / "services/quant-api")})
                     for _ in range(2)]
        try:
            results = [json.loads(p.communicate(timeout=30)[0]) for p in processes]
            assert all(p.returncode == 0 for p in processes)
            assert results[0]["pid"] != results[1]["pid"]
            assert all(row["previous"] == ["saved"] for row in results)
            report[phase] = results
            return results
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.wait()

    try:
        normal = pair("normal")
        for key in ("lease", "quota", "dual", "inbox"):
            assert sum(r[key] for r in normal) == 1
        assert rt.get_ai_budget_spend(DAY) == (2.5, 60)
        before = report["before"] = _stats(client)
        assert before["maxmemory"] == 256 * 1024**2 and before["aof_enabled"]
        assert before["oom"] == before["rejected"] == before["evicted_keys"] == 0
        existing = {k: client.get(k) for k in client.keys("*")}
        client.config_set("maxmemory", 512 * 1024)
        denied = pair("denied")
        after = report["after"] = _stats(client)
        assert after["oom"] > 0 and after["rejected"] > 0 and not after["evicted_keys"]
        assert all(client.get(k) == v for k, v in existing.items())
        assert all(not r["lease"] and not r["quota"] and not r["shared"] and r["inbox"] == "unavailable"
                   and r["research"] == "unavailable" for r in denied)
        report["budget_shared"] = rt.get_ai_budget_spend(DAY)
        report["dual_shared"] = client.mget("hour:denied", "day:denied")
        report["block_shared_rollout"] = any(r["dual"] or r["budget"] == [1.25, 30] for r in denied)
        client.config_set("maxmemory", 256 * 1024**2)
        assert rt.set_json("recovered", [1], shared=True)
        assert rt.record_ai_budget_spend(DAY, cost_cny=1.25, total_tokens=30) == (3.75, 90)
        report["recovered"] = _stats(client)
        print("S66A_R6", json.dumps(report))
    finally:
        rt.close()


def _local_command():
    compose = (ROOT / "docker-compose.yml").read_text()
    command = json.loads(next(s.split("command:", 1)[1] for s in compose.splitlines()
                              if 'command: ["redis-server"' in s))
    return command


def test_local_noeviction():
    assert _local_command() == ["redis-server", "--appendonly", "yes", "--maxmemory", "256mb",
                               "--maxmemory-policy", "noeviction"]


def test_isolated_redis7_two_process_rejection():
    executable = os.environ.get("S66A_REDIS_SERVER")
    if not executable:
        pytest.skip("S66A_REDIS_SERVER required for the isolated Redis 7 probe")
    command = _local_command()
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        sock = Path(directory) / "redis.sock"
        server = subprocess.Popen([executable, *command[1:], "--port", "0", "--unixsocket", str(sock),
                                   "--dir", directory, "--save", ""], cwd=directory)
        try:
            for _ in range(100):
                if sock.exists():
                    break
                time.sleep(0.02)
            assert sock.exists() and server.poll() is None
            _verify("unix://" + str(sock))
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    print(json.dumps(_process(*sys.argv[1:])))
