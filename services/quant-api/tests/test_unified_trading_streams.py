"""HTTP and token streaming golden scenarios."""
import json

import pytest
from fastapi.testclient import TestClient

from app.storage.duckdb_client import DuckDBClient
from tests.test_unified_trading_intel_agent import _make_user
from tests.test_unified_trading_intel_agent import client as client
from tests.test_unified_trading_intel_agent import isolated_db as isolated_db


def test_golden_10_sse_mission_chat_and_cross_view_endpoints(
    client: TestClient, isolated_db: DuckDBClient, monkeypatch
) -> None:
    """Golden 10: End-to-end HTTP + SSE mission/chat + briefings/atlas-overlays/review-picks/stock-verdict."""
    _, tok_admin = _make_user(isolated_db, "ops_admin", role="admin")
    _, tok_user = _make_user(isolated_db, "live_trader", role="trader")

    # Previously released brief stays readable while the historical request is queued.
    import asyncio
    from datetime import datetime

    from app.domains.market import sessions
    from app.domains.trading_agent.daily_orchestrator import _latest_db_trade_date, run_scheduled_slot

    with monkeypatch.context() as setup:
        original_day = _latest_db_trade_date(isolated_db)
        setup.setattr(sessions,"now_cn",lambda:datetime.fromisoformat(original_day + "T17:30:00+08:00"))
        asyncio.run(run_scheduled_slot(isolated_db, slot_kind="POSTMARKET_1730", trade_date=original_day,
                                       offline_only=True, bypass_lock=True))
    day="2026-12-14"
    isolated_db.execute("""INSERT OR IGNORE INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
        VALUES (?, '600001.SH','样本',10,10,10,10,10,0)""",[day])
    # 1. Admin triggers offline postmarket slot
    r_trig = client.post(
        "/api/v1/admin/ops/agent-trigger",
        headers={"Authorization": f"Bearer {tok_admin}"},
        json={"slot_kind": "POSTMARKET_1730", "offline_only": True,"trade_date":day},
    )
    assert r_trig.status_code == 200
    assert r_trig.json()["kind"]=="REPLAY" and r_trig.json()["status"]=="QUEUED"

    # 2. Briefings latest, atlas-overlays, review-picks all return valid structures
    r_brf = client.get("/api/v1/trading-agent/briefings/latest", headers={"Authorization": f"Bearer {tok_user}"})
    assert r_brf.status_code == 200
    bundle = r_brf.json()
    assert "market_gate" in bundle
    assert len(bundle["briefs"]) >= 1

    r_atlas = client.get("/api/v1/trading-agent/atlas-overlays")
    assert r_atlas.status_code == 200
    assert "tracks" in r_atlas.json()

    r_rev = client.get("/api/v1/trading-agent/review-picks", headers={"Authorization": f"Bearer {tok_user}"})
    assert r_rev.status_code == 200
    assert "items" in r_rev.json()

    # 3. SSE User Research Mission works offline
    r_mis = client.post(
        "/api/v1/trading-agent/missions/stream",
        headers={"Authorization": f"Bearer {tok_user}"},
        json={"query": "算力液冷光模块催化", "style_mode": "short_mainline", "include_web_search": False},
    )
    assert r_mis.status_code == 200
    assert "event: step" in r_mis.text
    assert "event: result" in r_mis.text
    assert "NaN" not in r_mis.text

    # 4. Offline deep consultation cannot fabricate voices, text, or a verdict.
    sym = str(isolated_db.fetchone_dict("SELECT symbol FROM stock_directory LIMIT 1")["symbol"])
    r_chat = client.post(
        "/api/v1/trading-agent/chat/stream",
        headers={"Authorization": f"Bearer {tok_user}"},
        json={"message": "请会诊该股并给出风控红线", "symbol": sym, "deep_consult": True},
    )
    assert r_chat.status_code == 200
    assert "event: status" in r_chat.text
    assert "event: gate" in r_chat.text
    assert "event: degraded" in r_chat.text and "event: done" in r_chat.text
    assert "event: persona_view" not in r_chat.text and "event: debate_view" not in r_chat.text
    assert "event: delta" not in r_chat.text
    result=json.loads(r_chat.text.split("event: done\ndata: ")[1].splitlines()[0])
    assert result["degraded"] and not result["llm_used"] and not result["verdict_card"]
    for forbidden in ("ARB_0","【天时定调】","【主派研判】","【流派分歧】","【风控红线】"):
        assert forbidden not in result["reply"]

    # 4b. Unified chat stock-picking intent emits `event: picks` automatically without locking a single symbol
    r_pick_chat = client.post(
        "/api/v1/trading-agent/chat/stream",
        headers={"Authorization": f"Bearer {tok_user}"},
        json={"message": "帮我从今天催化里选股，筛出算力液冷核心股", "deep_consult": True},
    )
    assert r_pick_chat.status_code == 200
    assert r_pick_chat.text.count("event: picks") == 1
    found = json.loads(r_pick_chat.text.split("event: picks\ndata: ")[1].splitlines()[0])
    assert found["state"] in {"empty", "matched"}
    assert isinstance(found["picks"], list)
    assert bool(found["picks"]) == (found["state"] == "matched")
    assert found["note"]
    assert "event: done" in r_pick_chat.text

    # 5. Stock verdict endpoint returns cleanly without error
    r_sv = client.get(f"/api/v1/trading-agent/stock/{sym}/verdict", headers={"Authorization": f"Bearer {tok_user}"})
    assert r_sv.status_code == 200
    assert "has_verdict" in r_sv.json()


@pytest.mark.asyncio
async def test_golden_11_true_token_level_llm_streaming_parser() -> None:
    """Golden 11: _stream_llm_step yields incremental content deltas live and assembles streamed tool_calls."""
    from app.domains.trading_agent.runtime import _stream_llm_step

    class _FakeStreamResp:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aiter_lines(self):
            frames = [
                'data: {"choices":[{"delta":{"reasoning_content":"先看大盘情绪"}}]}',
                'data: {"choices":[{"delta":{"content":"### 【天时定调】"}}]}',
                'data: {"choices":[{"delta":{"content":"主升期聚焦核心"}}]}',
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"get_stock_full_dossier","arguments":"{\\"symbol\\":"}}]}}]}',
                'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"300502.SZ\\"}"}}]}}]}',
                "data: [DONE]",
            ]
            for f in frames:
                yield f

    class _FakeClient:
        def stream(self, method, url, headers=None, json=None):
            assert json.get("stream") is True
            return _FakeStreamResp()

    events = []
    async for ev in _stream_llm_step(
        _FakeClient(),  # type: ignore[arg-type]
        url="https://example.invalid/v1/chat/completions",
        headers={},
        payload={"model": "test-model", "messages": []},
    ):
        events.append(ev)

    assert events[0] == {"kind": "reasoning_active"}
    assert [e["text"] for e in events if e["kind"] == "delta"] == ["### 【天时定调】", "主升期聚焦核心"]
    complete = events[-1]
    assert complete["kind"] == "step_complete"
    assert complete["content"] == "### 【天时定调】主升期聚焦核心"
    assert len(complete["tool_calls"]) == 1
    assert complete["tool_calls"][0]["function"]["name"] == "get_stock_full_dossier"
    assert json.loads(complete["tool_calls"][0]["function"]["arguments"]) == {"symbol": "300502.SZ"}
