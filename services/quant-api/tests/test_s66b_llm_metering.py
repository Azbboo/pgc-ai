"""S66B L1 red-to-green tests: accurate monotonic LLM latency & terminal 403/timeout/429/200 metering."""

from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.admin.ai_usage_service import get_ai_usage_dashboard
from app.domains.copilot import llm_gateway
from app.domains.market import sessions
from app.domains.trading_agent import (
    daily_orchestrator as daily,
)
from app.domains.trading_agent import (
    funnel_synthesis as synthesis,
)
from app.storage.duckdb_client import DuckDBClient
from tests.test_agent_market_resonance import DAY, GATE, LEADER, item, market

CHAIN = [
    ("https://primary.invalid/v1", "primary-model", "sk-secret-primary-key"),
    ("https://backup.invalid/v1", "backup-model", "sk-secret-backup-key"),
]


@pytest.fixture
def l1_env(monkeypatch):
    db = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    market(db)
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 12, 4, 9, 26, tzinfo=sessions.CN))
    monkeypatch.setattr(daily, "ensure_intel_baseline_if_empty", Mock())
    monkeypatch.setattr(daily, "get_current_market_gate", lambda _, trade_date: dict(GATE, trade_date=trade_date))
    monkeypatch.setattr(daily, "evaluate_auction_verdicts", lambda *a, **kw: dict(recorded=True, confirmed=[], aborted=[], source="frozen_0925_matrix"))
    monkeypatch.setattr(daily, "get_hotmoney_panoramic_review", lambda *a, **kw: {})
    monkeypatch.setattr(daily, "_build_dual_engine_sector_spotlight", lambda *_: {})
    monkeypatch.setattr(daily, "enrich_postmarket_memories_with_llm", AsyncMock(return_value={}))
    monkeypatch.setattr(daily.slot_effects, "current_close", lambda *_: False)
    monkeypatch.setattr(daily.slot_effects, "during_session", lambda *_: False)
    monkeypatch.setattr(synthesis, "resolve_llm_route_chain", lambda *a, **kw: CHAIN)
    monkeypatch.setattr(synthesis, "should_degrade_llm_for_budget", lambda *a, **kw: (False, ""))
    yield db
    db.close()


_REAL_ASYNC_CLIENT = httpx.AsyncClient


def _patch_http(monkeypatch, handler):
    transport = httpx.MockTransport(handler)

    def _client(*args, **kwargs):
        kwargs["transport"] = transport
        kwargs.pop("verify", None)
        return _REAL_ASYNC_CLIENT(*args, **kwargs)

    monkeypatch.setattr(llm_gateway.httpx, "AsyncClient", _client)


def _patch_perf_counter(monkeypatch, step_s: float):
    now = [100.0]

    def fake_pc():
        now[0] += step_s
        return now[0]

    monkeypatch.setattr(synthesis, "time", SimpleNamespace(perf_counter=fake_pc), raising=False)


@pytest.mark.asyncio
async def test_l1_terminal_403_vs_primary_403_fallback_timeout_vs_429(l1_env, monkeypatch):
    db = l1_env

    # 1. Both primary and backup return HTTP 403 -> terminal status=ERROR, engine_mode="量化规则视图·403", 0 tokens/cost/credits, real latency_ms!
    _patch_http(monkeypatch, lambda req: httpx.Response(403, json={"error": {"message": "forbidden sk-secret-primary-key"}}))
    _patch_perf_counter(monkeypatch, 0.35)
    await daily.run_scheduled_slot(db, slot_kind="AUCTION_0926", trade_date=DAY, bypass_lock=True)

    rows = db.fetchall_dicts("SELECT * FROM ai_usage_events ORDER BY created_at")
    assert len(rows) == 1
    r = rows[0]
    assert r["status"] == "ERROR"
    assert r["engine_mode"] == "量化规则视图·403"
    assert r["user_id"] is None
    assert r["prompt_tokens"] == 0 and r["completion_tokens"] == 0 and r["total_tokens"] == 0
    assert r["credits_charged"] == 0 and r["est_cost_cny"] == 0.0
    assert r["latency_ms"] == 350
    assert "sk-secret" not in str(r)

    summary = get_ai_usage_dashboard(db, days=7)
    assert summary["error_calls"] == 1 and summary["ok_calls"] == 0 and summary["avg_latency_ms"] == 350.0

    # 2. Primary returns 403, backup times out -> MUST record as 超时 (NOT 403!).
    db.execute("DELETE FROM ai_usage_events")

    def _403_then_timeout(req: httpx.Request):
        if "primary.invalid" in str(req.url):
            return httpx.Response(403, text="forbidden")
        raise httpx.ReadTimeout("timed out")

    _patch_http(monkeypatch, _403_then_timeout)
    _patch_perf_counter(monkeypatch, 1.2)
    await daily.run_scheduled_slot(db, slot_kind="AUCTION_0926", trade_date=DAY, bypass_lock=True)

    rows = db.fetchall_dicts("SELECT * FROM ai_usage_events")
    assert len(rows) == 1
    assert rows[0]["status"] == "ERROR"
    assert rows[0]["engine_mode"] == "量化规则视图·超时"
    assert rows[0]["latency_ms"] == 1200
    assert rows[0]["prompt_tokens"] == 0 and rows[0]["est_cost_cny"] == 0.0

    # 3. External 429 -> status="RATE_LIMITED", 0 tokens/cost/credits.
    db.execute("DELETE FROM ai_usage_events")
    _patch_http(monkeypatch, lambda req: httpx.Response(429, text="rate limited"))
    _patch_perf_counter(monkeypatch, 0.25)
    await daily.run_scheduled_slot(db, slot_kind="AUCTION_0926", trade_date=DAY, bypass_lock=True)

    rows = db.fetchall_dicts("SELECT * FROM ai_usage_events")
    assert len(rows) == 1
    assert rows[0]["status"] == "RATE_LIMITED"
    assert rows[0]["prompt_tokens"] == 0 and rows[0]["credits_charged"] == 0 and rows[0]["est_cost_cny"] == 0.0
    assert get_ai_usage_dashboard(db, days=7)["rate_limited_calls"] == 1


