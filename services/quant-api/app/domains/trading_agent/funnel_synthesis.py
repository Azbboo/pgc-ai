"""Stage four writes narrative only. Identity, grades and prices remain deterministic."""

from __future__ import annotations

import json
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
from app.domains.cross_market.subtheme_catalog import BY_CODE, display_text, match_codes
from app.domains.market.minute_quotes import minute_snapshot
from app.domains.trading_agent.mapper_service import (
    _CODE_RE,
    _get_directory_index,
    map_text_to_atlas_tracks,
)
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
_UNSUPPORTED_NEWS_RE = re.compile(
    r"研报|公告|中标|重大合同|业绩预增|业绩大增|签单|收购|重组|获批|立案|减持|回购|涨价催化|消息催化|政策催化|维持买入|目标价"
)
_BULL_CUES = ("强烈看好", "积极买入", "核心利好", "利好催化")
_REG_BEAR_CUES = ("立案调查", "退市风险", "收到警示函", "大股东减持")
_GENERIC_TERMS = frozenset({
    "市场", "情绪", "板块", "主线", "共振", "分歧", "回流", "观察", "承接", "资金", "机构", "游资",
    "成交", "放量", "缩量", "回踩", "涨停", "跌停", "龙头", "趋势", "风险", "机会", "走势", "短线",
    "中线", "大盘", "指数", "个股", "股票", "公司", "业务", "表现", "逻辑", "预期", "支撑", "压力",
    "突破", "反弹", "回落", "修复", "加速", "博弈", "验证", "核验", "无效", "失效", "跌破", "低点",
    "高点", "盘面", "驱动", "消息", "催化", "题材", "热点", "强势", "低吸", "接力", "观察条件",
    "盘面主线驱动", "暂无独立消息", "主线题材", "公告订单", "政策催化", "海外映射", "利空排雷",
})
_CN_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{3,8}")
_SENTENCE_SPLIT_RE = re.compile(r"[。！？!?；;\n]+")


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


def _catalyst_terms(cat: dict) -> set[str]:
    if not cat or cat.get("event_type") == "盘面主线驱动":
        return set()
    title = clean(cat.get("title"), 160)
    summary = clean(cat.get("summary"), 500)
    blob = f"{title} {summary}"
    terms: set[str] = set()
    for code in match_codes(blob):
        if code in BY_CODE:
            terms.add(BY_CODE[code].name)
    for m in map_text_to_atlas_tracks(blob):
        if m.get("track_name"):
            terms.add(m["track_name"])
        for kw in m.get("matched_keywords") or ():
            if isinstance(kw, str) and len(kw.strip()) >= 2:
                terms.add(kw.strip())
    for t in cat.get("themes") or ():
        if isinstance(t, str) and len(t.strip()) >= 2:
            terms.add(t.strip())
    # Extract distinctive domain noun phrases from the catalyst title.
    stripped = re.sub(
        r"研报|公告|发布|催化|带动|提振|影响|扩产|扩张|产能|业绩|合同|订单|中标|减持|立案|预期|维持买入|首次覆盖|目标价|公司|股份|科技|集团|有限",
        " ",
        title,
    )
    for tok in _CN_TOKEN_RE.findall(stripped):
        if tok not in _GENERIC_TERMS:
            terms.add(tok)
    return {t for t in terms if len(t) >= 2 and t not in _GENERIC_TERMS}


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


def _build_pick_guards(db, picks, catalysts):
    _, name_pairs = _get_directory_index(db)
    sym_to_name = {sym: nm for nm, sym in name_pairs}
    dir_names = [nm for nm, _ in name_pairs if len(nm) >= 3]
    by_id = {cid: c for c in catalysts if (cid := c.get("catalyst_id"))}
    cat_terms = {cid: _catalyst_terms(c) for cid, c in by_id.items()}
    cat_entities: dict[str, set[str]] = {}
    for cid, c in by_id.items():
        blob = f"{c.get('title', '')} {c.get('summary', '')}"
        ents = {sym_to_name[n] for s in c.get("candidate_symbols") or () if (n := normalize_symbol(s)) in sym_to_name}
        ents.update(nm for nm in dir_names if nm in blob)
        cat_entities[cid] = ents

    all_pick_names = {p["symbol"]: clean(p.get("name"), 40) for p in picks}
    guards: dict[str, dict] = {}
    for p in picks:
        sym, own_name = p["symbol"], all_pick_names[p["symbol"]]
        facts = p.get("quant_facts") or {}
        has_res = bool(facts.get("has_catalyst_resonance"))
        own_cat = by_id.get(p.get("catalyst_id") or "") if has_res else None
        own_ev_ids = set((own_cat or {}).get("evidence_item_ids") or ())
        own_blob = " ".join([
            own_name, clean(p.get("industry"), 40), clean(facts.get("resonance_sector"), 40),
            " ".join(str(x) for x in (facts.get("concepts") or ())),
            " ".join(str(x) for x in (p.get("risk_counterpoints") or ())),
            *(
                [clean(own_cat.get("title"), 160), clean(own_cat.get("summary"), 500), " ".join(str(x) for x in (own_cat.get("themes") or ()))]
                if own_cat
                else []
            ),
        ])
        foreign_names = {nm for s, nm in all_pick_names.items() if s != sym and len(nm) >= 2}
        foreign_terms: set[str] = set()
        for cid, c in by_id.items():
            if (own_cat and cid == own_cat.get("catalyst_id")) or (own_ev_ids and c.get("evidence_item_ids") and own_ev_ids.issuperset(c["evidence_item_ids"])):
                continue
            foreign_names.update(nm for nm in cat_entities.get(cid, ()) if nm != own_name)
            foreign_terms.update(t for t in cat_terms.get(cid, ()) if t not in own_blob)
        guards[sym] = {
            "own_name": own_name, "own_code": sym.split(".")[0], "own_cat": own_cat or {},
            "own_ev_ids": own_ev_ids, "own_blob": own_blob, "allow_news": has_res,
            "foreign_names": foreign_names, "foreign_terms": foreign_terms, "dir_names": dir_names,
        }
    return guards


