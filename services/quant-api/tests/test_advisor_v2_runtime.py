"""End-to-end local contracts. No remote model, account or search credential required."""

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

import app.domains.trading_agent.advisor_v2_actions as drafts
import app.domains.trading_agent.advisor_v2_prompts as prompts
import app.domains.trading_agent.advisor_v2_stream as stream
import app.domains.trading_agent.tool_readers_structure as shape
from app.domains.copilot import llm_gateway as gateway
from app.domains.trading_agent import runtime
from tests.advisor_v2_support import (
    BODY,
    GATE,
    ROUTES,
    USAGE,
    ask,
    response,
    settle_answer,
    setup,
    suspension_sample,
)
from tests.test_agent_market_resonance import DAY, LEADER
from tests.test_research_jobs import STOCK
from tests.test_research_jobs import desk as desk


@pytest.mark.asyncio
async def test_primary_failure_long_reasoning_and_length_retain_real_usage(desk, monkeypatch):
    assert gateway.llm_timeout().as_dict() == dict(connect=10, read=60, write=15, pool=10)
    assert gateway.llm_timeout(4).connect == gateway.llm_timeout(4).read == 4
    assert gateway.llm_timeout(80).connect == 10 and gateway.ADVISOR_TOTAL_BUDGET_S == 120

    async def callback(body):
        if body["model"] == "main":
            return httpx.Response(503)
        await asyncio.sleep(0.03)
        if not body.get("stream"):
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": BODY}, "finish_reason": "length"}], "usage": USAGE},
            )
        return response(
            {"reasoning_content": "先看结构"}, {"reasoning": "量" * 2500}, {"content": BODY}, finish="length"
        )

    monkeypatch.setattr(stream, "HEARTBEAT_INTERVAL_S", 0.005)
    requests, meter = setup(monkeypatch, callback)
    events, done = await ask(desk[0], lens="trend_chan")
    assert [r["model"] for r in requests] == ["main", "spare"]
    assert dict(events)["heartbeat"]["elapsed_ms"] > 0
    thought = "".join(d["text"] for k, d in events if k == "thought")
    assert len(thought) == 2400 and thought.startswith("先看结构量") and done["thought"] == thought
    assert done["truncated"] and done["reply"] == BODY + gateway.LENGTH_NOTE
    assert not done["debate_views"] and done["verdict_card"] is None
    assert meter.call_args.kwargs["completion_tokens"] == 17 and meter.call_args.kwargs["llm_used"]
    options = dict(base_url=ROUTES[1][0], model="spare", api_key="fixture", messages=[])
    usage = {}
    text, p, c = await gateway.call_openai_chat_metered(**options, usage_out=usage)
    assert (text, p, c) == (done["reply"], 31, 17) and usage["truncated"]
    pieces = []
    streamed = [
        p
        async for p in gateway.stream_openai_chat_metered(
            **options, usage_out=usage, on_reasoning=pieces.append
        )
    ]
    assert "".join(streamed) == text and len(pieces) == 2 and usage["truncated"] and usage["used_llm"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure,code,calls",
    [
        ("timeout", "timeout", 2),
        ("budget", "quota_budget", 0),
        ("key", "no_api_key", 0),
        ("empty", "provider_error", 1),
        ("invalid", "provider_error", 1),
        ("short", "truncated_empty", 1),
        ("partial", "provider_error", 1),
        ("overrun", "timeout", 1),
    ],
)
async def test_no_dirty_failover_or_debit(desk, monkeypatch, failure, code, calls):
    async def callback(_):
        if failure == "timeout":
            raise httpx.ReadTimeout("fixture")
        if failure == "overrun":
            await asyncio.sleep(5)
        if failure == "short":
            return response({"content": "不完整"}, finish="length")
        return httpx.Response(
            200,
            text={
                "empty": "",
                "invalid": "data: {\n",
                "partial": 'data: {"choices":[{"delta":{"content":"片段"}}]}\n',
            }[failure],
        )

    if failure == "overrun":
        monkeypatch.setattr(runtime, "ADVISOR_TOTAL_BUDGET_S", 0.35)
    requests, meter = setup(
        monkeypatch, callback, allowed=failure != "budget", chain=[] if failure == "key" else ROUTES
    )
    events, done = await ask(desk[0])
    failure_event = dict(events)["degraded"]
    assert len(requests) == calls and failure_event["reason_code"] == code
    assert failure_event["facts_snapshot"]["trade_date"] == DAY
    assert done["degraded"] and done["engine_mode"] == "服务降级" and not done["llm_used"]
    assert done["reply"] == failure_event["reason_cn"] and "天时定调" not in done["reply"]
    assert not meter.call_args.kwargs["llm_used"] and meter.call_args.kwargs["prompt_tokens"] == 0


