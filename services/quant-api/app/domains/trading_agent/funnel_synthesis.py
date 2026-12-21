"""Stage four writes narrative only. Identity, grades and prices remain deterministic."""

from __future__ import annotations

import json
import re
import unicodedata

from app.domains.copilot.llm_gateway import LENGTH_NOTE, call_openai_chat_metered, llm_timeout
from app.domains.copilot.metering import is_current_request_llm_allowed, should_degrade_llm_for_budget
from app.domains.cross_market.subtheme_catalog import display_text
from app.domains.market.minute_quotes import minute_snapshot
from app.services.llm_config_service import resolve_llm_route_chain
from app.services.llm_route import route_metadata
from app.services.market_data_service import normalize_symbol

from .tool_readers_structure import (
    capital_evidence,
    compact_tool_payload,
    load_camps,
    stock_structure,
    tail_snapshot,
)

OFFLINE = ("量化规则视图", "ENGINE_B", None, None)
FIELDS = ("core_catalyst", "structure_entry", "capital_verify", "fatal_counterpoint")


def parse_report(text):
    """Recover only syntactically complete values from a cut-off object."""
    if not text or "{" not in text:
        return {}
    raw = text.removesuffix(LENGTH_NOTE).split("{", 1)[1]
    raw = "{" + raw.split(chr(96) * 3)[0].strip()
    try:
        return json.JSONDecoder().raw_decode(raw)[0]
    except (ValueError, RecursionError):
        pass
    stack = []
    quoted = slash = False
    cuts = []
    for i, ch in enumerate(raw):
        if quoted:
            if not slash and ch == '"':
                quoted = False
            slash = ch == "\\" and not slash
        elif ch == '"':
            quoted = True
        elif ch in "[{":
            stack.append("}" if ch == "{" else "]")
            if len(stack) > 15:
                return {}
        elif ch in "]}":
            if not stack or ch != stack.pop():
                return {}
        elif ch == ",":
            cuts.append((i, "".join(reversed(stack))))
    if not quoted:
        cuts.append((len(raw), "".join(reversed(stack))))
    for pos, end in reversed(cuts[-6:]):
        try:
            return json.loads(raw[:pos] + end)
        except ValueError:
            continue
    return {}


def enrich_picks(db, picks, catalysts, day, camps=None, intraday=False):
    if not picks:
        return
    if camps is None:
        camps = load_camps(db, day)
    by_id = {c["catalyst_id"]: c for c in catalysts}
    for p in picks:
        facts = p["quant_facts"]
        sym = p["symbol"]
        shape = stock_structure(db, sym, day, facts.get("price"))
        flow = capital_evidence(db, sym, day, camps)
        tail = tail_snapshot(db, sym, day)
        facts.update(structure=shape, capital_camps=flow, auction_tail=tail)
        if intraday:
            facts["minute_quotes"] = minute_snapshot(db, sym, day, None)[-3:]
        cat = by_id.get(p["catalyst_id"], {})
        basis = cat.get("summary") or cat.get("title") or facts.get("resonance_sector") or "未查到直接催化"
        support = (shape.get("chan") or {}).get("summary") or p.get("setup_label", "结构待核")
        if shape.get("breakout_pullback"):
            support += "，紧致平台突破后缩量回踩"
        capital = [*flow["resonance_locks"], *flow["multi_day_accumulations"], *flow["capital_traps"]]
        if flow["three_day_buy"] is True:
            capital.append("近三个龙虎榜日机构与北向合计连续净买")
        if not capital:
            capital.extend(f"{k} {v:+.2f} 亿" for k, v in flow["camp_net_yi"].items() if v)
        if tail:
            capital.append(tail["tail_label"])
        if flow["main_flow_5d"]:
            r = flow["main_flow_5d"][0]
            if r["main_net_yi"] is not None:
                capital.append(f"{r['day']} 主力净流入 {r['main_net_yi']:+.2f} 亿")
        if tail.get("hard_block"):
            p["_has_hard_veto"] = True
            p["risk_counterpoints"].insert(0, tail["tail_label"])
        veto = bool(p.get("_has_hard_veto") or p.get("has_hard_veto") or facts.get("has_hard_veto"))
        if veto:
            if not p["risk_counterpoints"]:
                p["risk_counterpoints"].append("触发硬性风控条件")
            p.update(grade="AVOID", auto_sync_eligible=False)
            p["conviction_summary"] = "明确回避 · " + p["risk_counterpoints"][0]
        facts["has_hard_veto"] = veto
        facts["four_elements"] = dict(
            core_catalyst=basis[:180],
            structure_entry=support
            + (
                "，仅观察"
                if veto
                else f"，观察 {p['strike_low']}–{p['strike_high']} 元，失效 {p['stop_price']} 元"
            ),
            capital_verify="；".join(capital)[:220] or "暂缺同日席位与竞价证据",
            fatal_counterpoint=p["risk_counterpoints"][0]
            if veto
            else f"跌破 {p['stop_price']} 元则观察条件失效",
        )


def clean(value, limit=400):
    if isinstance(value, list):
        value = "\n".join(x for x in value if isinstance(x, str))
    return display_text(value.strip()[:limit]) if isinstance(value, str) else ""


