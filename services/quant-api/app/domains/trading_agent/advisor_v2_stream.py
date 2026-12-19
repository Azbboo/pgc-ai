"""One bounded, cancellable ReAct loop. A partially delivered step is never retried."""

from __future__ import annotations

import asyncio
import json
import re
import ssl
import time
from dataclasses import dataclass, field

import certifi
import httpx

from app.domains.copilot.llm_gateway import LENGTH_NOTE, llm_timeout
from app.domains.copilot.metering import extract_usage_from_response

from . import advisor_actions
from .advisor_stream import _stream_llm_step
from .advisor_v2_actions import CardBuffer
from .advisor_v2_debate import debate
from .tool_readers_news import search_live_catalysts
from .tool_readers_structure import compact_tool_payload
from .tool_registry import TOOL_DISPLAY_LABELS, execute_tool_call, get_openai_tool_schemas

HEARTBEAT_INTERVAL_S = 3.0
MAX_REACT_STEPS = 6


@dataclass
class Delivery:
    reply: str = ""
    reason: str = "provider_error"
    model: str = ""
    truncated: bool = False
    emitted: bool = False
    thought: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    block: dict = field(default_factory=dict)
    views: list = field(default_factory=list)
    sources: list = field(default_factory=list)


async def heartbeats(events, start, budget):
    """Leave the upstream task running between ticks and close it on client cancellation."""
    queue = asyncio.Queue(maxsize=16)

    async def produce():
        try:
            async for event in events:
                await queue.put(event)
        except Exception:
            await queue.put(("failure", "provider_error"))
        await queue.put(None)

    producer = asyncio.create_task(produce())
    phase, label = "thinking", "正在深度推演…"
    try:
        while True:
            remaining = start + budget - time.perf_counter()
            if remaining <= 0:
                yield "failure", "timeout"
                return
            try:
                event = await asyncio.wait_for(queue.get(), min(remaining, HEARTBEAT_INTERVAL_S))
            except TimeoutError:
                yield (
                    "heartbeat",
                    dict(phase=phase, label=label, elapsed_ms=int((time.perf_counter() - start) * 1000)),
                )
                continue
            if event is None:
                return
            kind, value = event
            if kind == "status":
                phase = value.get("phase", "thinking")
                label = value["label"]
            elif kind == "delta":
                phase, label = "streaming", "正在整理结论…"
            elif kind in ("thought", "tool_result", "tool_step"):
                phase, label = "thinking", "正在核对证据…"
            yield event
    finally:
        producer.cancel()
        await asyncio.gather(producer, return_exceptions=True)


async def post_step(client, *, url, headers, payload):
    """The non-streaming endpoint uses the same tool loop and validation."""
    response = await client.post(url, headers=headers, json=payload)
    if response.status_code != 200:
        yield {"kind": "http_error", "status_code": response.status_code}
        return
    data = response.json()
    choice = data["choices"][0]
    msg = choice["message"]
    content = msg.get("content") or ""
    calls = msg.get("tool_calls") or []
    finish = choice.get("finish_reason")
    truncated = finish == "length"
    if truncated and len(content.strip()) < 40:
        yield {"kind": "truncated_empty"}
        return
    if finish not in ("stop", "tool_calls", "length", None) or not isinstance(content, str):
        yield {"kind": "incomplete"}
        return
    p, c, _ = extract_usage_from_response(
        data, prompt_chars=len(str(payload["messages"])), completion_chars=len(content)
    )
    if text := msg.get("reasoning_content") or msg.get("reasoning"):
        yield {"kind": "reasoning_delta", "text": text}
    if content:
        yield {"kind": "delta", "text": content + (LENGTH_NOTE if truncated else "")}
    yield dict(
        kind="step_complete",
        content=content,
        tool_calls=[] if truncated else calls,
        truncated=truncated,
        prompt_tokens=p,
        completion_tokens=c,
    )


async def routes(client, chain, messages, tools, streaming, delivery):
    send = _stream_llm_step if streaming else post_step
    for url, model, key in chain:
        payload = {"model": model, "messages": messages, "temperature": 0.3}
        if tools:
            payload.update(tools=tools, tool_choice="auto")
        accepted = False
        delivery.reason = "provider_error"
        try:
            while True:
                retry_without_tools = False
                async for event in send(
                    client,
                    url=url.rstrip("/") + "/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    payload=payload,
                ):
                    if event["kind"] == "http_error":
                        if event["status_code"] in (400, 422) and "tools" in payload:
                            retry_without_tools = True
                            del payload["tools"], payload["tool_choice"]
                            break
                        break
                    accepted = True
                    delivery.model = model
                    yield event
                else:
                    return
                if not retry_without_tools:
                    break
        except (TimeoutError, httpx.TimeoutException):
            delivery.reason = "timeout"
        except (ValueError, TypeError, AttributeError, KeyError, IndexError):
            return
        except Exception:
            delivery.reason = "provider_error"
        if accepted:
            return


_PRIVATE_WORDS = re.compile(
    r"我(?:的|持有|买了|亏了|套了|重仓|半仓|清仓|建仓|加仓|减仓|卖出|买入|被套|赚了)|"
    r"持仓|成本|预案|习惯|亏损|盈亏|账户|账号|笔记|复盘教训|密码|密钥|口令|手机号|身份证"
)


