"""Resolve the subject of each fact before computing its direction or score."""

import re
import unicodedata
from collections import defaultdict

from app.utils.market_symbols import normalize_symbol

_CODE = re.compile(r"(?<!\d)(?:(SH|SZ|BJ)\s*)?(\d{6})(?:\.(SH|SZ|BJ))?(?!\d)", re.I)
_COMPARE = re.compile(
    r"(?:对比|相比|相较|较|对标|不及|优于|高于|低于|不同于|而非|而不是|类似|参考|反观|对照|可比公司(?:为|包括|有)|对照组为|比较对象为)(?:公司|企业|同行)?\s*$"
)
_REFERENCE = re.compile(
    r"^\s*(?:[（(][^）)]{1,12}[）)])?\s*(?:仅|只|用|作为|被)?(?:供|作|作为|用于|列为|是)?"
    r"(?:的)?(?:同行|同业|可比)?(?:去年|上年|上期|本期|上季度)?(?:同期)?(?:的)?"
    r"(?:业绩|股价|估值|营收|营业收入|净利(?:润)?|利润|收入|增速|毛利率|市盈率|表现)?"
    r"(?:相比|相较|对照|对比|比较|参考|参照|可比公司)"
)
_NUMBER = re.compile(
    r"(?:编号|序号|项目号|采购号|订单号|合同号|手机号|邮编|批次|金额|项目代码|产品代码)(?:为|是|[:：\s])*[(]?$"
)
_STOCK = re.compile(r"(?:证券代码|股票代码|股票|个股|证券|股价|股民|股东|标的|股代)(?:为|是|[:：\s])*[(]?$")
_ACTION = re.compile(
    r"^(?:公告|发布|中标|股东|拟|年报|一季报|半年报|收购|签署|增持|减持|回购|业绩|涨停|跌停|被立案|龙虎榜)"
)
_COMPANY = re.compile(
    r"^[\u4e00-\u9fffA-Za-z]{2,12}(?:股份有限公司|有限公司|(?:股份|科技|集团|有限|实业|电子|软件|生物|医药|材料|能源|控股|银行|证券|重工|电气|通信|汽车|传媒|化工|矿业|铜业)(?=[:：\s(]|拟|发布|公告|被立案|中标|减持|股东))"
)
_EXCLUSIVE = re.compile(
    r"公告|预亏|研报|业绩|公司发布|个股评级|维持评级|公司被|股价|年报|净利润|净利同比|首次覆盖|目标价|维持买入|维持增持|减持|立案|警示函|中标公告|股东|股份回购|重大合同|关于.+的公告"
)


def directory(db):
    codes, names = defaultdict(set), defaultdict(set)
    for row in db.fetchall_dicts("SELECT symbol,code,name FROM stock_directory"):
        symbol = normalize_symbol(row["symbol"])
        if symbol:
            codes[str(row["code"] or symbol.split(".")[0]).strip()].add(symbol)
            if len(name := (row["name"] or "").strip()) >= 3:
                canonical = unicodedata.normalize("NFKC", name)
                names[canonical].add(symbol)
                # Keep all possible issuers. Only a unique alias or a confirming code resolves it.
                short = re.sub(r"-(?:U|UW|WD|UWD)$", "", canonical, flags=re.I)
                if short != canonical and len(short) >= 3:
                    names[short].add(symbol)
    return codes, names