def _brief_title(value, catalysts):
    def norm(text):
        return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text)).casefold()

    raw = clean(value, None)
    shown = raw[:120]
    variants = {norm(raw), norm(shown)}
    for item in catalysts:
        announcement = norm(clean(item.get("title"), None))
        if not announcement:
            continue
        for title in variants:
            if title == announcement or (len(title) >= 12 and announcement.startswith(title)):
                return ""
            # A short market headline can introduce a broader, multi-theme judgment.
            if title.startswith(announcement) and (
                len(announcement) >= 20 or len(announcement) >= 0.65 * len(title)
            ):
                return ""
    return shown


async def _optional_llm_refine_picks(
    db,
    picks,
    catalysts,
    market_gate,
    *,
    tier="reasoning",
    user_id=None,
    settings=None,
    context=None,
    report=None,
):
    for p in picks:
        if p.get("_has_hard_veto") or p.get("has_hard_veto") or p["quant_facts"].get("has_hard_veto"):
            p.update(grade="AVOID", auto_sync_eligible=False)
    if (not picks and not context) or (context or {}).get("offline_only"):
        return OFFLINE
    chain = resolve_llm_route_chain(tier, settings=settings, db=db)
    if not chain or not any(key for _, _, key in chain):
        return OFFLINE
    if user_id:
        if not is_current_request_llm_allowed():
            return OFFLINE
    elif should_degrade_llm_for_budget(db, plan_code="vip", is_background=True, settings=settings)[0]:
        return OFFLINE
    rows = [
        dict(
            symbol=p["symbol"],
            name=p["name"],
            grade=p["grade"],
            has_hard_veto=p.get("_has_hard_veto") or p["grade"] == "AVOID",
            facts=json.loads(compact_tool_payload(p["quant_facts"], 2600)),
            levels={k: p.get(k) for k in ("strike_low", "strike_high", "stop_price", "target_price")},
        )
        for p in picks
    ]
    prompt = (
        "你是A股实战主裁。按时段任务，基于给定事实用纯股民中文写战报。标题综合主线和情绪，禁止照抄单条公告。"
        "区分隔夜美股对照与本地初动，策略集中出现不能替代独立消息。标明数据日期，缺失直说。严守仓位上限，禁止修改评级、价位、代码或建议买入被否决标的。"
        "对每只股票提炼催化与主线、结构和低吸止损、席位与竞价验证、唯一致命反证。只输出对象："
        '{"brief_title":"标题","market_thesis":"市场判断","sector_playbook":"主线剧本","watch_triggers":"观察触发条件",'
        '"refinements":[{"symbol":"代码","summary":"结论","extra_risk":"反证","four_elements":'
        '{"core_catalyst":"","structure_entry":"","capital_verify":"","fatal_counterpoint":""}}]}'
    )
    content = dict(
        market_gate=market_gate,
        slot=json.loads(compact_tool_payload(context or {}, 6500)),
        picks=rows,
        catalysts=[{k: c.get(k) for k in ("title", "summary", "themes")} for c in catalysts[:8]],
    )
    usage = {}
    url, model, key = chain[0]
    text, _, _ = await call_openai_chat_metered(
        **route_metadata(chain[0]),
        base_url=url,
        model=model,
        api_key=key,
        temperature=0.25,
        timeout=llm_timeout(),
        bypass_request_guard=not user_id,
        fallback_routes=chain[1:],
        usage_out=usage,
        messages=[
            dict(role="system", content=prompt),
            dict(role="user", content=json.dumps(content, ensure_ascii=False, default=str)),
        ],
    )
    parsed = parse_report(text)
    by_sym = {p["symbol"]: p for p in picks}
    applied = False
    refs = parsed.get("refinements")
    for ref in refs if isinstance(refs, list) else []:
        if not isinstance(ref, dict) or not (p := by_sym.get(normalize_symbol(clean(ref.get("symbol"))))):
            continue
        if p["grade"] == "AVOID":
            continue
        if summary := clean(ref.get("summary")):
            p["conviction_summary"] = summary
            applied = True
        if risk := clean(ref.get("extra_risk"), 200):
            p["risk_counterpoints"].insert(0, risk)
        fields = ref.get("four_elements")
        if isinstance(fields, dict) and all(clean(fields.get(k)) for k in FIELDS):
            p["quant_facts"]["four_elements"] = {k: clean(fields[k], 240) for k in FIELDS}
            applied = True
    title = _brief_title(parsed.get("brief_title"), catalysts)
    sections = {k: clean(parsed.get(k), 800) for k in ("market_thesis", "sector_playbook", "watch_triggers")}
    sections["market_thesis"] = sections["market_thesis"] or clean(parsed.get("brief_summary"), 800)
    summary = "\n\n".join(v for v in sections.values() if v)
    if not applied and not summary:
        return OFFLINE
    if report is not None:
        report.update(**sections, truncated=bool(usage.get("truncated")))
    return f"大模型证据链研判({usage.get('model', model)})", tier.upper(), title or None, summary or None
