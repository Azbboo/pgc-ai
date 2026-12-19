"""Local model transport and owner-only read fixtures for advisor contract tests."""

import json
from unittest.mock import Mock

import httpx

from app.domains.copilot import llm_gateway as gateway
from app.domains.trading_agent import runtime
from app.domains.trading_agent import tool_readers_private as private
from tests.test_agent_market_resonance import DAY, LEADER
from tests.test_research_jobs import OWNER, STOCK

ROUTES = [("https://unit.invalid", name, "fixture") for name in ("main", "spare")]
BODY = "折价没有修复，等到下一次放量才能确认。" * 3
GATE = dict(
    trade_date=DAY, emotion_stage="主升", index_regime="震荡", position_cap_pct=20, allow_new_buy=True
)
USAGE = {"prompt_tokens": 31, "completion_tokens": 17, "total_tokens": 48}


def response(*parts, finish="stop"):
    frames = [{"choices": [{"delta": p}]} for p in parts] + [
        {"choices": [{"delta": {}, "finish_reason": finish}]},
        {"choices": [], "usage": USAGE},
    ]
    return httpx.Response(
        200, text="".join("data: " + json.dumps(f) + "\n\n" for f in frames) + "data: [DONE]\n\n"
    )


def setup(monkeypatch, callback, *, gate=GATE, allowed=True, chain=ROUTES):
    requests = []
    client = httpx.AsyncClient

    async def upstream(req):
        body = json.loads(req.content)
        requests.append(body)
        return await callback(body)

    def wrapped(**options):
        return client(transport=httpx.MockTransport(upstream), timeout=options["timeout"])

    monkeypatch.setattr(httpx, "AsyncClient", wrapped)
    monkeypatch.setattr(runtime, "resolve_llm_route_chain", lambda *a, **kw: chain)
    monkeypatch.setattr(runtime, "get_current_market_gate", lambda *a, **kw: gate.copy())
    monkeypatch.setattr(runtime, "_latest_db_trade_date", lambda *_: DAY)
    for module in (gateway, runtime):
        monkeypatch.setattr(module, "is_current_request_llm_allowed", lambda: allowed)
    meter = Mock()
    monkeypatch.setattr(runtime, "finalize_ai_usage", meter)
    return requests, meter


async def ask(db, question="压力位在哪", **options):
    events = []
    async for frame in runtime.stream_trading_advisor_chat(db, user_id=OWNER, message=question, **options):
        name, data = frame.strip().split("\ndata: ", 1)
        events.append((name.removeprefix("event: "), json.loads(data)))
    return events, dict(events)["done"]


def owner_sources(monkeypatch):
    def rows(owner, **kw):
        return [dict(symbol=STOCK, **kw)] if owner == OWNER else []

    def notebook(_, owner, *, include_shared):
        assert not include_shared
        return {"notes": rows(owner, title="个人研究")}

    def rules(_, owner, market, *, enabled_only):
        assert enabled_only
        return rows(owner, threshold=10)

    journal = Mock(
        side_effect=lambda _, owner, account: dict(
            positions=rows(owner, cost=500, quantity=50, unrealized=10)
        )
    )
    monkeypatch.setattr(private.personal_trades, "load_journal", journal)
    monkeypatch.setattr(
        private.today_desk_sources, "collect", lambda _, owner: {STOCK: {"stop": 8}} if owner == OWNER else {}
    )
    monkeypatch.setattr(private.quota_order, "rules", rules)
    monkeypatch.setattr(private.research_notes, "notebook", notebook)
    monkeypatch.setattr(
        private.memory_facade, "relevant", lambda _, owner, syms: rows(owner, content="个人记录")
    )
    return journal


def suspension_sample(db):
    from app.domains.market.sessions import recent_sessions

    days = recent_sessions(DAY, 69)
    values = []
    prev = 10.1234
    for i, day in enumerate(days):
        px = 10.1234 + abs(i % 12 - 6) * 0.25
        vol = 0 if i == 64 else 100
        values.append((day, LEADER, px, px + 0.121, px - 0.122, px, prev, vol))
        if vol:
            prev = px
    db.executemany(
        """INSERT INTO screener_daily_snapshot
        (trade_date,symbol,name,open,high,low,close,prev_close,vol,pct_chg,amount_yi)
        VALUES (?,?,'样本',?,?,?,?,?,?,0,5)""",
        values,
    )
    return days