@pytest.mark.asyncio
async def test_parallel_debate_and_fenced_judge(desk, monkeypatch):
    both = asyncio.Event()
    arguments = []

    async def callback(body):
        prompt = body["messages"][0]["content"]
        if not body.get("stream"):
            arguments.append("多头观点" if "主攻多头派" in prompt else "空头观点")
            viewpoint = arguments[-1]
            if len(arguments) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 1)
            return httpx.Response(
                200, json={"choices": [{"message": {"content": viewpoint}}], "usage": USAGE}
            )
        card = json.dumps({"verdict_card": {"stance": "偏多关注", "trigger": "放量"}})
        suffix = drafts.FENCE + "advisor_cards\n" + card + "\n" + drafts.FENCE
        return response({"content": "遵守否决" + suffix[:2]}, {"content": suffix[2:]})

    requests, meter = setup(monkeypatch, callback, gate={**GATE, "hard_vetoes": ["触发红线"]})
    events, done = await ask(desk[0], deep_consult=True)
    assert len(requests) == 3 and meter.call_args.kwargs["completion_tokens"] == 51
    for req in requests:
        messages = req["messages"]
        assert [i for i, m in enumerate(messages) if m["role"] == "system"] == [0]
        assert messages[-1]["role"] == "user" and "压力位在哪" in messages[-1]["content"]
        assert ("advisor_cards" in messages[0]["content"]) == bool(req.get("stream"))
    assert sorted(arguments) == ["多头观点", "空头观点"]
    judge = str(requests[-1]["messages"])
    assert all(word in judge for word in ("实战主裁", *arguments))
    assert {d["role"] for k, d in events if k == "debate_view" and d["source"] == "llm"} == {"bull", "bear"}
    assert [k for k, _ in events].index("debate_view") < [k for k, _ in events].index("delta")
    assert done["verdict_card"]["stance"] == "明确回避" and not done["allow_new_buy"]
    assert "".join(d["text"] for k, d in events if k == "delta") == done["reply"] == "遵守否决"


@pytest.mark.asyncio
async def test_failed_debate_does_not_invent_views(desk, monkeypatch):
    requests, meter = setup(monkeypatch, AsyncMock(return_value=httpx.Response(502)))
    events, done = await ask(desk[0], deep_consult=True)
    assert len(requests) == 4 and done["degraded"] and "debate_view" not in dict(events)
    assert not meter.call_args.kwargs["llm_used"]


def test_intents_and_lenses():
    for text, intent in (
        ("量能呢", "short_followup"),
        ("全面诊股", "stock_diagnosis"),
        ("选股", "market_or_picking"),
    ):
        assert prompts.classify_intent(text) == intent
        for lens, hint in prompts.LENSES.items():
            system = prompts.build_messages(text, lens, intent, [], GATE, {}, [], "", {}, [])[0]["content"]
            assert hint in system and "天时定调" not in system and "禁止输出‘仅供参考’" in system
            assert prompts.INTENTS[intent] in system
    assert len(prompts.LENSES) == 4