# Source and analyst labels never supply a company subject or a direction.
_BYLINE = re.compile(
    r"^\s*(?:\[[^]\n]{0,40}(?:证券|建投|研报|期货|太平洋|宏源|资管|研究所)[^]\n]{0,25}\]\s*|"
    r"[\u4e00-\u9fff]{1,8}(?:证券|建投|期货|研究所|研报|资管|宏源)\s*:\s*|"
    r"机构\s*:[^—\n]{1,240}—\s*)"
)
_CREDIT = re.compile(
    r"\((?![^()]*\d{6})[^()]{0,24}(?:证券(?!代码|简称)|建投|研报|期货|同花顺|财联社|大智慧)[^()]{0,48}\)|"
    r"(?:消息)?来源\s*:.*$|据(?:同花顺|财联社|大智慧)(?:报道|消息|数据)?|"
    r"(?:同花顺|财联社|大智慧)(?:财经|快讯|电报)?[。.\s]*$"
)
_HK = re.compile(
    r"-(?:S?W|B)(?![A-Za-z])|\(\s*0\d{4}(?:\.HK)?\s*\)|(?<!\d)\d{5}\.HK|"
    r"南向资金|南下资金|港股|(?:净买入|净卖出|加仓|减仓)[^。，]{0,24}港元",
    re.I,
)
# A house view concerns the covered sector. Do not score the analyst publishing it.
_PUBLISHER = (
    r"(?:中金公司|中金|[\u4e00-\u9fff]{1,8}(?:证券|建投|研究所|研究院|投行|券商|资管)|投行|券商|研究所)"
)
_OUTLOOK = re.compile(
    rf"(?:^|[】。,:])\s*(?:{_PUBLISHER}\s*(?:发布|发表|推出|撰写|预计|:)?\s*)?"
    r"(?P<sector>[^:，,。；【】]{1,20}?)(?:板块|行业)(?:\d{4}年?度?)?(?:年度|年中|季度|投资)?展望"
)
_RESEARCH_CREDIT = re.compile(
    rf"{_PUBLISHER}(?:(?:发表|发布|出具|撰写)(?:研究报告|研报)(?:称|认为|指出)?|"
    r"(?:发布|发表|推出)(?=[^,:。】]{1,20}(?:板块|行业)[^,:。】]{0,10}展望)|(?:认为|指出|研报称))"
)
_QUESTION = re.compile(r"请问|提问|问询公司是否|是否|能否|会不会|可否|假如|假设|若.+(?:将|会)|有没有|吗\s*$")
_SINGLE_COMPANY = re.compile(
    r"中标|获单|获订单|斩获.{0,15}订单|(?:获得|签下|拿下|赢得|签订).{0,18}(?:项目|合同|订单)|"
    r"(?:厂商|供应商|公司|企业|厂商代表).{1,20}(?:宣布|发布|推出|签署|签约|获批|披露|获选|入围|中选|接单)|"
    r"(?:发布|推出|首发).{0,12}(?:新品|产品|新款|解决方案|新服务)"
)
_INTRO = re.compile(r"(?:发布)?公告(?:称|显示|表示|披露|指出)?[:\s]*(?=$|，)")
_FOLLOWUP = re.compile(
    r"^(?:大股东|控股股东|实控人|实际控制人|董事|监事|高管|子公司|全资子公司|控股子公司|"
    r"记者|经(?:过)?(?:核实|查证|核查|确认|调查)|据.{1,12}(?:报道|消息)|核实后|查证后|对此|回应|证实)"
)
_SECTOR_REPORT = re.compile(
    r"^(?:\d{4}年?)?([^:，,。]{1,25}?)(?:行业(?:\d{4}年?度?)?(?:\d{1,2}月)?(?:第\d周)?"
    r"(?:周报|月报|日报|专题|研究|研报|投资策略|年度策略|策略报告)|(?:\d{4}年?)?(?:年度策略|投资策略))"
)
_AMBIGUOUS = {
    "机器人",
    "驱动力",
    "太阳能",
    "太平洋",
    "同花顺",
    "大智慧",
    "指南针",
    "中国电",
    "半导体",
    "新能源",
    "中国软件",
    "东方财富",
    "中国黄金",
}
_INDUSTRY_CONTEXT = re.compile(
    r"^(?:行业|板块|概念|产量|布局|扩容|产业|市场|产业链|领域|赛道|产品|技术|设备|应用|需求|项目)"
)
_CORPORATE = re.compile(
    r"^\s*(?:股份有限公司|公司|集团)?\s*[: ]?\s*(?:公司|控股)?(?:发布公告|公告|董事会|董事长|股东|实控人|"
    r"披露|拟减持|拟增持|拟回购|签署|发布年报|发布业绩|上半年净利|被立案|关于.{0,40}公告)"
)
_FACT = re.compile(
    r"旗下拥有|为客户提供|中标|获单|合同|订单|立案|股东大会|增持|减持|回购|签约|签订|签署|退市|复牌|停牌|限售|"
    r"解禁|分红|派息|亏损|预亏|业绩|利润|净利|营收|年报|季报|半年报|盈利|预增|预减|"
    r"获批|批准|获准|公告|收购|并购|投资|交易|转让|发布|出售|重大资产|控股权|重组|融资|募资|"
    r"增资|拟收购|定增|可转债|处罚|警示|问询|质押|合作|扩产|扩张|投产|开工|建成|投建|"
    r"研发|研发投入|量产|交付|出货|涨停|跌停|涨超|跌超|龙虎榜|净买入|净卖出|评级|研报|首次覆盖|目标价|"
    r"收到|获得|获选|取得|提议|涉诉|辞职|换届|新设|推出|启动|入选|被调查"
)
_UNKNOWN = re.compile(
    r"(?:^|厂商|企业|同行|据|另有|其中|另一家|某)(?:甲|乙|丙|丁|某|某家|某某|一家|另一家|[\u4e00-\u9fff]{1,6}科技)公司"
)
_CHANGE = re.compile(r"^(?:另据|另有|另外|此外|另一|同日|与此同时|再看|相比之下|其他公司)")
_CONTINUE = re.compile(
    r"^(?:公司|其|本次|拟|计划|将|预计|获|中标|减持|增持|股东|被|已|并|但|后续|随后|澄清|否认|有关|该|相关|消息|传闻|实际|尚未|并未|不属实|系谣言)"
)
_QUALIFIED = re.compile(
    r"传闻|传言|网传|据传|谣言|不实|不属实|不准确|无事实依据|辟谣|否认|澄清|未获确认|尚未|未曾|"
    r"未经证实|未确认|尚待确认|有待确认|未确定|未证实|并非|并未|没有中标|更正|候选人|候选单位|"
    r"拟中标|预中标|未中标|未能中标|未收到|中标候选|候选人公示|可能中标|有望中标|疑似中标|"
    r"拟获批|拟签|或将|未签|不确定|取消中标|中标无效|中标资格被|废标|流标|终止合同|"
    r"为假|系假|假消息|不真(?:实)?|捏造|虚假|造谣|虚构|失实|误报|未获证实|未得到证实|未予证实|"
    r"未能证实|未经核实|有待核实|无法证实|撤销|撤回|作废|被取消|终止合作|终止中标|取消合作|"
    r"不再中标|不予确认|并无此事|子虚乌有|并无依据|未予确认|暂未确认|未被证实|缺乏依据|"
    r"尚无定论|待证实|尚无证据|并非事实|没有事实依据|无中生有|并不存在|纯属虚构|取消了?中标|"
    r"实际中标(?:单位|公司|人)(?:是|为)"
)