@pytest.mark.asyncio
async def test_l1_failover_ok_and_200_rejected_body_and_zero_call_paths(l1_env, monkeypatch):
    db = l1_env

    # 1. Primary 403 -> backup 200 OK -> single OK row billed to backup-model with full chain latency!
    def _403_then_ok(req: httpx.Request):
        if "primary.invalid" in str(req.url):
            return httpx.Response(403, text="forbidden")
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"brief_title": "竞价观察", "market_thesis": "备援成功判断"})}}],
                "usage": {"prompt_tokens": 110, "completion_tokens": 40},
            },
        )

    _patch_http(monkeypatch, _403_then_ok)
    _patch_perf_counter(monkeypatch, 0.8)
    await daily.run_scheduled_slot(db, slot_kind="AUCTION_0926", trade_date=DAY, bypass_lock=True)
    rows = db.fetchall_dicts("SELECT * FROM ai_usage_events")
    assert len(rows) == 1
    assert rows[0]["status"] == "OK" and rows[0]["model_name"] == "backup-model"
    assert rows[0]["prompt_tokens"] == 110 and rows[0]["completion_tokens"] == 40
    assert rows[0]["latency_ms"] == 800

    # 2. HTTP 200 with real provider usage but unparseable/rejected body -> falls back to ENGINE_B, STILL preserves 1 OK usage row!
    db.execute("DELETE FROM ai_usage_events")
    _patch_http(
        monkeypatch,
        lambda req: httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": "not json at all"}}],
                "usage": {"prompt_tokens": 88, "completion_tokens": 44},
            },
        ),
    )
    _patch_perf_counter(monkeypatch, 0.4)
    res = await daily.run_scheduled_slot(db, slot_kind="AUCTION_0926", trade_date=DAY, bypass_lock=True)
    assert res["brief_id"]
    rows = db.fetchall_dicts("SELECT * FROM ai_usage_events")
    assert len(rows) == 1
    assert rows[0]["status"] == "OK" and rows[0]["prompt_tokens"] == 88 and rows[0]["completion_tokens"] == 44

    # 3. Zero-external-call paths (offline, no key, budget stop, POSTMARKET_1525) write 0 usage rows!
    db.execute("DELETE FROM ai_usage_events")
    await daily.run_scheduled_slot(db, slot_kind="AUCTION_0926", trade_date=DAY, offline_only=True, bypass_lock=True)
    await daily.run_scheduled_slot(db, slot_kind="POSTMARKET_1525", trade_date=DAY, bypass_lock=True)
    monkeypatch.setattr(synthesis, "should_degrade_llm_for_budget", lambda *a, **kw: (True, "budget"))
    await daily.run_scheduled_slot(db, slot_kind="AUCTION_0926", trade_date=DAY, bypass_lock=True)
    assert db.fetch_scalar("SELECT COUNT(*) FROM ai_usage_events") == 0


@pytest.mark.asyncio
async def test_l1_postmarket_403_metered_even_when_pick_persist_fails(l1_env, monkeypatch):
    db = l1_env
    monkeypatch.setattr(sessions, "now_cn", lambda: datetime(2026, 12, 4, 17, 30, tzinfo=sessions.CN))
    event = item(symbols=[LEADER])
    monkeypatch.setattr(daily, "collect_multilayer_intel", AsyncMock(return_value=([event], {"materiality_passed": 1})))
    _patch_http(monkeypatch, lambda req: httpx.Response(403, text="denied"))
    _patch_perf_counter(monkeypatch, 0.5)

    # Simulate DB failure during pick persistence AFTER LLM call finishes -> LLM 403 must still be metered once!
    orig_execmany = db.executemany

    def fail_picks(sql, params):
        if "INTO intel_agent_picks" in sql:
            raise RuntimeError("disk_full")
        return orig_execmany(sql, params)

    monkeypatch.setattr(db, "executemany", fail_picks)
    with pytest.raises(RuntimeError, match="disk_full"):
        await daily.run_scheduled_slot(db, slot_kind="POSTMARKET_1730", trade_date=DAY, bypass_lock=True)

    rows = db.fetchall_dicts("SELECT * FROM ai_usage_events")
    assert len(rows) == 1
    assert rows[0]["status"] == "ERROR" and rows[0]["engine_mode"] == "量化规则视图·403"
    assert rows[0]["latency_ms"] == 500
    assert llm_gateway.pop_last_llm_usage() == (0, 0)
