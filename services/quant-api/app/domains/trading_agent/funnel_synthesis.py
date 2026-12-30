"""Stage four writes narrative only. Identity, grades and prices remain deterministic."""

from __future__ import annotations

import inspect
import json
import logging
import re
import time
import unicodedata

from app.domains.copilot.llm_gateway import (
    LENGTH_NOTE,
    call_openai_chat_metered,
    llm_timeout,
    reset_last_llm_usage,
)
from app.domains.copilot.metering import is_current_request_llm_allowed, should_degrade_llm_for_budget
from app.domains.cross_market.subtheme_catalog import display_text
from app.domains.market.minute_quotes import minute_snapshot
from app.services.llm_config_service import resolve_llm_route_chain
from app.services.llm_route import route_metadata
from app.services.market_data_service import normalize_symbol

from .catalyst_subjects import directory
from .catalyst_validator import _build_pick_guards, _narrative_ok, _section_ok
from .fact_grounded_validator import strict_object
from .tool_readers_structure import (
    capital_evidence,
    compact_tool_payload,
    load_camps,
    stock_structure,
    tail_snapshot,
)

OFFLINE = ("量化规则视图", "ENGINE_B", None, None)
FIELDS = ("core_catalyst", "structure_entry", "capital_verify", "fatal_counterpoint")
logger = logging.getLogger(__name__)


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
            + ("，仅观察" if veto else f"，观察 {p['strike_low']}–{p['strike_high']} 元，失效 {p['stop_price']} 元"),
            capital_verify="；".join(capital)[:220] or "暂缺同日席位与竞价证据",
            fatal_counterpoint=p["risk_counterpoints"][0] if veto else f"跌破 {p['stop_price']} 元则观察条件失效",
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
            if title.startswith(announcement) and (len(announcement) >= 20 or len(announcement) >= 0.65 * len(title)):
                return ""
    return shown


def _classify_terminal_failure(usage: dict, default_model: str) -> tuple[str, str, str]:
    status_code = usage.get("status_code")
    error_code = str(usage.get("error_code") or "")
    reason_code = str(usage.get("reason_code") or "")
    model = str(usage.get("model") or default_model or "")
    if status_code == 403:
        return "ERROR", "量化规则视图·403", model
    if status_code == 401:
        return "ERROR", "量化规则视图·401", model
    if status_code == 429 or error_code == "rate_limit":
        return "RATE_LIMITED", "量化规则视图·限流", model
    if error_code == "timeout" or reason_code == "timeout" or status_code in (408, 504):
        return "ERROR", "量化规则视图·超时", model
    if error_code == "network_error":
        return "ERROR", "量化规则视图·网络异常", model
    if isinstance(status_code, int) and status_code >= 500:
        return "ERROR", "量化规则视图·服务异常", model
    return "ERROR", "量化规则视图·异常", model


def _record_diag(diag: dict | None, **fields) -> None:
    if diag is not None:
        diag.update(**fields)