def qualified_event(text):
    return bool(_QUALIFIED.search(re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))))


def unconfirmed_claim(title, summary):
    text = f"{title or ''} {summary or ''}"
    return qualified_event(text) and bool(
        re.search(r"中标|合同|获单|订单|签约|合作|获批|回购|预增|增持|减持", text)
    )


def news_text(text):
    raw = unicodedata.normalize("NFKC", text or "").strip()
    return _RESEARCH_CREDIT.sub("", _CREDIT.sub("", _BYLINE.sub("", raw))).strip()


def industry_report(title, summary=""):
    text = news_text(title)
    outlook = _OUTLOOK.search(text) or _OUTLOOK.search(news_text(summary))
    if outlook:
        return outlook["sector"].strip()
    if m := _SECTOR_REPORT.search(text):
        return m[1].strip()
    return ""


def _comparison(text, start, end):
    return _COMPARE.search(text[:start]) or _REFERENCE.search(text[end:])


def _subject(text, names, codes):
    """Resolve one clause. None means a conflict that prevents industry fallback."""
    matches, compared = [], []
    for name, symbols in names.items():
        for match in re.finditer(re.escape(name), text):
            after = text[match.end() :].lstrip()
            before = text[: match.start()].rstrip()
            if _comparison(text, *match.span()):
                compared.append(match.end())
                continue
            coded = re.match(r"^\s*\(?\s*(?:证券代码|股票代码)?[: ]*(?:SH|SZ|BJ)?\d{6}", after, re.I)
            if not coded and (
                _INDUSTRY_CONTEXT.match(after)
                or (
                    (name in _AMBIGUOUS or name.endswith(("证券", "建投", "期货", "资管")))
                    and (before not in ("", "据", "日前", "今日") or not _CORPORATE.match(after))
                )
            ):
                continue
            matches.append((match.start(), match.end(), symbols))
    matches = [
        (i, j, ids)
        for i, j, ids in matches
        if not any(a <= i and j <= b and (a, b) != (i, j) for a, b, _ in matches)
    ]
    choices = [ids for _, _, ids in matches]
    for m in _CODE.finditer(text):
        before, after = text[: m.start()].rstrip(), text[m.end() :].lstrip()
        bound = any(before.rstrip("( ").endswith(text[i:j]) for i, j, _ in matches)
        if any(not text[end : m.start()].strip(" (") for end in compared if end <= m.start()):
            continue
        if _NUMBER.search(before) or _comparison(text, *m.span()):
            continue
        if not (bound or _STOCK.search(before) or m[1] or m[3] or (not before and _ACTION.match(after))):
            continue
        if after and after[0] in "年月日元万亿手吨台套件名人次%倍点":
            continue
        ids = codes.get(m[2], set())
        if any(m[k] and f"{m[2]}.{m[k].upper()}" not in ids for k in (1, 3)):
            return None
        choices.append(ids)
    if not choices:
        if not compared and _COMPANY.search(text):
            return None
        return ""
    common = set.intersection(*choices)
    return next(iter(common)) if len(common) == 1 else None


