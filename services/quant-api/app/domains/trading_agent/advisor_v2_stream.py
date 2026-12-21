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
from app.domains.copilot.llm_protocol_stream import final_events, safe_step_events, stream_native_step
from app.domains.copilot.llm_protocols import build_request, classify_provider_failure, parse_reply
from app.domains.market.chan_service import compact_chan
from app.engines.strategy_arena.chan_overlay import analyze_chan_overlay
from app.services.llm_route import as_llm_route, delivery_info

from . import advisor_actions
from .advisor_stream import _stream_llm_step
from .advisor_v2_actions import CardBuffer
from .advisor_v2_debate import debate
from .tool_readers_news import search_live_catalysts
from .tool_readers_structure import bind_chart_evidence, compact_tool_payload, stock_structure
from .tool_registry import TOOL_DISPLAY_LABELS, execute_tool_call, get_openai_tool_schemas

HEARTBEAT_INTERVAL_S = 3.0
MAX_REACT_STEPS = 6


@dataclass
class Delivery:
    reply: str = ""
    reason: str = "provider_error"
    model: str = ""
    requested_label: str = ""
    requested_unavailable_reason: str = ""
    model_used: str = ""
    profile_id: str = ""
    model_label: str = ""
    fallback_used: bool = False
    fallback_from_label: str = ""
    fallback_reason_cn: str = ""
    fallback_notice: str = ""
    route_index: int = 0
    truncated: bool = False
    emitted: bool = False
    thought: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    block: dict = field(default_factory=dict)
    views: list = field(default_factory=list)
    usage_legs: list[tuple[str, int, int]] = field(default_factory=list)
    debate_fallback: dict = field(default_factory=dict)
    sources: list = field(default_factory=list)

    def record_usage(self, name, p, c):
        self.usage_legs.append((name, p, c))
        self.prompt_tokens += p
        self.completion_tokens += c

    def metadata(self):
        result = {
            key: getattr(self, key)
            for key in (
                "model_used",
                "profile_id",
                "model_label",
                "fallback_used",
                "fallback_from_label",
                "fallback_reason_cn",
                "fallback_notice",
            )
        }
        if not self.fallback_used:
            result.update(self.debate_fallback)
        return result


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


async def post_step(client, *, url, headers, payload, protocol="openai"):
    response = await client.post(url, headers=headers, json=payload)
    if response.status_code != 200:
        yield {"kind": "http_error", "status_code": response.status_code}
        return
    try:
        data = response.json()
        reply = parse_reply(protocol, data)
        for event in final_events(reply, data, len(str(payload)), streaming=False):
            yield event
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        yield {"kind": "incomplete"}


async def routes(client, chain, messages, tools, streaming, delivery):
    reason = delivery.fallback_reason_cn or delivery.requested_unavailable_reason
    original = as_llm_route(chain[0])
    start_index = delivery.route_index
    for index in range(start_index, len(chain)):
        route = as_llm_route(chain[index])
        step_messages = (
            messages
            if index == start_index or route.protocol != "openai"
            else [{k: v for k, v in msg.items() if k != "reasoning_content"} for msg in messages]
        )
        accepted = False
        delivery.reason = "provider_error"
        try:
            for schema in [tools, None] if tools else [None]:
                url, headers, payload = build_request(
                    route, step_messages, temperature=0.3, tools=schema, stream=streaming
                )
                kwargs = dict(url=url, headers=headers, payload=payload)
                send = post_step
                if route.protocol != "openai":
                    kwargs["protocol"] = route.protocol
                    if streaming:
                        send = stream_native_step
                elif streaming:
                    send = _stream_llm_step
                retry = False
                async for event in safe_step_events(send(client, **kwargs), route[2]):
                    if event["kind"] == "http_error":
                        if accepted:
                            return
                        status = event["status_code"]
                        retry = bool(schema and status in (400, 422))
                        if not retry:
                            _, reason = classify_provider_failure(status)
                        break
                    if not accepted:
                        accepted = True
                        delivery.route_index = index
                        info = delivery_info(route, original, delivery.requested_label, reason)
                        delivery.model = delivery.model_used = info["model"]
                        for field_name in delivery.metadata().keys() & info.keys():
                            setattr(delivery, field_name, info[field_name])
                    yield event
                else:
                    return
                if not retry:
                    break
        except (ValueError, TypeError, AttributeError, KeyError, IndexError):
            return
        except Exception as exc:
            code, reason = classify_provider_failure(exc=exc)
            if code == "timeout":
                delivery.reason = "timeout"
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


async def prepare_chart(db, symbol, day, dossier, deadline, read):
    """One optional read under the stream heartbeat, reserving time for the answer."""
    snapshot = (dossier.get("structure") or {}).get("chan")
    try:
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            raise TimeoutError
        async with asyncio.timeout(min(5.0, remaining / 2)):
            if not snapshot and day:
                snapshot = (await asyncio.to_thread(stock_structure, db, symbol, day)).get("chan")
            overlay = await asyncio.to_thread(read, db, symbol, "day", "1y", "qfq")
            if overlay and overlay.bar_count:
                return compact_chan(overlay.model_dump(), overlay.period, overlay.adjust_mode, overlay.adj_applied)
    except Exception:
        pass  # No retry at the tail. Cancellation propagates to the producer.
    if snapshot and "anchors" in snapshot:
        return snapshot
    return compact_chan(analyze_chan_overlay([]), "day", "qfq", False)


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
        if result.get("symbol") and result["symbol"] == ctx.get("symbol"):
            if name == "get_stock_chan_structure" and "anchors" in result:
                ctx["chan_tool"] = result
            chart = ctx.get("chan_tool") or ctx.get("chan_default")
            if name == "get_stock_full_dossier" and chart:
                result = bind_chart_evidence(result, chart)
        return result
    except Exception:
        return {"error": "本次未取得资料"}


async def react(db, messages, chain, delivery, *, deep, streaming, ctx):
    if deep:
        yield "status", dict(phase="thinking", label="多空双方正在独立核验…")
        views, legs, fallback, error = await debate(chain, messages)
        if error:
            delivery.reason = error
            return
        for leg in legs:
            delivery.record_usage(*leg)
        delivery.debate_fallback = fallback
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
            delivery.record_usage(delivery.model, complete["prompt_tokens"], complete["completion_tokens"])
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
            assistant_msg = dict(role="assistant", content=complete["content"] or None, tool_calls=calls)
            if complete.get("has_reasoning") or complete.get("reasoning"):
                assistant_msg["reasoning_content"] = complete.get("reasoning") or ""
            messages.append(assistant_msg)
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