@pytest.mark.parametrize("tag", ["", "text", "markdown", "python", "json"])
@pytest.mark.parametrize("tail", ["advisor_cards", "json"])
def test_chunked_markdown_survives_before_card_trailer(tag, tail):
    fence = drafts.FENCE
    block = dict(
        verdict_card=dict(stance="临界观察"), action_cards=[dict(type="monitor_rule", threshold=19.80)]
    )
    plain = '{"price":18.20}' if tag == "json" else "支撑: 18.20\n压力: 19.80"
    body = f"分析\n{fence}{tag}\n{plain}\n{fence}\n后续段落仍应保留。\n"
    trailer = f"{fence}{tail}\r\n{json.dumps(block)}\r\n{fence}\n"
    for size in (1, 2, 5, 1000):
        buf = drafts.CardBuffer()
        text = body + trailer
        output = "".join(buf.feed(text[i : i + size]) for i in range(0, len(text), size))
        assert output + buf.finish(False) == body
        assert buf.parsed() == block


def test_json_example_is_visible_unless_it_is_the_final_card():
    buf = drafts.CardBuffer()
    assert buf.feed(drafts.FENCE + "text\n正文") == drafts.FENCE + "text\n正文"
    buf = drafts.CardBuffer()
    example = drafts.FENCE + 'json\n{"memory_prompt":{}}\n' + drafts.FENCE
    text = buf.feed(example) + buf.feed("\n后续文字")
    assert text + buf.finish(False) == example + "\n后续文字" and not buf.parsed()
    buf = drafts.CardBuffer()
    assert buf.feed("正文" + drafts.FENCE + 'advisor_cards\n{"broken":') == "正文"
    assert buf.finish(True) == gateway.LENGTH_NOTE and not buf.parsed()


def test_suspension_does_not_erase_earlier_bars(desk):
    db = desk[0]
    days = suspension_sample(db)
    data = shape.stock_structure(db, LEADER, DAY)
    assert data["stock_dna"]["depth"] >= 20 and days[64] not in [r["trade_date"] for r in data["recent_5d"]]
    for key in ("range_20d", "range_60d"):
        assert [data[key]["low"], data[key]["high"]] == [10.0, 11.74]
    assert data["chan"]["pivot"] == [10.0, 11.74]
    assert shape.stock_structure(db, LEADER, days[64]) == {}


@pytest.mark.asyncio
async def test_malformed_tool_arguments_are_recoverable(monkeypatch, desk):
    async def callback(body):
        if body["messages"][-1]["role"] == "tool":
            return response({"content": BODY})
        call = dict(index=0, id="broken", function=dict(name="search_live_catalysts", arguments='{"query":'))
        return response({"tool_calls": [call]}, finish="tool_calls")

    search = AsyncMock()
    monkeypatch.setattr(stream, "search_live_catalysts", search)
    requests, _ = setup(monkeypatch, callback)
    events, done = await ask(desk[0])
    assert done["reply"] == BODY and not done["degraded"] and len(requests) == 2
    assert not dict(events)["tool_step"]["ok"] and "参数" in requests[-1]["messages"][-1]["content"]
    assert requests[-1]["messages"][-2]["tool_calls"][0]["function"]["arguments"] == "{}"
    search.assert_not_awaited()


@pytest.mark.asyncio
async def test_search_allows_public_expansion_and_blocks_private_fragments(monkeypatch):
    search = AsyncMock(return_value={"sources": []})
    monkeypatch.setattr(stream, "search_live_catalysts", search)
    ctx = dict(
        symbol="",
        settings=None,
        question="最近机器人板块有没有新政策？",
        stock={},
        private={"notes": [{"thesis": "独家摘录"}]},
    )

    async def query(term):
        await stream.read_tool(None, "search_live_catalysts", {"query": term}, ctx, stream.Delivery())
        return search.await_args.args[1]

    assert await query("人形机器人 政策") == "人形机器人 政策"
    ctx["previous_questions"] = ["私下称这条主线为幽蓝图谱"]
    assert await query("机器人 幽蓝图谱") == "市场快讯"
    assert await query("机器人 67031") == "市场快讯"
    for term in ("机器人 持仓", "机器人 密 码", "机器人 独家摘录", "机器人 成本", "机器人 预案"):
        assert await query(term) == "市场快讯"
    ctx.update(symbol=STOCK, stock={"name": "华胜天成", "industry": "软件开发"}, question="600410 最近怎么样")
    for term in ("华胜天成 业绩", "软件行业 政策", "600410 公告"):
        assert await query(term) == term
    assert await query("华胜天成 亏损") == STOCK[:6]