def split_subjects(rec, codes, names):
    """Track the current actor only across predicate continuations, never a new company."""
    title, summary = news_text(rec.title), news_text(rec.summary)
    text = title + "。" + summary
    hk_context = _HK.search(text)
    if hk_context and (
        rec.category == "OVERSEAS"
        or re.search(r"南向资金|南下资金|港股通|港元|港股(?:市场|午评|收评|早报|盘中)", text)
    ):
        return {}
    if rec.category == "OVERSEAS":
        return None
    if rec.category != "ANNOUNCEMENT" and industry_report(title):
        return None
    names = {k: v for k, v in names.items() if k in text}
    tagged = {normalize_symbol(s) for s in rec.symbols if s}
    fragments = defaultdict(list)
    active = ""
    # Remember the event owner through neutral reporting transitions, without
    # attaching arbitrary intervening prose or carrying facts past a new actor.
    event_owner = ""
    unknown = False
    for clause in re.split(r"[。！？!，,；;\n]+|(?<=\?)", text):
        clause = clause.strip()
        if not clause:
            continue
        if _HK.search(clause) or clause.endswith("?") or _QUESTION.search(clause):
            active = event_owner = ""
            unknown = True
            continue
        if _CHANGE.search(clause) and not re.fullmatch(r"另据.{0,14}(?:报道|消息)", clause):
            active = event_owner = ""
        if _UNKNOWN.search(clause):
            active = event_owner = ""
            unknown = True
            continue
        sym = _subject(clause, names, codes)
        if sym is None:
            return {}
        if sym:
            if event_owner and sym != event_owner and re.search(r"实际中标(?:单位|公司|人)(?:是|为)", clause):
                return {}
            if active and active != sym and re.match(r"^(?:证券|股票)代码", clause):
                return {}
            active = event_owner = sym
            fragments[sym].append(clause)
        elif any(name in clause for name in names) or _CODE.search(clause):
            active = event_owner = ""
        elif event_owner and qualified_event(clause):
            fragments[event_owner].append(clause)
        elif active and (_CONTINUE.search(clause) or _FOLLOWUP.search(clause)):
            fragments[active].append(clause)
        else:
            active = ""
    if fragments:
        if len(fragments) > 3 or (tagged and tagged.isdisjoint(fragments)):
            return {}
        result = {}
        for sym, parts in fragments.items():
            facts = list(dict.fromkeys(parts))
            body = "，".join(facts)
            if not _FACT.search(_INTRO.sub("", body)):
                continue
            result[sym] = facts[0], body
        return result
    if unknown or _CODE.search(text):
        return {}
    if rec.category != "ANNOUNCEMENT" and industry_report(title, summary):
        return None
    if re.search(r"(?:厂商|供应商|企业|公司).{1,20}", text) and _SINGLE_COMPANY.search(text):
        return {}
    # A feed may supply an explicit stock code without naming it in the headline.
    # Do not restore tags inferred solely from stripped credits or analyst bylines.
    tagged_feed = rec.category in ("ANNOUNCEMENT", "LHB") or (
        rec.category == "FLASH" and rec.source_tier == "PUBLIC_FEED" and _EXCLUSIVE.search(text)
    )
    if tagged_feed and len(tagged) == 1 and not names and _FACT.search(_INTRO.sub("", text.strip("。"))):
        sym = next(iter(tagged))
        original = [unicodedata.normalize("NFKC", t or "") for t in (rec.title, rec.summary)]
        if sym in codes.get(sym.split(".")[0], set()) and not any(
            _BYLINE.search(part) or _CREDIT.search(part) for part in original
        ):
            return {sym: (title, summary)}
    if rec.category in ("ANNOUNCEMENT", "LHB") or _EXCLUSIVE.search(text) or _SINGLE_COMPANY.search(text):
        return {}
    return None


