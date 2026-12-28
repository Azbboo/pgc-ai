"""Resolve the subject of each fact before computing its direction or score."""

import re
import unicodedata
from collections import defaultdict

from app.utils.market_symbols import normalize_symbol

_CODE = re.compile(r"(?<!\d)(?:(SH|SZ|BJ)\s*)?(\d{6})(?:\.(SH|SZ|BJ))?(?!\d)", re.I)
_COMPARE = re.compile(
    r"(?:对比|相比|相较|较|对标|不及|优于|高于|低于|不同于|而非|而不是|类似|参考|反观|对照)(?:公司|企业|同行)?\s*$"
)
_REFERENCE = re.compile(
    r"^\s*(?:[（(][^）)]{1,12}[）)])?\s*(?:仅|只|用|作为|被)?(?:供|作|作为|用于|列为|是)?(?:同行|同业|可比)?(?:对照|对比|比较|参考|参照|可比公司)"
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
    r"公司公告|个股研报|首次覆盖|目标价|维持买入|维持增持|减持|立案|警示函|中标公告|股东|股份回购|重大合同|关于.+的公告"
)


def directory(db):
    codes, names = defaultdict(set), defaultdict(set)
    for row in db.fetchall_dicts("SELECT symbol,code,name FROM stock_directory"):
        symbol = normalize_symbol(row["symbol"])
        if symbol:
            codes[str(row["code"] or symbol.split(".")[0]).strip()].add(symbol)
            if len(name := (row["name"] or "").strip()) >= 3:
                names[unicodedata.normalize("NFKC", name)].add(symbol)
    return codes, names


def _comparison(text, start, end):
    return _COMPARE.search(text[:start]) or _REFERENCE.search(text[end:])


def _subject(text, names, codes):
    """Return a single verified subject, or block fallback after conflicting/weak mentions."""
    matches, compared = [], []
    for name, symbols in names.items():
        for match in re.finditer(re.escape(name), text):
            if _comparison(text, *match.span()):
                compared.append(match.end())
            else:
                matches.append((match.start(), match.end(), symbols))
    # Prefer a longer name over a substring of it.
    matches = [
        (i, j, ids)
        for i, j, ids in matches
        if not any(a <= i and j <= b and (a, b) != (i, j) for a, b, _ in matches)
    ]
    choices = [ids for _, _, ids in matches]
    for m in _CODE.finditer(text):
        before, after = text[: m.start()].rstrip(), text[m.end() :].lstrip()
        bound = any(before.rstrip("( ").endswith(text[i:j]) for i, j, _ in matches)
        if any(text[end : m.start()].strip(" (") == "" for end in compared if end <= m.start()):
            continue
        if _NUMBER.search(before) or _comparison(text, *m.span()):
            continue
        if not (bound or _STOCK.search(before) or m[1] or m[3] or (not before and _ACTION.match(after))):
            continue
        if after and after[0] in "年月日元万亿手吨台套件名人次%倍点":
            continue
        ids = codes.get(m[2], set())
        if (m[1] or m[3]) and any(m[k] and f"{m[2]}.{m[k].upper()}" not in ids for k in (1, 3)):
            return None
        choices.append(ids)
    if not choices:
        if not compared and _COMPANY.search(text):
            return None
        return ""
    common = set.intersection(*choices)
    return next(iter(common)) if len(common) == 1 else None


def split_subjects(rec, codes, names):
    """An empty mapping means background only. None permits industry matching."""
    if rec.category == "OVERSEAS":
        return None
    text = unicodedata.normalize("NFKC", f"{rec.title}。{rec.summary}")
    names = {k: v for k, v in names.items() if k in text}
    tagged = {normalize_symbol(s) for s in rec.symbols if s}
    fragments = defaultdict(list)
    comparison = False
    for clause in re.split(r"[。！？!?，,；;\n]+", text):
        clause = clause.strip()
        if not clause:
            continue
        sym = _subject(clause, names, codes)
        if sym is None:
            return {}
        if sym:
            fragments[sym].append(clause)
        elif any(name in clause for name in names) or _CODE.search(clause):
            comparison = True
    if fragments:
        if len(fragments) > 3 or (tagged and tagged.isdisjoint(fragments)):
            return {}
        if len(fragments) == 1 and len(names) <= 1 and not comparison:
            return {next(iter(fragments)): (rec.title, rec.summary)}
        # Never share article-wide sentiment, summary or topic tags across subjects.
        result = {}
        for sym, parts in fragments.items():
            facts = list(dict.fromkeys(parts))
            if not any(
                len(_CODE.sub("", part).strip(" ()：:")) > len(name)
                for name, ids in names.items()
                if sym in ids
                for part in facts
            ) and not any(_ACTION.search(_CODE.sub("", part).strip()) for part in facts):
                return {}
            result[sym] = facts[0], "。".join(facts)
        return result
    if names or _CODE.search(text):
        return {}
    if len(tagged) == 1:
        sym = next(iter(tagged))
        if sym in codes.get(sym.split(".")[0], set()):
            return {sym: (rec.title, rec.summary)}
    if rec.category in ("ANNOUNCEMENT", "LHB") or _EXCLUSIVE.search(text):
        return {}
    return None


# The subtheme lexicon includes listed issuers and tickers. They provide
# search hints but cannot independently establish a sector-wide event.
_ISSUERS = re.compile(
    r"英伟达|博通|美光|苹果公司|高通|特斯拉|礼来|阿里巴巴|拼多多|迪士尼|奈飞|"
    r"\b(?:CrowdStrike|Palo Alto|Cloudflare|Palantir|Microsoft|Oracle|Nvidia|Broadcom|Arista Networks|"
    r"Micron|Applied Materials|Apple|Qualcomm|Intuitive Surgical|Tesla|SpaceX|Rocket Lab|Lockheed Martin|"
    r"Eli Lilly|Novo Nordisk|Constellation Energy|Vistra|First Solar|Albemarle|Freeport-McMoRan|Uber|"
    r"IonQ|Rigetti|Neuralink|Tempus AI|Dexcom|Alibaba|Pinduoduo|Temu|Exxon|Zim Integrated|Coinbase|"
    r"PayPal|Netflix|Disney)\b",
    re.I,
)


def industry_text(text):
    from app.domains.cross_market.subtheme_catalog import BY_CODE

    stripped = _ISSUERS.sub(" ", text)
    tickers = {symbol for theme in BY_CODE.values() for symbol in (*theme.leaders, theme.etf)}
    return re.sub(r"\b[A-Z]+\b", lambda m: " " if m[0] in tickers else m[0], stripped)
