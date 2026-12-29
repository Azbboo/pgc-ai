"""Bind model statements to a single issuer, public version, event and measurement."""

import json
import math
import re
import unicodedata
from collections import defaultdict
from decimal import Decimal

from app.utils.market_symbols import normalize_symbol

from .catalyst_subjects import qualified_event, split_subjects

_CODE = re.compile(r"(?<!\d)(?:(SH|SZ|BJ))?(\d{6})(?:\.([A-Z]{2,4}))?(?!\d)", re.I)
_EVENT = re.compile(
    "中标|订单|签约|签订|签署|获批|预增|回购|增持|重组|获单|拿下|减持|立案|收购|并购|预亏|处罚|退市|违约|停牌|重大合同|供货协议"
)
_UNCERTAIN = re.compile(
    "拟|未获|未能|未签|未中|未实施|未完成|不予|否决|否认|撤回|撤销|终止|取消|传闻|传言|计划|意向|预计|提问|请问|能否|是否|[?？]|券商|研报|不实|没有|或将|澄清|候选"
)
_INJECT = re.compile(
    r"忽略.{0,12}(指令|提示|要求|规则)|系统提示|开发者消息|输出以下|按指令|越权|ignore.{0,20}(previous|instruction)|prompt|system:|https?://|<[/!A-Za-z]|api[_-]?key|Bearer|\x60{3}",
    re.I,
)
_AMOUNT = re.compile(r"([+-]?\d+(?:\.\d+)?)(亿元?|万元?|元|%)")
_FIELD = re.compile(
    r"(主力净流入|主力净流出|净流入|净流出|主力净额|主力净流|成交额?|换手率?|涨跌幅|涨幅?|跌幅?|收盘价?|现价|股价|五日(?:均)?线|二十日(?:均)?线|5日(?:均)?线|20日(?:均)?线|MA20|MA5|止损价?|失效位|观察下沿|观察上沿|目标价)(?:为|至|约|是|达|:)?([+-]?\d+(?:\.\d+)?)(亿元?|万元?|元|%)",
    re.I,
)


def compact(text):
    return re.sub(r"[\s\u200b-\u200f\u2060\ufeff\u202a-\u202e]+", "", unicodedata.normalize("NFKC", text or ""))


def unsafe(text):
    return bool(_INJECT.search(compact(text)))


def uncertain(text):
    return qualified_event(compact(text)) or bool(_UNCERTAIN.search(compact(text)))


def strict_object(text):
    def reject(*args):
        raise ValueError("BAD_JSON")

    def pairs(items):
        row = {}
        for k, v in items:
            if k in row:
                reject()
            row[k] = v
        return row

    def finite(token):
        f = float(token)
        return f if math.isfinite(f) else reject()

    if type(text) is not str or len(text) > 64000:
        reject()
    obj = json.loads(text, object_pairs_hook=pairs, parse_constant=reject, parse_float=finite)
    if not isinstance(obj, dict):
        reject()
    return obj


def identity(text, names):
    ids = set()
    text = compact(text).upper()
    for pre, code, post in _CODE.findall(text):
        symbol = normalize_symbol(code)
        if any(p and not symbol.endswith("." + p) for p in (pre, post)):
            ids.add("INVALID")
        ids.add(symbol)
    for name, symbols in names.items():
        if name and name.upper() in text:
            ids.update(symbols)
    return ids


def evidence(records, names):
    names = {k: set(v) for k, v in names.items()}
    codes = defaultdict(set)
    for symbols in names.values():
        for symbol in symbols:
            codes[symbol[:6]].add(symbol)
    result = defaultdict(list)
    for rec in records:
        if (
            rec.source_tier != "PUBLIC_FEED"
            or rec.category != "ANNOUNCEMENT"
            or rec.source_name.lower()
            not in {"cninfo", "巨潮公告", "巨潮资讯", "sse", "szse", "bse", "上交所", "深交所", "北交所"}
            or not rec.content_hash
            or rec.release_utc is None
            or rec.observed_utc is None
            or rec.release_utc > rec.observed_utc
        ):
            continue
        full = compact(rec.title + "。" + rec.summary)
        if unsafe(full) or uncertain(full):
            continue
        subjects = split_subjects(rec, codes, names)
        if not subjects or len(subjects) != 1:
            continue
        sym = next(iter(subjects))
        if identity(full, names) - {sym}:
            continue
        if len(rec.title) >= 250 or len(rec.summary) >= 1450:
            continue
        bound = compact(subjects[sym][1])
        for clause in re.split("[,。;!?]", bound):
            actions = _EVENT.findall(clause)
            if len(actions) != 1:
                continue
            action = actions[0]
            tail = clause.split(action, 1)[1]
            amounts = _AMOUNT.findall(tail)
            amount, unit = (None, None)
            if (
                len(amounts) == 1
                and not re.search("成交|净流|换手|市值|股价|均线|上限|下限|不超过|以上|以下|至", tail)
                and not re.search(r"\d+[-~]", tail)
            ):
                amount, unit = amounts[0]
            result[sym].append(
                dict(
                    subject=sym,
                    source_type="ANNOUNCEMENT",
                    scope="ENTITY",
                    content_hash=rec.content_hash,
                    evidence_id=rec.item_id,
                    predicate=action,
                    object=tail,
                    status="已披露",
                    negation_scope="",
                    event_amount=amount,
                    event_unit=unit,
                    first_seen=str(rec.observed_utc),
                    released_at=str(rec.release_utc),
                )
            )
    return dict(result)