def _narrative_ok(text: str, guard: dict, *, check_news: bool = True) -> bool:
    if not text:
        return False
    own_code, own_name, own_blob = guard["own_code"], guard["own_name"], guard["own_blob"]
    if any(code != own_code for code in _CODE_RE.findall(text)):
        return False
    if any(nm and nm != own_name and nm in text for nm in guard["foreign_names"]):
        return False
    if any(nm != own_name and nm in text and nm not in own_blob for nm in guard["dir_names"]):
        return False
    if any(term in text for term in guard["foreign_terms"]):
        return False
    if check_news and not guard["allow_news"] and _UNSUPPORTED_NEWS_RE.search(text):
        if not any(m.group(0) in own_blob for m in _UNSUPPORTED_NEWS_RE.finditer(text)):
            return False
    direction = guard["own_cat"].get("direction")
    if direction == "BEAR" and any(cue in text for cue in _BULL_CUES):
        return False
    if direction == "BULL" and any(cue in text and cue not in own_blob for cue in _REG_BEAR_CUES):
        return False
    return True


def _section_ok(text: str, guards: dict[str, dict]) -> bool:
    if not text or not guards:
        return True
    for sentence in _SENTENCE_SPLIT_RE.split(text):
        if not sentence.strip():
            continue
        for guard in guards.values():
            nm, code = guard["own_name"], guard["own_code"]
            if (nm and len(nm) >= 2 and nm in sentence) or (code and code in sentence):
                if any(fn in sentence for fn in guard["foreign_names"] if fn and fn != nm):
                    return False
                if any(term in sentence for term in guard["foreign_terms"]):
                    return False
                if not guard["allow_news"] and _UNSUPPORTED_NEWS_RE.search(sentence):
                    return False
    return True


