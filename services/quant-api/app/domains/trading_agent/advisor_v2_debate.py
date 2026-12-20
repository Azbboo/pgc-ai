"""Two independent arguments, then a streamed adjudication."""

import asyncio

from app.domains.copilot.llm_gateway import call_openai_chat_metered, llm_timeout
from app.services.llm_route import route_metadata

from .advisor_v2_actions import CardBuffer
from .advisor_v2_prompts import CARDS
from .tool_readers_structure import compact_tool_payload

ROLES = {
    "bull": "主攻多头派。用结构、资金和催化提炼最强支持证据、精确触发区间与赔率优势。",
    "bear": "空头风控派。专查假突破、接盘陷阱、监管异动、基本面雷区与唯一致命反证。",
}


async def debate(chain, messages):
    system = messages[0]["content"]
    conversation = [m for m in messages[1:] if m["role"] != "system"]
    analyst = system.removesuffix(CARDS).rstrip()

    async def argument(role):
        usage = {}
        url, model, key = chain[0]
        text, p, c = await call_openai_chat_metered(
            **route_metadata(chain[0]),
            base_url=url,
            model=model,
            api_key=key,
            fallback_routes=chain[1:],
            timeout=llm_timeout(),
            messages=[
                {
                    "role": "system",
                    "content": analyst + "\n" + ROLES[role] + "请用150字内的纯中文说明，不输出卡片。",
                },
                *conversation,
            ],
            usage_out=usage,
        )
        buffer = CardBuffer()
        return (buffer.feed(text or "") + buffer.finish(False)).strip(), p, c, usage

    results = await asyncio.gather(*(argument(role) for role in ROLES), return_exceptions=True)
    views = []
    legs = []
    fallback = {}
    for role, res in zip(ROLES, results, strict=True):
        if isinstance(res, BaseException):
            return [], [], {}, "timeout" if isinstance(res, TimeoutError) else "provider_error"
        text, pt, ct, usage = res
        if not text:
            return [], [], {}, usage.get("reason_code") or "provider_error"
        legs.append((usage.get("model") or chain[0][1], pt, ct))
        if usage.get("fallback_used") and not fallback:
            fallback = {k: usage[k] for k in ("fallback_used", "fallback_from_label",
                                              "fallback_reason_cn", "fallback_notice") if k in usage}
        views.append({"role": role, "text": text, "source": "llm"})
    judge = (
        system + "\n实战主裁。综合多空论据，核验事实，严守硬否决，输出条件剧本与verdict_card。"
        "硬否决时立场必须明确回避，不得给出开仓建议。"
    )
    # Keep model-generated evidence at user level, separate from privileged instructions.
    question = conversation[-1]["content"] + "\n多空论据仅供核验：" + compact_tool_payload(views)
    messages[:] = [
        {"role": "system", "content": judge},
        *conversation[:-1],
        {"role": "user", "content": question},
    ]
    return views, legs, fallback, ""
