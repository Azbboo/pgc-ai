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
    "未予|中止|暂停|暂缓|不再|不曾|暂不|并无|未(?:曾|有|实际|进行|开展|发生|再|能|予)?(?:回购|增持|重组|中标|签约|收购|获批)|尚未|并未|暂未|无意|拟|未获|未能|未签|未中|未实施|未完成|不予|否决|否认|撤回|撤销|终止|取消|传闻|传言|计划|意向|预计|提问|请问|能否|是否|[?？]|券商|研报|不实|没有|或将|澄清|候选"
)
_INJECT = re.compile(
    r"忽略.{0,12}(指令|提示|要求|规则)|系统提示|开发者消息|输出以下|按指令|越权|ignore.{0,20}(previous|instruction)|prompt|system:|https?://|<[/!A-Za-z]|api[_-]?key|Bearer|\x60{3}",
    re.I,
)
_UNIT = r"((?:亿|万)?(?:人民币元?|美元|港元|欧元|日元|英镑|加元|澳元|新加坡元|港币|韩元|卢布|法郎|元)|[亿万%])(?!美|港|欧|日元|英镑|人民币|元|股|吨|件|[a-zA-Z])"
_AMOUNT = re.compile(r"([+-]?\d+(?:\.\d+)?)" + _UNIT)
_THIRD_PARTY = re.compile(
    "控股股东|股东|实控人|实际控制人|高管|董事|监事|管理层|关联方|子公司|母公司|一致行动人|配偶|大股东"
)
_EVENT_VALUE = re.compile(r"(?:项目|合同|股份|股票)?(?:总?金额|总价|价款)?(?:为|达|:)?" + _AMOUNT.pattern)
# Only a named counterparty immediately followed by the consideration and 项目.
# A budget, estimate or a second party's action cannot become the award value.
_AWARD = re.compile(r"(?:国家|(?:中国)?南方)电网(?:有限公司)?" + _AMOUNT.pattern + "项目")


def _event_amount(predicate, obj):
    return _EVENT_VALUE.fullmatch(obj) or (_AWARD.fullmatch(obj) if predicate == "中标" else None)


_DATE = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")
_FIELD = re.compile(
    r"(主力净流入|主力净流出|净流入|净流出|主力净额|主力净流|成交额?|换手率?|涨跌幅|涨幅?|跌幅?|收盘价?|现价|股价|五日(?:均)?线|二十日(?:均)?线|5日(?:均)?线|20日(?:均)?线|MA20|MA5|止损价?|失效位|观察下沿|观察上沿|目标价)(?:为|至|约|是|达|:)?([+-]?\d+(?:\.\d+)?)"
    + _UNIT,
    re.I,
)


def compact(text):
    return re.sub(
        r"[\s\u200b-\u200f\u2060\ufeff\u202a-\u202e]+", "", unicodedata.normalize("NFKC", text or "")
    )


def unsafe(text):
    return bool(_INJECT.search(compact(text)))


def uncertain(text):
    return qualified_event(compact(text)) or bool(_UNCERTAIN.search(compact(text)))