async def _optional_llm_refine_picks(
    db, picks, catalysts, market_gate, *,
    tier="reasoning", user_id=None, settings=None, context=None, report=None, diag=None,
):
    for p in picks:
        if p.get("_has_hard_veto") or p.get("has_hard_veto") or p["quant_facts"].get("has_hard_veto"):
            p.update(grade="AVOID", auto_sync_eligible=False)

    def _skip(reason: str):
        _record_diag(diag, attempted=False, skip_reason=reason, latency_ms=0, status_str="", engine_mode="", model_name="", prompt_tokens=0, completion_tokens=0)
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
            {"catalyst_id": own_cat["catalyst_id"], "title": own_cat["title"], "summary": own_cat["summary"],
             "direction": own_cat.get("direction", "BULL"), "evidence_item_ids": own_cat.get("evidence_item_ids") or []}
            if own_cat
            else {"catalyst_id": p.get("catalyst_id") or "", "status": "暂无独立消息", "evidence_item_ids": []}
        )
        rows.append(dict(
            symbol=p["symbol"], name=p["name"], grade=p["grade"],
            has_hard_veto=p.get("_has_hard_veto") or p["grade"] == "AVOID",
            approved_evidence=approved_ev,
            facts=json.loads(compact_tool_payload(facts, 2600)),
            levels={k: p.get(k) for k in ("strike_low", "strike_high", "stop_price", "target_price")},
        ))
    prompt = (
        "你是A股实战主裁。按时段任务，基于给定事实用纯股民中文写战报。标题综合主线和情绪，禁止照抄单条公告。"
        "严格区分市场宏观背景(catalysts/slot.events)与逐股获准证据(picks[].approved_evidence)：严禁将他股公告、他股研报或全局新闻归因给无独立催化的个股；无独立催化须明示暂无独立消息。"
        "区分隔夜美股对照与本地初动，策略集中出现不能替代独立消息。标明数据日期，缺失直说。严守仓位上限，禁止修改评级、价位、代码或建议买入被否决标的。"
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
    try:
        text, p_tok, c_tok = await call_openai_chat_metered(
            **route_metadata(chain[0]), base_url=url, model=model, api_key=key, temperature=0.25,
            timeout=llm_timeout(), bypass_request_guard=not user_id, fallback_routes=chain[1:], usage_out=usage,
            messages=[dict(role="system", content=prompt), dict(role="user", content=json.dumps(content, ensure_ascii=False, default=str))],
        )
    except Exception:
        elapsed_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))
        st, em, mn = _classify_terminal_failure(usage, model)
        _record_diag(diag, attempted=True, status_str=st, engine_mode=em, model_name=mn, prompt_tokens=0, completion_tokens=0, latency_ms=elapsed_ms, content_degraded=False, attempts=usage.get("attempts") or [])
        return OFFLINE
    finally:
        reset_last_llm_usage()
    elapsed_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))

    if text is None:
        prov_p, prov_c = int(usage.get("provider_prompt_tokens") or 0), int(usage.get("provider_completion_tokens") or 0)
        if usage.get("provider_usage") is True and (prov_p + prov_c) > 0:
            mn = str(usage.get("model") or model)
            _record_diag(diag, attempted=True, status_str="OK", engine_mode=f"大模型证据链研判({mn})"[:32], model_name=mn, prompt_tokens=prov_p, completion_tokens=prov_c, latency_ms=elapsed_ms, content_degraded=True, attempts=usage.get("attempts") or [])
        else:
            st, em, mn = _classify_terminal_failure(usage, model)
            _record_diag(diag, attempted=True, status_str=st, engine_mode=em, model_name=mn, prompt_tokens=0, completion_tokens=0, latency_ms=elapsed_ms, content_degraded=False, attempts=usage.get("attempts") or [])
        return OFFLINE

    parsed = parse_report(text)
    guards = _build_pick_guards(db, picks, catalysts) if picks else {}
    by_sym = {p["symbol"]: p for p in picks}
    applied = False
    refs = parsed.get("refinements")
    for ref in refs if isinstance(refs, list) else []:
        if not isinstance(ref, dict) or not (p := by_sym.get(normalize_symbol(clean(ref.get("symbol"))))) or p["grade"] == "AVOID":
            continue
        guard = guards[p["symbol"]]
        if (ref_cid := clean(ref.get("catalyst_id"), 64)) and ref_cid != p.get("catalyst_id"):
            continue
        if isinstance(ref_ev := ref.get("evidence_item_ids"), list):
            clean_ev = [str(x).strip() for x in ref_ev if isinstance(x, str) and x.strip()]
            if clean_ev and not set(clean_ev).issubset(guard["own_ev_ids"]):
                continue
        if (summary_txt := clean(ref.get("summary"))) and _narrative_ok(summary_txt, guard):
            p["conviction_summary"] = summary_txt
            applied = True
        if (risk_txt := clean(ref.get("extra_risk"), 200)) and _narrative_ok(risk_txt, guard, check_news=False):
            p["risk_counterpoints"].insert(0, risk_txt)
        fields = ref.get("four_elements")
        if isinstance(fields, dict) and all(clean(fields.get(k)) for k in FIELDS):
            cleaned_fe = {k: clean(fields[k], 240) for k in FIELDS}
            if all(_narrative_ok(cleaned_fe[k], guard, check_news=(k == "core_catalyst")) for k in FIELDS):
                p["quant_facts"]["four_elements"] = cleaned_fe
                applied = True
    title = _brief_title(parsed.get("brief_title"), catalysts)
    if title and not _section_ok(title, guards):
        title = ""
    sections = {k: clean(parsed.get(k), 800) for k in ("market_thesis", "sector_playbook", "watch_triggers")}
    sections["market_thesis"] = sections["market_thesis"] or clean(parsed.get("brief_summary"), 800)
    for k, val in list(sections.items()):
        if val and not _section_ok(val, guards):
            sections[k] = ""
    summary = "\n\n".join(v for v in sections.values() if v)
    delivered_model = str(usage.get("model") or model)
    if not applied and not summary:
        has_prov = usage.get("provider_usage") is True
        billed_p = int(usage.get("provider_prompt_tokens") or 0) if "provider_usage" in usage else p_tok
        billed_c = int(usage.get("provider_completion_tokens") or 0) if "provider_usage" in usage else c_tok
        if (has_prov or "provider_usage" not in usage) and (billed_p + billed_c) > 0:
            _record_diag(diag, attempted=True, status_str="OK", engine_mode=f"大模型证据链研判({delivered_model})"[:32], model_name=delivered_model, prompt_tokens=billed_p, completion_tokens=billed_c, latency_ms=elapsed_ms, content_degraded=True, attempts=usage.get("attempts") or [])
        else:
            _record_diag(diag, attempted=True, status_str="ERROR", engine_mode="量化规则视图·空回复", model_name=delivered_model, prompt_tokens=0, completion_tokens=0, latency_ms=elapsed_ms, content_degraded=True, attempts=usage.get("attempts") or [])
        return OFFLINE
    if report is not None:
        report.update(**sections, truncated=bool(usage.get("truncated")))
    engine_label = f"大模型证据链研判({delivered_model})"
    _record_diag(diag, attempted=True, status_str="OK", engine_mode=engine_label[:32], model_name=delivered_model, prompt_tokens=p_tok, completion_tokens=c_tok, latency_ms=elapsed_ms, content_degraded=False, attempts=usage.get("attempts") or [])
    return engine_label, tier.upper(), title or None, summary or None