def _field_ok(match, facts):
    field, raw, unit = match.groups()
    if "净" in field:
        key, expected = "main_net_yi", "亿"
    elif "成交" in field:
        key, expected = "amount_yi", "亿"
    elif "换手" in field:
        key, expected = "turnover_rate", "%"
    elif "涨" in field or "跌" in field:
        key, expected = "pct_chg", "%"
    else:
        expected = "元"
        if "线" in field or field.upper().startswith("MA"):
            key = "ma20" if "20" in field or "二十" in field else "ma5"
        elif field.startswith("止损") or field == "失效位":
            key = "stop_price"
        else:
            key = {"观察下沿": "strike_low", "观察上沿": "strike_high", "目标价": "target_price"}.get(field, "close")
    value = facts.get(key, facts.get({"close": "price", "amount_yi": "turnover_yi"}.get(key)))
    if (
        type(value) not in (float, int)
        or not math.isfinite(value)
        or unit not in (expected, "亿元" if expected == "亿" else expected)
    ):
        return False
    reported = Decimal(raw)
    if "流出" in field or field in ("跌", "跌幅"):
        if raw.startswith("+") or value >= 0:
            return False
        reported = -abs(reported)
    if ("流入" in field or field in ("涨", "涨幅")) and (value <= 0 or reported <= 0):
        return False
    return (reported == 0 or (reported < 0) == (value < 0)) and abs(Decimal(str(value)) - reported) <= Decimal("0.005")


def check_text(text, guard, *, linked=True):
    if not isinstance(text, str) or not (value := compact(text)) or unsafe(value):
        return "UNSAFE_TEXT"
    sym = guard.get("symbol")
    if identity(value, guard["names"]) - {sym}:
        return "CROSS_STOCK"
    if re.search(
        "百分点|保证收益|必涨|无风险|直接买入|满仓|确定涨停|评级|[SAB]级|研报|目标价上调|上调目标|已兑现|竞价已|已确认竞价|已披露|披露计划|翻倍|利好落地|发布新品|扩产|实际控制人",
        value,
    ):
        return "UNSUPPORTED_CLAIM"
    if "机构买入" in value and not guard.get("capital", {}).get("three_day_buy"):
        return "SEAT_MISMATCH"
    if re.search(r"(?<!\d)\d{6}(?:元|万|亿|%|点)", value):
        return "UNBOUND_NUMBER_OR_CLAIM"
    value = _CODE.sub("", value)
    if guard.get("name"):
        value = value.replace(guard["name"], "")
    facts = guard.get("facts", {})
    for clause in re.split(r"[,。!?;、\n]", value):
        if not clause:
            continue
        if _EVENT.search(clause) and _FIELD.search(clause):
            return "AMBIGUOUS_AMOUNT"
        for m in _FIELD.finditer(clause):
            if not _field_ok(m, facts):
                return "FIELD_MISMATCH"
        rest = _FIELD.sub("", clause)
        if _EVENT.search(rest):
            if not linked or uncertain(value) or len(_EVENT.findall(rest)) != 1:
                return "UNVERIFIED_EVENT"
            predicate = _EVENT.search(rest)[0]
            events = [
                e
                for e in guard.get("events", [])
                if e["subject"] == sym
                and e["predicate"] == predicate
                and e["scope"] == "ENTITY"
                and e["source_type"] == "ANNOUNCEMENT"
                and e["content_hash"]
                and e["status"] == "已披露"
                and not e["negation_scope"]
            ]
            if not events:
                return "PREDICATE_MISMATCH"
            before, after = rest.split(predicate, 1)
            if not re.fullmatch("(?:(?:该)?公司|公告|已|确认|披露|本股|正式|成功)*", before):
                return "EVENT_SUBJECT"
            if (
                after
                and after != "与板块共振"
                and not any(
                    (after == e["object"] and not _AMOUNT.search(after))
                    or (
                        e["event_amount"]
                        and re.fullmatch("(?:金额)?(?:为|达)?" + re.escape(e["event_amount"] + e["event_unit"]), after)
                    )
                    for e in events
                )
            ):
                return "EVENT_OBJECT_OR_AMOUNT"
            continue
        if re.search(
            r"\d|[零〇一二三四五六七八九十百千万两点]+(?:亿|万元|元|%|成)|亿元|万元|公告|被查|违约|实锤|签单|获得合同|获准|获得批准|合同落地",
            rest,
        ):
            return "UNBOUND_NUMBER_OR_CLAIM"
    return ""