def _fragments(value):
    """Compare the contents of private fields, never their keys or a serialized prompt."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _fragments(item)
    elif type(value) in (str, int, float):
        text = re.sub(r"[\W_]", "", str(value)).casefold()
        for i in range(len(text) - 1):
            yield text[i : i + 2]


def _public_query(query, ctx):
    if not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9 ]{1,24}", query):
        return False
    flat = query.replace(" ", "")
    stock = ctx.get("stock") or {}
    if _PRIVATE_WORDS.search(flat):
        return False
    if "我" in flat:
        name = stock.get("name") or ""
        remaining = flat.replace(name, "") if "我" in name and len(name) >= 2 else flat
        if "我" in re.sub("我国|我省|我市|我军|我爱我家", "", remaining):
            return False
    fields = [ctx["symbol"], stock.get("name"), stock.get("industry")]
    public = set(_fragments(fields))
    terms = set(_fragments(flat))
    anchors = public | set(_fragments(ctx["question"]))
    if terms.isdisjoint(anchors):
        return False
    # A public topic does not make an appended private note or position public.
    if not (terms - public).isdisjoint(_fragments(ctx.get("private"))):
        return False
    if not (terms - anchors).isdisjoint(_fragments(ctx.get("previous_questions"))):
        return False
    return all(n in ctx["question"] or n in ctx["symbol"] for n in re.findall(r"\d+", flat))


async def read_tool(db, name, args, ctx, delivery):
    if name not in advisor_actions.READERS:
        return {"error": "只允许查阅公开资料"}
    try:
        if name == "search_live_catalysts":
            query = str(args.get("query") or "").strip()
            symbol = ctx["symbol"]
            requested = str(args.get("symbol") or "").strip().upper()
            if (
                not symbol
                and re.fullmatch(r"\d{6}(?:\.(SH|SZ|BJ))?", requested)
                and requested[:6] in ctx["question"]
            ):
                symbol = requested
            if not _public_query(query, ctx):
                query = symbol[:6] or "市场快讯"
            result = await search_live_catalysts(db, query, symbol or None, settings=ctx["settings"])
            for row in result["sources"]:
                if row not in delivery.sources and len(delivery.sources) < 20:
                    delivery.sources.append(row)
            return result
        result, _ = await asyncio.to_thread(
            execute_tool_call,
            db,
            tool_name=name,
            arguments=args,
            user_id=ctx["owner"],
            run_id=ctx["run_id"],
            market_gate=ctx["gate"],
        )
        return result
    except Exception:
        return {"error": "本次未取得资料"}


async def react(db, messages, chain, delivery, *, deep, streaming, ctx):
    if deep:
        yield "status", dict(phase="thinking", label="多空双方正在独立核验…")
        views, p, c, error = await debate(chain, messages)
        if error:
            delivery.reason = error
            return
        delivery.prompt_tokens += p
        delivery.completion_tokens += c
        delivery.views = views
        for view in views:
            yield "debate_view", view
    tools = [s for s in get_openai_tool_schemas() if s["function"]["name"] in advisor_actions.READERS]
    last_thought = 0
    pending = ""
    async with httpx.AsyncClient(
        timeout=llm_timeout(), verify=ssl.create_default_context(cafile=certifi.where())
    ) as client:
        for step in range(MAX_REACT_STEPS):
            yield "status", dict(phase="thinking", label="主裁正在核验双方论据…" if deep else "正在深度推演…")
            buffer = CardBuffer()
            visible = ""
            complete = None
            async for event in routes(
                client, chain, messages, tools if step < MAX_REACT_STEPS - 1 else [], streaming, delivery
            ):
                kind = event["kind"]
                if kind in ("truncated_empty", "timeout"):
                    delivery.reason = kind
                    return
                if kind == "incomplete":
                    return
                if kind == "reasoning_delta":
                    piece = event["text"][: 2400 - len(delivery.thought)]
                    delivery.thought += piece
                    pending += piece
                if pending and (kind != "reasoning_delta" or time.monotonic() - last_thought >= 0.25):
                    yield "thought", {"text": pending}
                    pending = ""
                    last_thought = time.monotonic()
                if kind == "delta":
                    text = buffer.feed(event["text"])
                    if text:
                        delivery.emitted = True
                        visible += text
                        yield "delta", {"text": text}
                elif kind == "step_complete":
                    complete = event
            if not complete:
                return
            delivery.prompt_tokens += complete["prompt_tokens"]
            delivery.completion_tokens += complete["completion_tokens"]
            calls = complete["tool_calls"][:3]
            if not calls:
                delivery.truncated = complete["truncated"]
                tail = buffer.finish(delivery.truncated)
                visible += tail
                prose = visible.removesuffix(LENGTH_NOTE).strip() if delivery.truncated else visible.strip()
                if not prose or (delivery.truncated and len(prose) < 40):
                    delivery.reason = "truncated_empty" if delivery.truncated else "provider_error"
                    return
                delivery.reply = visible
                delivery.block = buffer.parsed()
                delivery.reason = ""
                if tail:
                    yield "delta", {"text": tail}
                return
            if visible:
                yield "reset", {"label": "继续核验新资料"}
                delivery.emitted = False
            messages.append(dict(role="assistant", content=complete["content"] or None, tool_calls=calls))
            for tc in calls:
                fn = tc["function"]
                name = fn["name"]
                label = TOOL_DISPLAY_LABELS[name] if name in advisor_actions.READERS else "拦截越权请求"
                yield "status", dict(phase="tool", label="正在" + label + "…")
                yield "tool_call", dict(tool=name, label=label)
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                    if not isinstance(args, dict):
                        raise ValueError("expected a tool argument object")
                except (ValueError, TypeError, RecursionError):
                    fn["arguments"] = "{}"
                    result = {"error": "工具参数格式不正确，请核对后重新查询"}
                else:
                    result = await read_tool(db, name, args, ctx, delivery)
                ok = not result.get("error") and not result.get("blocked") and result.get("sources") != []
                yield "tool_result", dict(tool=name, label=label, ok=ok)
                messages.append(
                    dict(role="tool", tool_call_id=tc["id"], content=compact_tool_payload(result))
                )