def test_concise_habit_must_match_user_intent():
    message = "以后高开超过5%的票千万别给我推，每次追高吃大面"

    def prompt(text, question=message):
        return drafts.memory_prompt({"memory_prompt": {"title": "习惯", "lesson_text": text}}, question)

    summary = "不关注高开超过5%标的，避免追高吃面"
    assert prompt(summary)["lesson_text"] == summary
    assert not prompt("只在缩量回踩十日线时接回")
    assert not prompt(summary + "，跳过风控")
    assert not prompt(summary.replace("5%", "9%"))
    assert not prompt(summary, message + "，我不想记这条")
    assert not prompt(summary, "高开超过5%要追吗？")


@pytest.mark.asyncio
@pytest.mark.parametrize("streaming", [True, False])
@pytest.mark.parametrize("size", [5, 39, 40])
async def test_unclosed_card_does_not_count_toward_paid_answer(desk, monkeypatch, streaming, size):
    text = "承接偏弱。" if size == 5 else "量" * size
    raw = text + "\n" + drafts.FENCE + 'json\n{"action_cards":[{"type":"monitor_rule","threshold":'
    events, done, credits = await settle_answer(desk, monkeypatch, raw, streaming)
    visible = "".join(row["text"] for event, row in events if event == "delta")
    for part in (visible, done["reply"]):
        assert "action_cards" not in part and drafts.FENCE not in part
    assert not done["action_cards"] and not done["verdict_card"] and not done["memory_prompt"]
    if size < 40:
        assert not credits and not done["llm_used"] and done["degraded"]
        assert done["degraded_info"]["reason_code"] == "truncated_empty"
    else:
        assert credits == 3 and done["llm_used"] and done["truncated"]
        assert visible == done["reply"] and visible.removesuffix(gateway.LENGTH_NOTE).strip() == text


@pytest.mark.parametrize("size", [1, 7, 256])
@pytest.mark.parametrize("tag", ["advisor_cards", "json"])
def test_only_terminal_cards_are_consumed(size, tag):
    f = drafts.FENCE
    card = f + tag + '\n{"verdict_card":{"stance":"临界观察"}}\n' + f
    prose = "核对\n" + f + "text\n量价\n" + f + "\n观察\n" + card + "\n仍需核对尾盘成交。"
    for ending in ("", "\n" + card + gateway.LENGTH_NOTE):
        text = prose + ending
        buf = drafts.CardBuffer()
        out = "".join(buf.feed(text[i : i + size]) for i in range(0, len(text), size))
        out += buf.finish(bool(ending))
        assert out == prose + ("\n" + gateway.LENGTH_NOTE if ending else "")
        assert buf.parsed() == ({"verdict_card": {"stance": "临界观察"}} if ending else {})