# The subtheme lexicon includes listed issuers and tickers. They provide
# search hints but cannot independently establish a sector-wide event.
_ISSUERS = re.compile(
    r"英伟达|博通|美光|苹果公司|高通|特斯拉|礼来|阿里巴巴|拼多多|迪士尼|奈飞|"
    r"(?<![a-zA-Z])(?:CrowdStrike|Palo Alto|Cloudflare|Palantir|Microsoft|Oracle|Nvidia|Broadcom|Arista Networks|"
    r"Micron|Applied Materials|Apple|Qualcomm|Intuitive Surgical|Tesla|SpaceX|Rocket Lab|Lockheed Martin|"
    r"Eli Lilly|Novo Nordisk|Constellation Energy|Vistra|First Solar|Albemarle|Freeport-McMoRan|Uber|"
    r"IonQ|Rigetti|Neuralink|Tempus AI|Dexcom|Alibaba|Pinduoduo|Temu|Exxon|Zim Integrated|Coinbase|"
    r"PayPal|Netflix|Disney)(?![A-Za-z])",
    re.I,
)


def industry_text(text):
    from app.domains.cross_market.subtheme_catalog import BY_CODE

    stripped = _ISSUERS.sub(" ", text)
    tickers = {symbol for theme in BY_CODE.values() for symbol in (*theme.leaders, theme.etf)}
    return re.sub(r"(?<![A-Za-z])[A-Z]+(?![A-Za-z])", lambda m: " " if m[0] in tickers else m[0], stripped)