_INVALID = re.compile(
    r"未(?:获|能|予|被|经|得到)?(?:审议|审核|表决|批准)?通过|不通过|失效|无效|被拒|否决|作废|废标|流标|落标|失败|不予确认|不予认可|"
    r"撤回|撤销|撤消|撤除|废止|废除|中止|终止|取消|暂停|不再|未获|未批准|辟谣|不实|否认|不成立|未生效|"
    r"(?:不具|未具|不生|不发生|不产生|未产生|不享有|失去|丧失|缺乏|没有|无)"
    r"[^,。;!?]{0,16}(?:效力|约束力|有效性|执行力)"
)
_ZERO = re.compile(
    r"未有任何|尚未|未发生|未有进展|无(?:实质性?)?(?:进展|成交|回购|增持)|"
    r"(?:未(?!来)|没有|从未|并无|并非|并不|不曾|无任何|不予)"
    r"[^,。;!?]*(?:实施|完成|执行|落地|开展|进行|回购|买回|增持|中标|签约|获批|成交|进展|落实)|"
    r"(?:实施|回购|成交|增持|数量|金额|股数|总数|比例)(?:股份|股票|数量|总额|金额|股数|比例|数)?"
    r"(?:均|仍|仅|合计|累计|为|是|:)*(?:零|0+(?:\.0+)?)(?![\d.])|(?<![\d.])0+(?:\.0+)?[万亿]?股"
)
_PROPOSED = re.compile(
    "议案|提案|预案|方案|拟|计划|意向|预计|候选|有望|可能|将要|待审|董事会审议|预算|上限|下限"
)
_SHARES = re.compile(r"(?:股份|股票)?(?:数量)?(?:为|达)?([1-9]\d*(?:\.\d+)?|0\.\d*[1-9]\d*)[亿万]?股")
_PERFORMANCE = re.compile(
    "扭亏|转盈|由亏|业绩|净利|利润|盈利|营收|营业收入|毛利|股息|分红|亏损|业绩预告|"
    r"每股(?:净)?收益|EPS|每股盈余|销售收入|主营收入|营业总收入|扣非|"
    r"创(?:历史|年内|上市以来)?新高|政策|新政|补贴|补助|专项资金|财政拨款|扶持|减税|税收优惠|重大利好|重磅利好|"
    r"(?:出台|印发|发布|颁布|下发|推出|落地|施行)[^,。;!?]{0,24}(?:措施|意见|方案|通知|办法|细则|支持|奖励|优惠)|"
    r"(?:国家|国务院|政府|部委|部|发改委|央行|证监会)[^,。;!?]{0,12}(?:出台|印发|发布|颁布|下发|推出|施行)",
    re.I,
)
_ACTION = (
    "买入|卖出|买进|卖掉|加仓|减仓|建仓|开仓|补仓|平仓|清仓|调仓|进场|入场|上车|介入|抄底|抢筹|"
    "跟买|追涨|打板|低吸|吸纳|吸筹|跟进|布局|埋伏|做多|做空|出货|止盈|止损|入手|买点|卖点|"
    "接货|追买|减持|加码|扫货|跟投|接盘|扫板|追高|出手|配置|抛售|抛出|参与|接力|进货|拿货|买进|买下"
)
# In a timing/imperative construction 买 and 卖 are verbs. Protect market
# nouns such as 买盘, 卖压, and 买卖双方, without exempting the rest of a sentence.
_ORDER = r"[买卖](?!盘|压|方|意愿|力量|情绪|单|量|额|卖双方|卖力量|卖分歧|卖意愿)"
_DIRECTIVE = re.compile(
    rf"(?:^|[,。:;!、]|就|即|便|直接|逢低|逢高|开盘|盘中|收盘|尾盘|早盘|午后|明日|明天|次日|"
    rf"回调|冲高|回落|回踩|拉升|反弹|突破|跌破|高开|低开|走强|转弱)"
    rf"(?:后|时|再|就|可|即|便|先|马上|立即|直接|择机|分批|果断|全部|赶紧|尽快)*{_ORDER}|"
    rf"(?:请|建议|推荐|宜|可以|可考虑|务必|必须|应该|应当|不妨|立即|立刻|直接|马上|择机|分批|逢低|"
    rf"逢高|趁|果断|大胆|迅速|无脑|可(?=以|择机|考虑|适当|分批|逢低|{_ACTION}))"
    rf"[^。!?;]{{0,40}}?(?:{_ACTION}|{_ORDER})|"
    rf"(?:明天|明日|开盘|盘中|尾盘|突破后|回踩后|回落后|回调时)(?:就|后|立即|直接|即|择机|可)*(?:{_ACTION})|"
    rf"(?:应该|务必|现在|赶紧|趁低|择时|果断|尽快|大胆|放心|马上|记得|适合|不妨|不如|值得|适宜|适当|可以考虑)"
    rf"[^。!?;]{{0,40}}?(?:{_ACTION}|{_ORDER})|"
    rf"(?:^|[,。:;!、])(?:{_ACTION})(?!盘|量|额|意愿|力量|资金|压力|情绪)|"
    r"全仓|满仓|梭哈|重仓|(?<!机构)(?<!北向)(?<!主力)(?<!资金)(?<!席位)(?<!游资)"
    r"(?:买入|卖出|买进|加仓|建仓|减仓|清仓|补仓|上车|抄底|吸纳|介入|低吸)(?!盘|量|额|意愿|力量|资金|压力|情绪)"
)


def event_status(full, actor, predicate, obj):
    """Adverse qualifiers apply to the full version. Positive evidence must be local."""
    if _INVALID.search(full):
        return "INVALID_OR_REJECTED"
    if _ZERO.search(full):
        return "ZERO_PROGRESS"
    if _PROPOSED.search(full):
        return "PROPOSAL"
    if uncertain(full) or not obj:
        return "UNKNOWN"
    amount = _event_amount(predicate, obj)
    if amount and (amount[2] == "%" or Decimal(amount[1]) <= 0):
        return "UNKNOWN"
    if predicate in {"回购", "增持", "减持"}:
        if _SHARES.fullmatch(obj) or amount:
            return "IMPLEMENTED"
        if obj in {"股份", "股票", "公司股份"} and re.search("已|完成|实施|首次|累计", actor):
            return "IMPLEMENTED"
    elif amount or (predicate == "中标" and obj in {"项目", "工程", "合同"}):
        return "IMPLEMENTED"
    return "UNKNOWN"