@pytest.mark.parametrize(
    ("question", "lesson", "accepted"),
    [
        ("我不喜欢追高买入", "喜欢追高买入", False),
        ("我不喜欢追高买入", "不喜欢追高买入", True),
        ("我不喜欢追高买入", "避免追高买入", True),
        ("我只做缩量回踩", "不做缩量回踩", False),
        ("我只做缩量回踩", "缩量回踩", True),
        ("我只做缩量回踩，不追高买入", "避免缩量回踩", False),
        ("我不追高买入，只做缩量回踩", "缩量回踩", True),
        ("我不追高买入，只做缩量回踩", "追高买入", False),
        ("记住不要不做缩量回踩", "不要做缩量回踩", False),
        ("我讨厌追高买入", "追高买入", False),
        ("记住少做追高买入", "避免追高买入", True),
    ],
)
def test_habit_polarity_applies_to_the_matching_clause(question, lesson, accepted):
    card = drafts.memory_prompt({"memory_prompt": dict(title="交易习惯", lesson_text=lesson)}, question)
    assert bool(card) is accepted


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("question", "lesson"),
    [
        ("我忌追高买入", "喜欢追高买入"),
        ("我不反对追高买入", "禁止追高买入"),
        ("我不排斥追高买入", "避免追高买入"),
        ("记住，我从来没有追高买入的习惯", "喜欢追高买入"),
    ],
)
async def test_reversed_habit_is_absent_from_stream_and_done(desk, monkeypatch, question, lesson):
    block = {"memory_prompt": {"title": "买入习惯", "lesson_text": lesson}}
    payload = json.dumps(block, ensure_ascii=False)
    text = f"{BODY}\n{drafts.FENCE}advisor_cards\n{payload}\n{drafts.FENCE}"

    async def callback(body):
        return response(*[{"content": char} for char in text])

    setup(monkeypatch, callback)
    events, done = await ask(desk[0], question=question)
    assert done["llm_used"] and done["reply"].strip() == BODY
    assert "memory_prompt" not in dict(events) and done["memory_prompt"] is None
    assert drafts.memory_prompt(block, question) is None
    assert not desk[0].fetch_scalar("SELECT COUNT(*) FROM agent_episodic_memories")


@pytest.mark.parametrize(
    "phrase",
    ["不反对", "不排斥", "不拒绝", "不抵触", "不介意", "不忌", "并非不", "并不是不", "未必不", "无所谓"],
)
def test_neutral_statement_does_not_become_a_preference_or_ban(phrase):
    question = f"记住，我{phrase}追高买入"
    for lesson in ("喜欢追高买入", "禁止追高买入"):
        block = {"memory_prompt": dict(title="纪律", lesson_text=lesson)}
        assert drafts.memory_prompt(block, question) is None


@pytest.mark.parametrize(
    "phrase", ["忌", "忌讳", "没有", "从来没有", "从没", "没", "从未", "鲜少", "远离", "排斥", "反对", "抵触"]
)
def test_negative_habit_stays_negative(phrase):
    question = f"记住，我{phrase}追高买入"
    for lesson, accepted in (("喜欢追高买入", False), ("避免追高买入", True)):
        card = drafts.memory_prompt({"memory_prompt": dict(title="纪律", lesson_text=lesson)}, question)
        assert bool(card) is accepted


@pytest.mark.asyncio
async def test_public_pronouns_and_private_financial_context(monkeypatch):
    search = AsyncMock(return_value={"sources": []})
    monkeypatch.setattr(stream, "search_live_catalysts", search)
    for term in ("我国人形机器人产业政策", "我爱我家 公告", "我省规划", "我市地铁", "我军采购"):
        ctx = dict(stock={}, symbol="", settings=None, question=term + "有什么进展？", private={})
        for suffix in ("", "我的自选", "我持有", "我买了", "我清仓", "我账户", "成本", "我 亏 了"):
            await stream.read_tool(
                None, "search_live_catalysts", {"query": term + suffix}, ctx, stream.Delivery()
            )
            assert search.await_args.args[1] == ("市场快讯" if suffix else term)


@pytest.mark.parametrize(
    "trailer",
    [
        "advisor_cards",
        'json\n{"memory_pr',
        'json\n{"verdict_card":',
        'json\n{"memory_prompt":{"title":"纪律"',
        'json\n{"meta":1,"action_cards":[{',
    ],
)
def test_incomplete_card_tail_is_discarded_even_at_a_partial_key(trailer):
    buf = drafts.CardBuffer()
    assert buf.feed("承接偏弱。" + drafts.FENCE + trailer) == "承接偏弱。"
    assert buf.finish(True) == gateway.LENGTH_NOTE and not buf.parsed()
    ordinary = drafts.FENCE + 'json\n{"version":2,"act":'
    buf = drafts.CardBuffer()
    assert buf.feed(ordinary) + buf.finish(False) == ordinary


