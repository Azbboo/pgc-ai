"""Validate proposed prose against the evidence for one subject at a time."""

import re
import unicodedata

from app.utils.market_symbols import normalize_symbol

from .catalyst_subjects import directory, qualified_event, unconfirmed_claim

# Market commentary is deliberately a limited language. A factual assertion
# outside it must quote a verified fragment for this subject, in the same order.
_COMMENT = re.compile(
    r"暂无独立消息|未见独立消息|暂无直接催化|暂无独立催化|中性观察|保持观察|仅供观察|谨慎观察|"
    r"若|如果|一旦|则|仍需|等待|关注|留意|观察|核验|确认|验证|出现|有待|继续|持续|能否|"
    r"市场|大盘|指数|盘面|主线|板块|题材|个股|方向|机会|短线|情绪|分歧|分化|共振|回暖|"
    r"资金|成交|量价|放量|缩量|量能|回流|流出|流入|承接|强势|走强|走弱|回落|修复|回踩|"
    r"前低|前高|高点|低点|上抬|结构|平台|趋势|支撑|压力|反弹|震荡|突破|跌破|反抽|"
    r"五日线|十日线|均线|风险|止损位|止损|失效|无效|条件|承压|仓位|控制|观望|"
    r"盘前|早盘|午后|盘中|盘后|收盘|开盘|竞价|观察|复盘|核对|简报|研判|判断|"
    r"有效|完整|和|的|与|、|及|后|再|但|看|是否|为主|等待|偏强|偏弱|偏多|偏空"
)
_CODE = re.compile(r"(?<!\d)(?:SH|SZ|BJ)?\d{6}(?:\.(?:SH|SZ|BJ))?(?!\d)", re.I)
_SEPARATORS = re.compile(r"[，,。！？!?；;：:\n、·]+")
_NEGATIVE = re.compile(r"减持|立案|亏损|警示|处罚|退市|利空|下调|暴跌|违约|停牌|下滑|不及预期")
_POSITIVE = re.compile(r"中标|获批|预增|回购|增持|利好|买入|翻倍|上调")
_NEGATION = re.compile(r"否认|澄清|并未|取消|终止|未|没有|不再|不会|并非|不属实|辟谣")
# These names can also be ordinary sectors in broad market commentary.
_SECTOR_TERMS = ("机器人", "半导体", "软件开发", "网络安全", "有色金属", "人工智能", "新能源")


def _compact(text):
    return re.sub(r"[\s\u200b-\u200f\ufeff]+", "", unicodedata.normalize("NFKC", str(text or "")))


def _build_pick_guards(db, picks, catalysts):
    _, names = directory(db)
    indexed = {c["catalyst_id"]: c for c in catalysts if c.get("catalyst_id")}
    for pick in picks:
        if name := _compact(pick.get("name")):
            names[name].add(pick["symbol"])
    guards = {}
    for pick in picks:
        sym = pick["symbol"]
        facts = pick["quant_facts"]
        cat = indexed.get(pick.get("catalyst_id")) if facts.get("has_catalyst_resonance") else None
        members = {normalize_symbol(s) for s in (cat or {}).get("candidate_symbols") or ()}
        direct = bool(
            cat
            and members == {sym}
            and cat.get("catalyst_scope", "ENTITY") == "ENTITY"
            and not unconfirmed_claim(cat.get("title"), cat.get("summary"))
        )
        guards[sym] = dict(
            symbol=sym,
            name=_compact(pick.get("name")),
            names=names,
            cat=cat if direct else {},
            ids=set((cat or {}).get("evidence_item_ids") or ()),
            industry=_compact(pick.get("industry")),
            capital=facts.get("capital_camps") or {},
        )
    return guards


def _identity(text, names):
    ids = {normalize_symbol(code) for code in _CODE.findall(text)}
    for name, syms in names.items():
        if name and name in text and not (name in _SECTOR_TERMS and name + "板块" in text):
            ids.update(syms)
    return ids


def _commentary(text, guard):
    if guard:
        text = text.replace(guard["symbol"], "").replace(guard["symbol"][:6], "")
        if guard["name"]:
            text = text.replace(guard["name"], "")
        if guard["industry"]:
            text = text.replace(guard["industry"], "")
        if guard["capital"].get("three_day_buy") is True:
            text = text.replace("机构买入", "")
    else:
        for sector in _SECTOR_TERMS:
            text = text.replace(sector, "")
    return not _COMMENT.sub("", text)


def _grounded(clause, guard, linked):
    if not guard:
        return False
    cat = guard["cat"]
    if not cat or not guard["ids"] or _NEGATION.search(clause):
        return False
    if any(qualified_event(cat.get(k) or "") for k in ("title", "summary")):
        return False
    if cat.get("direction") == "BEAR" and _POSITIVE.search(clause):
        return False
    if cat.get("direction") == "BULL" and _NEGATIVE.search(clause):
        return False
    for key in ("title", "summary"):
        for source in _SEPARATORS.split(_compact(cat.get(key))):
            if not source or _NEGATION.search(source):
                continue
            if linked and clause == source and len(clause) >= 2:
                return True
            # Older completions provide an event label in the four-element
            # review without repeating the ids. Only allow a verified label.
            label = clause.removesuffix("与板块共振")
            if (
                label in ("中标", "回购", "获批", "预增")
                and label in source
                and cat.get("direction") == "BULL"
            ):
                return True
    return False


def _narrative_ok(text, guard, *, linked=False):
    text = _compact(text)
    if not text or _identity(text, guard["names"]) - {guard["symbol"]}:
        return False
    return all(_commentary(c, guard) or _grounded(c, guard, linked) for c in _SEPARATORS.split(text) if c)


def _section_ok(text, guards):
    if not text:
        return True
    text = _compact(text)
    # Section fields have no separate evidence ids. Require a single explicit
    # subject and an exact source fragment for claims, including later sentences.
    names = next(iter(guards.values()))["names"] if guards else {}
    ids = _identity(text, names)
    if len(ids) > 1 or ids - guards.keys():
        return False
    if ids:
        return _narrative_ok(text, guards[next(iter(ids))], linked=True)
    return all(_commentary(c, None) for c in _SEPARATORS.split(text) if c)