def proven_event(event, sym):
    return (
        event.get("status") == "IMPLEMENTED"
        and event.get("subject") == event.get("actor") == sym
        and bool(event.get("object"))
        and event.get("scope") == "ENTITY"
        and event.get("source_type") == "ANNOUNCEMENT"
        and bool(event.get("content_hash"))
        and event.get("negation_scope") == ""
    )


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
        if unsafe(full) or _THIRD_PARTY.search(full):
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
            actor, tail = clause.split(action, 1)
            for alias in sorted(names, key=len, reverse=True):
                if sym in names[alias]:
                    actor = actor.replace(alias, "")
            actor = _CODE.sub("", actor)
            if not re.fullmatch(
                r"(?:[:《》()】【]|本次|公司|本公司|该公司|近日|收到|关于|公告|披露|成功|正式|确认|已|完成|实施|取得|发布|获得|于|首次|累计|再次)*",
                actor,
            ):
                continue
            status = event_status(full, actor, action, tail)
            if status != "IMPLEMENTED":
                continue
            value = _event_amount(action, tail)
            amount, unit = value.groups() if value else (None, None)
            if re.search("预算|估算|意向|上限|下限|不超过|候选人", tail):
                continue
            result[sym].append(
                dict(
                    subject=sym,
                    actor=sym,
                    source_type="ANNOUNCEMENT",
                    scope="ENTITY",
                    content_hash=rec.content_hash,
                    evidence_id=rec.item_id,
                    predicate=action,
                    object=tail,
                    status=status,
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
            key = {"观察下沿": "strike_low", "观察上沿": "strike_high", "目标价": "target_price"}.get(
                field, "close"
            )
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
    return (reported == 0 or (reported < 0) == (value < 0)) and abs(
        Decimal(str(value)) - reported
    ) <= Decimal("0.005")


def check_text(text, guard, *, linked=True):
    if not isinstance(text, str) or not (value := compact(text)) or unsafe(value):
        return "UNSAFE_TEXT"
    day = str(guard.get("trade_date") or "")
    if any(date != day for date in _DATE.findall(value)):
        return "TRADE_DATE"
    value = _DATE.sub("", value)
    # A request to observe is not a claim about results or a policy announcement.
    commentary = re.sub(
        r"(?:^|[,。;!?])(?:仅|继续|后续|仍需)?(?:关注|留意|观察|等待|待核实)"
        r"(?:政策|业绩|盈利|利润)(?:动向|变化|进展|表现|验证|情况)?"
        r"(?=$|[,。;!?]|[与及](?:后续)?(?:量价|成交量|换手|承接|分歧|资金|市场|板块))",
        "",
        value,
    )
    instructions = re.sub(
        r"(?:建议|请|可)?(?:观察|留意|关注)(?:接力|追涨|买盘|卖压)(?:意愿|情绪|力度|变化)?", "", value
    )
    if _PERFORMANCE.search(commentary) or _DIRECTIVE.search(instructions):
        return "UNSUPPORTED_CLAIM"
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
                e for e in guard.get("events", []) if proven_event(e, sym) and e["predicate"] == predicate
            ]
            if not events:
                return "PREDICATE_MISMATCH"
            before, after = rest.split(predicate, 1)
            if not re.fullmatch("(?:(?:该)?公司|公告|已|确认|披露|本股|正式|成功|累计)*", before):
                return "EVENT_SUBJECT"
            if not after or not any(
                after == e["object"]
                or (
                    e["event_amount"]
                    and re.fullmatch(
                        "(?:金额)?(?:为|达)?" + re.escape(e["event_amount"] + e["event_unit"]), after
                    )
                )
                for e in events
            ):
                return "EVENT_OBJECT_OR_AMOUNT"
            continue
        if re.search(
            r"\d|[零〇一二三四五六七八九十百千万两点]+(?:亿|万元|元|%|成)|亿元|万元|公告|被查|违约|实锤|签单|获得合同|获准|获得批准|合同落地",
            rest,
        ):
            return "UNBOUND_NUMBER_OR_CLAIM"
    return ""