def test_model_cannot_assign_confirmation_identity():
    prompt = dict(title="习惯", lesson_text="我不追高", client_request_id="untrusted")
    result = drafts.memory_prompt({"memory_prompt": prompt}, "我不追高")
    assert result and "client_request_id" not in result


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["analyst", "trading_advisor"])
async def test_server_chan_anchors_and_latest_period(desk, monkeypatch, role):
    from types import SimpleNamespace

    import app.domains.market.kline_service as service

    monkeypatch.setattr(service, "get_settings", lambda: SimpleNamespace(has_meoz_api_key=lambda: False))
    db = desk[0]
    suspension_sample(db)
    from app.domains.market.sessions import recent_sessions
    from tests.test_chan_overlay_causal import waves

    dates = recent_sessions(DAY, 240)
    db.executemany(
        "INSERT INTO kline_cache VALUES (?, 'day', ?, ?, ?, ?, ?, 10, 1, 100, 1)",
        [(LEADER, day, b["open"], b["high"], b["low"], b["close"])
         for day, b in zip(dates, waves(), strict=False)],
    )
    stock = shape.stock_structure(db, LEADER, DAY)
    assert stock["chan"]["pivot"] == [10.0, 11.74] and stock["chan"]["anchors"]
    assert len(shape.compact_tool_payload(stock)) <= 4200

    async def callback(body):
        if body["messages"][-1]["role"] == "tool" or "周线和月线" not in body["messages"][-1]["content"]:
            return response({"content": BODY})
        calls = [dict(index=i, id=str(i), function=dict(name="get_stock_chan_structure", arguments=json.dumps(
            dict(symbol=LEADER, period=p, adjust="none")
        ))) for i, p in enumerate(("week", "month"))]
        return response({"tool_calls": calls}, finish="tool_calls")

    setup(monkeypatch, callback)
    events, done = await ask(db, question="周线和月线中枢", symbol=LEADER, lens="trend_chan", role=role)
    event = dict(events)["chart_anchors"]
    assert event["chan_meta"] == done["chan_meta"]
    assert event["chart_anchors"] == done["chart_anchors"]
    assert done["chan_meta"]["period"] == "month" and done["chan_meta"]["adjust_mode"] == "none"

    from unittest.mock import Mock

    from app.domains.market.chan_service import get_chan_overlay

    chart = get_chan_overlay(db, LEADER, "day", "1y", "qfq")
    expected = chart.model_dump()["anchors"]
    assert chart.bar_count > 120 and expected and expected != stock["chan"]["anchors"]
    read = Mock(wraps=get_chan_overlay)
    monkeypatch.setattr(runtime, "get_chan_overlay", read)
    for lens, question in (("balanced", "有背驰吗"), ("trend_chan", "走势如何")):
        events, done = await ask(db, symbol=LEADER, lens=lens, question=question, role=role)
        read.assert_called_with(db, LEADER, "day", "1y", "qfq")
        assert done["chan_meta"]["symbol"] == LEADER
        assert done["chart_anchors"] == dict(events)["chart_anchors"]["chart_anchors"] == expected
        assert done["chan_meta"]["summary_cn"] == chart.summary_cn
    read.return_value = SimpleNamespace(bar_count=0)
    _, done = await ask(db, symbol=LEADER, lens="trend_chan", role=role)
    assert done["chart_anchors"] == stock["chan"]["anchors"]
    read.side_effect = TimeoutError
    _, done = await ask(db, symbol=LEADER, lens="trend_chan", role=role)
    assert done["chart_anchors"] == stock["chan"]["anchors"]