def _finish_usage(diag, usage, model, elapsed, delivered, p_tok, c_tok, degraded):
    attempts = []
    legs = []
    for item in usage.get("attempts") or []:
        attempt = {k: item.get(k) for k in ("model", "status_code", "provider_usage", "used_llm",
                   "prompt_tokens", "completion_tokens", "total_tokens", "error_code", "latency_ms")}
        attempt["content_accepted"] = bool(item.get("used_llm") and delivered)
        attempts.append(attempt)
        if item.get("provider_usage"):
            legs.append(attempt)
    if not attempts and (usage.get("provider_usage") or ("provider_usage" not in usage and (p_tok or c_tok))):
        legs.append(dict(model=usage.get("model") or model,
                         prompt_tokens=usage.get("provider_prompt_tokens", p_tok),
                         completion_tokens=usage.get("provider_completion_tokens", c_tok),
                         total_tokens=usage.get("provider_total_tokens", 0)))
    prompt = completion = total = 0
    for leg in legs:
        p = max(0, int(leg.get("prompt_tokens") or 0))
        c = max(0, int(leg.get("completion_tokens") or 0))
        prompt += p
        completion += c
        total += max(p+c, int(leg.get("total_tokens") or 0))
    if legs or delivered:
        name = str((usage.get("model") if delivered else legs[-1]["model"]) or model)
        status, engine = "OK", f"大模型证据链研判({name})"
    else:
        status, engine, name = _classify_terminal_failure(usage, model)
    fields = dict(
        attempted=True,
        total_tokens=total,
        usage_degraded=total > prompt + completion,
        status_str=status,
        engine_mode=engine[:32],
        model_name=name,
        prompt_tokens=prompt,
        completion_tokens=completion,
        latency_ms=elapsed,
        content_degraded=degraded,
        attempts=attempts,
        usage_legs=legs,
    )
    try:
        _record_diag(diag, **fields)
    except Exception:
        if diag is not None:
            diag.update(fields)
        logger.warning("daily_briefing diagnostic_failed")
    return engine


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
    diag=None,
    frozen=None,
    before_call=None,
):
    for p in picks:
        if p.get("_has_hard_veto") or p.get("has_hard_veto") or p["quant_facts"].get("has_hard_veto"):
            p.update(grade="AVOID", auto_sync_eligible=False)

    def _skip(reason: str):
        _record_diag(
            diag,
            attempted=False,
            skip_reason=reason,
            latency_ms=0,
            status_str="",
            engine_mode="",
            model_name="",
            prompt_tokens=0,
            completion_tokens=0,
        )
        return OFFLINE

    if (not picks and not context) or (context or {}).get("offline_only"):
        return _skip("offline" if (context or {}).get("offline_only") else "empty")
    chain = resolve_llm_route_chain(tier, settings=settings, db=db)
    if not chain or not any(key for _, _, key in chain):
        return _skip("no_api_key")
    if user_id:
        if not is_current_request_llm_allowed():
            return _skip("quota_budget")
    elif should_degrade_llm_for_budget(db, plan_code="vip", is_background=True, settings=settings)[0]:
        return _skip("quota_budget")

    by_id = {cid: c for c in catalysts if (cid := c.get("catalyst_id"))}
    rows = []
    for p in picks:
        facts = p["quant_facts"]
        own_cat = by_id.get(p.get("catalyst_id") or "") if facts.get("has_catalyst_resonance") else None
        approved_ev = (
            {
                "scope": own_cat.get("catalyst_scope"),
                "catalyst_id": own_cat["catalyst_id"],
                "title": own_cat["title"],
                "summary": own_cat["summary"],
                "direction": own_cat.get("direction", "BULL"),
                "evidence_item_ids": own_cat.get("evidence_item_ids") or [],
            }
            if own_cat
            else {"catalyst_id": p.get("catalyst_id") or "", "status": "暂无独立消息", "evidence_item_ids": []}
        )
        rows.append(
            dict(
                symbol=p["symbol"],
                name=p["name"],
                grade=p["grade"],
                has_hard_veto=p.get("_has_hard_veto") or p["grade"] == "AVOID",
                approved_evidence=approved_ev,
                facts=json.loads(compact_tool_payload(facts, 2600)),
                levels={k: p.get(k) for k in ("strike_low", "strike_high", "stop_price", "target_price")},
            )
        )
    prompt = (
        "你是A股实战主裁。按时段任务，基于给定事实用纯股民中文写战报。标题综合主线和情绪，禁止照抄单条公告。"
        "严格区分市场宏观背景(catalysts/slot.events)与逐股获准证据(picks[].approved_evidence)：严禁将他股公告、他股研报或全局新闻归因给无独立催化的个股；无独立催化须明示暂无独立消息。"
        "区分隔夜美股对照与本地初动，策略集中出现不能替代独立消息。数据日期由服务端标注，缺失直说。严守仓位上限，禁止修改评级、价位、代码或建议买入被否决标的。"
        "对每只股票提炼催化与主线、结构和低吸止损、席位与竞价验证、唯一致命反证。只输出对象："
        '{"brief_title":"标题","market_thesis":"市场判断","sector_playbook":"主线剧本","watch_triggers":"观察触发条件",'
        '"refinements":[{"symbol":"代码","catalyst_id":"获准催化ID","evidence_item_ids":[],"summary":"结论","extra_risk":"反证","four_elements":'
        '{"core_catalyst":"","structure_entry":"","capital_verify":"","fatal_counterpoint":""}}]}'
    )
    content = dict(
        market_gate=market_gate,
        slot=json.loads(compact_tool_payload(context or {}, 6500)),
        picks=rows,
        catalysts=[{k: c.get(k) for k in ("title", "summary", "themes")} for c in catalysts[:8]],
    )
    usage: dict = {}
    url, model, key = chain[0]
    t0 = time.perf_counter()
    text, p_tok, c_tok = None, 0, 0
    if before_call:
        before_call()
    try:
        params = inspect.signature(call_openai_chat_metered).parameters
        accepts_usage = "usage_out" in params or any(p.kind == p.VAR_KEYWORD for p in params.values())
        text, p_tok, c_tok = await call_openai_chat_metered(
            **route_metadata(chain[0]),
            base_url=url,
            model=model,
            api_key=key,
            temperature=0.25,
            timeout=llm_timeout(),
            bypass_request_guard=not user_id,
            fallback_routes=chain[1:],
            **({"usage_out": usage} if accepts_usage else {}),
            messages=[
                dict(role="system", content=prompt),
                dict(role="user", content=json.dumps(content, ensure_ascii=False, default=str)),
            ],
        )
    except Exception:
        logger.warning("daily_briefing call_failed")
    finally:
        reset_last_llm_usage()
    elapsed = max(0, round((time.perf_counter() - t0) * 1000))
    accepted = None
    if text:
        try:
            day = (context or {}).get("trade_date") or market_gate.get("trade_date")
            accepted = _apply_report(db, picks, catalysts, text, report, usage, frozen=frozen, trade_date=day)
        except Exception:
            # Validation is local. A broken response must never restart the external chain.
            logger.warning("daily_briefing validation_failed")
    if usage.get("reason_code") in ("quota_budget", "no_api_key") and not usage.get("attempts"):
        return _skip(usage["reason_code"])
    received = bool(text) or any(a.get("status_code") == 200 for a in usage.get("attempts", ()))
    degraded = received and (not accepted or accepted[2])
    engine = _finish_usage(diag, usage, model, elapsed, accepted is not None, p_tok, c_tok, degraded)
    _record_diag(
        diag,
        http_status=usage.get("status_code") if "status_code" in usage else (200 if received else None),
        provider_usage=bool(
            usage.get("provider_usage") or any(a.get("provider_usage") for a in usage.get("attempts", []))
        ),
        content_accepted=bool(accepted),
        reject_reason_codes=usage.get("reject_reason_codes")
        or (["PARTIAL_REJECTION" if accepted else "NO_VALID_CONTENT"] if degraded else []),
    )
    if not accepted:
        return OFFLINE
    return engine, tier.upper(), accepted[0], accepted[1]


def _apply_report(db, picks, catalysts, text, report, usage, *, frozen=None, trade_date=None):
    trade_date = (frozen or {}).get("trade_date") or trade_date
    if usage.get("truncated"):
        usage["reject_reason_codes"] = ["TRUNCATED"]
        return None
    parsed = strict_object(text)
    if set(parsed) - {
        "brief_title",
        "market_thesis",
        "sector_playbook",
        "watch_triggers",
        "brief_summary",
        "refinements",
    }:
        raise ValueError("UNKNOWN_FIELD")
    guards = _build_pick_guards(db, picks, catalysts, frozen=frozen, trade_date=trade_date) if picks else {}
    names = frozen["names"] if frozen else next(iter(guards.values()))["names"] if guards else directory(db)[1]
    by_sym = {p["symbol"]: p for p in picks}
    updates, rejected = {}, False
    refs = parsed.get("refinements")
    if "refinements" in parsed and not isinstance(refs, list):
        raise ValueError("BAD_REFINEMENTS")
    seen = set()
    for ref in refs or []:
        if isinstance(ref, dict) and type(ref.get("symbol")) is not str:
            raise ValueError("BAD_SYMBOL")
        if (
            not isinstance(ref, dict)
            or not (p := by_sym.get(normalize_symbol(clean(ref.get("symbol")))))
            or p["grade"] == "AVOID"
        ):
            rejected = True
            continue
        if set(ref) - {"symbol", "catalyst_id", "evidence_item_ids", "summary", "extra_risk", "four_elements"}:
            rejected = True
            continue
        if p["symbol"] in seen:
            raise ValueError("DUPLICATE_REFINEMENT")
        seen.add(p["symbol"])
        guard = guards[p["symbol"]]
        cid, ids = ref.get("catalyst_id"), ref.get("evidence_item_ids")
        if ("catalyst_id" in ref and cid != p.get("catalyst_id")) or (
            "evidence_item_ids" in ref
            and (not isinstance(ids, list) or not all(isinstance(i, str) and i in guard["ids"] for i in ids))
        ):
            rejected = True
            continue
        linked = bool(cid and ids and set(ids) == guard["ids"])
        changes = updates.setdefault(p["symbol"], {})
        previous, rejected = rejected, False
        for key, limit in (("summary", 400), ("extra_risk", 200)):
            if ref.get(key) and (type(ref[key]) is not str or len(ref[key]) > limit):
                rejected = True
                continue
            if val := clean(ref.get(key), limit):
                if _narrative_ok(val, guard, linked=linked):
                    changes[key] = val
                else:
                    rejected = True
        if isinstance(fields := ref.get("four_elements"), dict):
            proposed = {k: clean(fields.get(k), 240) for k in FIELDS}
            if (
                set(fields) == set(FIELDS)
                and all(isinstance(v, str) and len(v) <= 240 for v in fields.values())
                and all(_narrative_ok(v, guard, linked=linked) for v in proposed.values())
            ):
                changes["four_elements"] = proposed
            else:
                rejected = True
        if rejected:
            changes.clear()
        rejected |= previous
    title = _brief_title(parsed.get("brief_title"), catalysts)
    if title and (
        not isinstance(parsed["brief_title"], str)
        or len(parsed["brief_title"]) > 120
        or not _section_ok(title, guards, names, trade_date)
    ):
        title, rejected = "", True
    sections = {k: clean(parsed.get(k), 800) for k in ("market_thesis", "sector_playbook", "watch_triggers")}
    sections["market_thesis"] = sections["market_thesis"] or clean(parsed.get("brief_summary"), 800)
    for k, val in sections.items():
        if val and (
            not isinstance(parsed.get(k, parsed.get("brief_summary")), str)
            or len(parsed.get(k, parsed.get("brief_summary", ""))) > 800
            or not _section_ok(val, guards, names, trade_date)
        ):
            sections[k], rejected = "", True
    summary = "\n\n".join(v for v in sections.values() if v)
    if not any(updates.values()) and not summary:
        return None
    if trade_date and summary and str(trade_date) not in summary:
        summary = f"数据日期 {trade_date}\n{summary}"
    for symbol, changes in updates.items():
        pick = by_sym[symbol]
        if "summary" in changes:
            pick["conviction_summary"] = changes["summary"]
        if "extra_risk" in changes:
            pick["risk_counterpoints"].insert(0, changes["extra_risk"])
        if "four_elements" in changes:
            pick["quant_facts"]["four_elements"] = changes["four_elements"]
    if report is not None:
        report.update(**sections, truncated=bool(usage.get("truncated")))
    return title or None, summary or None, rejected
