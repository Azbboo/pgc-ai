"""Forum & Blogger Post Clip Parser (Text + Ctrl+V Screenshot Vision) + 3D/5D Hindsight Scorecard.

Supports:
  1. Pure text clip from Taoguba / Fupanla / WeChat review notes:
     - Works 100% offline using local 5,660+ A-share dictionary entity extraction + Chinese stance cues.
     - Automatically upgraded with LLM summarization & nuanced extraction when LLM_API_KEY is configured.
  2. Ctrl+V Screenshot upload (image_base64 data URL <= 6MB):
     - Calls OpenAI-compatible multimodal Chat Completions (`image_url`) to parse table/post screenshots.
     - Gracefully informs user in pure Chinese if LLM key is missing or model lacks vision capability.
  3. Automatic Price-Volume x LHB x Crowding Cross-Check grading per mentioned stock.
  4. Dynamic 3-day / 5-day hindsight return verification & Blogger Scorecard aggregation.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.config import Settings
from app.domains.copilot.llm_gateway import call_openai_chat_metered
from app.domains.copilot.metering import is_current_request_llm_allowed
from app.services.llm_config_service import resolve_llm_route_chain
from app.services.llm_route import route_metadata
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

MAX_IMAGE_BASE64_LEN = 6 * 1024 * 1024  # ~4.5MB raw binary

_AMBIGUOUS = {
    "300024": "机器人", "920670": "数字人", "600536": "中国软件", "300059": "东方财富",
    "000591": "太阳能", "300033": "同花顺", "601099": "太平洋", "600628": "新世界",
}
_GENERIC_NAMES = frozenset(_AMBIGUOUS.values()) | {
    "机器人概念", "新能源", "半导体", "大数据", "元宇宙", "云计算", "工业母机", "人工智能",
    "数字货币", "创新药", "大消费", "新材料", "航空航天", "计算机", "软件", "光伏",
}
_TOPIC = r"(?:板块|题材|方向|概念|产业链|行业|赛道|领域|指数)"
_SEPARATORS = r"[\s：:、，,／/—–－·•|｜│┃（）()\-]*"
_TOPIC_PREFIX = re.compile(rf"(?:人形|工业|智能|AI|服务|仿生|题材催化|{_TOPIC}){_SEPARATORS}$", re.I)
_TOPIC_SUFFIX = re.compile(rf"^{_SEPARATORS}{_TOPIC}")
_CODE = re.compile(r"(?<!\d)([034689]\d{5})(?!\d)")


def _name_position(name: str, code: str, text: str) -> int:
    """Return the first *stock* reference, skipping earlier topical uses."""
    name = _AMBIGUOUS.get(code, name)
    if not name or name not in text:
        return -1
    if name not in _GENERIC_NAMES and len(name) != 2:
        return text.find(name)
    escaped = re.escape(name)
    for match in re.finditer(rf"\${escaped}\$|【{escaped}】", text):
        if not (_TOPIC_PREFIX.search(text[:match.start()]) or _TOPIC_SUFFIX.match(text[match.end():])):
            return match.start() + 1
    return -1


def _reference_position(code: str, name: str, text: str) -> int:
    for match in _CODE.finditer(text):
        if match[1] == code:
            return match.start()
    return _name_position(name, code, text)


def stock_excerpt(symbol: str, name: str, title: str, content: str, limit: int = 600) -> str:
    """Keep each row's evidence even when the title and body both exceed display limits."""
    code = symbol.split(".")[0]
    full_text = f"{title}\n{content}"
    pos = _reference_position(code, name, full_text)
    if pos < 0:
        return content[:limit]
    if pos < len(title):
        content = full_text
    else:
        pos -= len(title) + 1
    if pos + max(6, len(name) + 1) <= limit:
        return content[:limit]
    start = max(0, min(pos - limit // 2, len(content) - limit))
    return content[start:start + limit]


def accepts_stock_reference(symbol: str, name: str, text: str) -> bool:
    """Apply the same confidence gate to defaults, LLM guesses and historical bylines."""
    code = symbol.split(".")[0]
    name = _AMBIGUOUS.get(code, name.strip())
    if len(name) != 2 and name not in _GENERIC_NAMES:
        return True
    return _reference_position(code, name, text) >= 0


_BEAR_CUES = (
    "回避", "规避", "核按钮", "兑现", "清仓", "止损", "风险", "派发", "看空", "见顶",
    "退潮", "拉萨", "接飞刀", "接盘", "大面", "套人", "A杀", "割肉", "减仓", "卖出", "出局",
    "下车", "破位", "跌停", "砸盘", "炸板", "冲高回落", "走弱", "弱势", "大跌", "跳水", "下跌",
    "闷杀", "套牢", "出逃", "止盈", "落袋", "爆雷", "利空", "亏损", "断板", "退市", "杀跌",
    "暴跌", "跌破", "地板", "阴跌", "看跌", "不及预期", "跌幅居前", "重挫", "大阴线", "冲高卖",
    "回落", "减持", "爆亏", "杀到", "跳空低开", "亏钱", "大亏", "下挫", "大幅回撤", "跌超",
    "卖点", "净流出", "走低", "下行", "抛压", "跳空下跌", "走坏", "被套", "阴线",
    "跌幅偏离", "下杀", "回撤", "负反馈", "弱修复", "反弹无力", "无力回封", "爆头", "被打压", "抛售", "冲板失败",
    "空仓", "卖完", "卖了", "出掉", "弃买", "跌幅超", "亏了", "破均线", "吃面", "亏钱效应",
    "走A", "低开低走", "绿盘", "破板", "看衰", "撤单", "走人", "调整压力", "补跌", "崩盘", "撤退", "低于预期", "转弱", "高开低走", "谨慎",
)
_PULLBACK_CUES = (
    "低吸", "回踩", "分歧买", "分歧上车", "分歧接", "5日线", "10日线", "均价线", "缩量",
    "低位挖掘", "回调企稳", "低位布局", "回调布局", "止跌企稳", "等回调", "承接", "潜伏", "均线买", "回调买", "逢低", "埋伏", "抄底", "低位吸", "等回落", "企稳再买",
)
_BULL_CUES = (
    "推荐", "优先修复", "修复在即", "确定性强", "强度高", "高开高走", "唯一量产",
    "净买", "大单一字", "开一字", "顶一字", "一字开", "地天板", "正反馈", "高景气",
    "持仓", "继续持股", "开仓", "买了", "强修复", "领头", "启动板", "跨年龙",
    "重估", "加速量产", "国内唯一", "订单饱满", "高增长", "大单封", "涨幅偏离", "强于大盘",
    "看好", "看多", "核心", "龙一", "龙头", "主线", "打板", "排板", "加仓", "先手", "共振",
    "领涨", "强转强", "上车", "主升", "连板", "格局", "反包", "弱转强", "二波", "突破", "看高一线",
    "看涨", "看高", "总龙", "涨停", "首板", "封板", "晋级", "涨幅居前", "回封", "强势", "走强",
    "超预期", "卡位", "转强", "大涨", "拉升", "新高", "上攻", "走高", "冲板", "反弹", "补涨",
    "一字板", "秒板", "主攻", "买入", "买进", "买点", "扫板", "吃肉", "重仓", "建仓", "满仓",
    "进场", "介入", "持有", "锁仓", "做多", "做多头", "空间板", "中军", "强龙", "人气王",
    "爆发", "放量上涨", "上涨", "利好", "增持", "受益", "稀缺", "独家", "最正宗", "弹性最大",
    "上板", "抢筹", "暴涨", "加速板", "卡异动", "涨超", "涨逾", "利润增长", "大增", "冲高",
    "站上", "领跑", "涨幅第一", "强度第一", "逆势上涨", "封单", "净流入",
    "走牛", "强者恒强", "龙首", "升浪", "反包板", "龙回头", "一字预期",
    "放量上攻", "预期差", "弹性大", "高弹性", "景气度提升", "增长潜力", "空间巨大",
    "大幅增长", "大幅提升", "业绩爆发", "盈利增长", "放量大涨", "新订单", "行业领先", "行业第一",
    "领军", "唯一供应商", "独供", "供货商龙头", "受惠", "确定性高", "前排",
    "反核", "反攻", "大阳线", "最强", "抢板", "连阳", "反抽", "新龙", "强封", "冲击新高",
    "一字涨停", "封死", "大肉", "红盘", "回流", "爆炒", "大赚", "盈利", "赚钱效应", "扫货",
    "进攻", "擒龙", "抢先手", "龙二", "一进二", "二进三", "活口", "补仓", "卡龙", "抱团",
    "拉板", "转涨", "拉高", "飙升", "翻红", "突破口", "上行", "向上", "高看",
    "弹性标的", "低估", "翻倍", "业绩增长", "业绩预增", "订单大增", "供不应求", "涨价", "反转", "强于预期",
)
# “分别建仓” is an allocation, while “别再建仓” / “这个别建仓” is a warning.
_STANDALONE_BIE = r"(?<![分个区差特临离告道辞])别"
_BUY_BIE = rf"(?:(?:这个|那个|两个|几个|哪个|每个)别|{_STANDALONE_BIE})"
_NEGATIVE = re.compile(
    rf"(?:不宜|不要|{_BUY_BIE}|不再|切勿|避免|不建议|不能|不敢|不值得|不考虑|不适合|不应该|不打算|"
    r"切忌|(?<!切)勿|暂不|(?<![谨审])慎重?|不)[ \t]*(?:(?:再|继续|盲目|轻易|随意|去|乱|强行|追着)[ \t]*){0,2}"
    r"(?:推荐|持有|持仓|开仓|看多|看涨|看好|追高?|追涨|打板|接力|上车|加仓|买入|低吸|参与|做多|接盘|介入|建仓|抄底|进场)"
)
_NEGATED = re.compile(
    rf"(?:不再|不是|不建议|不会|不可|没有|没能|并非|无需|不能|不|无|未能|未|没|{_STANDALONE_BIE})"
    r"(?:继续|出现|形成|有效|再|是)?(?:看空|看跌|出货|减仓|清仓|割肉|兑现|止损|卖出|退潮|见顶|回避|风险|"
    r"断板|卖掉|卖完|转弱|承接|突破|涨停|跌停|封板|连板|走强|龙头|核心|格局|反包|弱转强|大面|A杀|利空|利好)"
    r"|谨慎(?=\s*(?:建仓|介入|加仓|买入|进场|上车|低吸|抄底))"
    r"|风险(?:解除|消除)|利空出尽|涨跌停|涨停股分析|跌停股分析"
)

_VISION_PROMPT = """你是 A 股复盘情报提取助手。请仔细识别这张复盘截图（可能是淘股吧实盘帖、复盘啦涨停表、龙虎榜或自选笔记），
提取其中提到的所有 A 股股票、代码、原帖多空态度与核心逻辑，严格只返回一个 JSON 对象（不要多余 markdown）：
{
  "title": "一句话标题（25字以内，纯中文）",
  "overall_stance": "看多进攻 | 分歧低吸 | 谨慎防守 | 中性观察",
  "summary": "用 2~3 句纯股民中文概括整张图的核心观点与次日锚定",
  "mentions": [
    {
      "name": "股票简称",
      "code": "6位代码（图里没有就留空字符串）",
      "stance": "BULL | PULLBACK | BEAR | WATCH",
      "logic": "原图提到的上涨逻辑或买卖点（40字以内）"
    }
  ]
}"""

_TEXT_LLM_PROMPT = """你是 A 股复盘情报拆解专家。请从用户粘贴的论坛/大V复盘内容中，提取所有提及的 A 股标的、作者态度与核心逻辑，严格只返回一个 JSON 对象：
{
  "title": "一句话标题（25字以内，纯中文）",
  "overall_stance": "看多进攻 | 分歧低吸 | 谨慎防守 | 中性观察",
  "summary": "2~3 句纯股民中文概括核心观点与操作倾向",
  "mentions": [
    {
      "name": "股票简称",
      "code": "6位代码（未知留空）",
      "stance": "BULL | PULLBACK | BEAR | WATCH",
      "logic": "原帖对该股的核心逻辑或买点（40字以内）"
    }
  ]
}"""


def _extract_json_block(raw: str) -> dict[str, Any] | None:
    text = str(raw or "").strip()
    if not text:
        return None
    # Strip markdown code fences if present
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            try:
                obj = json.loads(m.group(0))
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
    return None


async def _call_multimodal_llm(
    raw_text: str,
    image_base64: str | None,
    settings: Settings | None = None,
    *,
    db: DuckDBClient | None = None,
    usage_out: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """Call OpenAI-compatible LLM (text or vision). Returns (parsed_dict, status_note)."""
    chain = resolve_llm_route_chain(settings=settings, db=db)
    base_url, model, api_key = chain[0]
    if not api_key:
        if image_base64:
            return (
                None,
                "当前未配置大模型密钥，无法直接识图；请在右上角「设置」中填入支持看图的大模型配置，或同时粘贴文字内容。",
            )
        return None, ""
    if not is_current_request_llm_allowed():
        if image_base64:
            return None, "当前全站算力触发预算降级，暂不支持识图；请稍后重试或粘贴文字内容。"
        return None, ""

    if image_base64:
        data_url = (
            image_base64
            if image_base64.startswith("data:image/")
            else f"data:image/png;base64,{image_base64}"
        )
        user_content: Any = [
            {
                "type": "text",
                "text": f"{_VISION_PROMPT}\n补充文字：{raw_text[:1500]}" if raw_text else _VISION_PROMPT,
            },
            {"type": "image_url", "image_url": {"url": data_url}},
        ]
        messages = [{"role": "user", "content": user_content}]
    else:
        messages = [
            {"role": "system", "content": _TEXT_LLM_PROMPT},
            {"role": "user", "content": raw_text[:4000]},
        ]

    out = usage_out if usage_out is not None else {}
    content, _, _ = await call_openai_chat_metered(
        base_url=base_url, model=model, api_key=api_key, **route_metadata(chain[0]),
        messages=messages, temperature=0.2, timeout=35.0, usage_out=out, fallback_routes=chain[1:],
    )
    if content:
        return _extract_json_block(content), ""
    if image_base64:
        return None, "当前模型未能识别图片，请换用支持看图的模型或粘贴文字。"
    return None, ""


def _infer_local_stance(context_snippet: str) -> str:
    # Score the conclusion of a reversal first. Mask negated phrases as a whole.
    text = context_snippet.upper().split("风险提示：")[0].replace("龙头股份", "")
    text = re.sub(r"不但|不只是|不仅", "", text)
    text = re.sub(r"(?:产品|手机|机器人)?出货(?:量|预期|规模|目标|增长|数据|能力|同比|环比|超|达|约|\d)", "", text)
    text = re.sub(r"盈利\s*[-－]", "亏损", text)
    text = re.sub(r"(?:无法|没能|未能|没有|未|没|不)(?:有效)?(?:突破|封板|涨停|站稳|承接)", "走弱", text)
    text = re.sub(r"没有(?:出现)?[^，。]{0,10}低吸|不给低吸", "", text)
    text = re.sub(
        r"止跌回稳|涨跌幅|非推荐|不构成推荐|持仓成本|不做推荐|差点(?:就)?(?:拉板|涨停|封板|反包)|"
        r"未能(?:晋级|反包)|(?:空仓|放弃)观望|无持仓|没有持仓|未持仓|没有买入", " ", text,
    )
    # A past failure should not reverse today's explicit plan. Keep competing
    # instructions separate, e.g. “别追高，等分歧低吸”.
    text = re.sub(r"(?:昨天|昨日|上周)[^，,]{0,25}[，,](?:今天|今日)", "", text)
    for part in reversed(re.split(r"但是|但|不过|然而|反而|转而|[，,](?=等(?:回踩|分歧|低吸))", text)):
        if _NEGATIVE.search(part):
            return "BEAR"
        part = _NEGATED.sub(" ", part)
        if re.search(r"又断板|高度被压制|转弱|后排.{0,10}放弃|走势.{0,4}不好|冲板失败|收盘回落|封板失败", part):
            return "BEAR"
        if re.search(
            r"卖出|卖完|卖了|兑现点|冲高(?:就|要|是|后)?(?:卖|走|兑现)|清仓|止损|核按钮|割肉|见顶|"
            r"派发|出货|净流出|封死地板", part,
        ):
            return "BEAR"
        if re.search(r"(?:低吸|分歧买|回踩买).{0,10}(?:失败|被套|亏钱|大面|亏损)|放弃低吸", part):
            return "BEAR"
        if re.search(r"低吸|分歧买|均线买|回踩买", part):
            return "PULLBACK"
        bear = sum(k in part for k in _BEAR_CUES)
        if re.search(r"(?:跌(?:幅|了|近|超|回)?[：:]?\s*[-－]?|(?<!\d)[-－])\d+(?:\.\d+)?[%％]", part):
            bear += 1
        pullback = sum(k in part for k in _PULLBACK_CUES)
        bull = sum(k in part for k in _BULL_CUES)
        if re.search(r"(?:涨(?:幅|了|近|超)?[：:]?\s*|\+)\d+(?:\.\d+)?[%％]|(?<!\d)[1-9]\d?\s*(?:连板|天\d+板|板(?!块)|进[2-9])", part):
            bull += 1
        if bear and bear >= max(pullback, bull):
            return "BEAR"
        if pullback and pullback >= bull:
            return "PULLBACK"
        if bull:
            return "BULL"
    return "WATCH"


def _clause_bounds(text: str, pos: int, length: int) -> tuple[int, int]:
    """Extract the local Chinese clause around a stock mention without bleeding across sentence boundaries."""
    delimiters = "。！？；;\r\n"
    left = pos
    while left > 0 and text[left - 1] not in delimiters and (pos - left) < 64:
        left -= 1
    right = pos + length
    while right < len(text) and text[right] not in delimiters and (right - (pos + length)) < 72:
        right += 1
    return left, right


def _extract_clause_around(text: str, pos: int, length: int) -> str:
    left, right = _clause_bounds(text, pos, length)
    return text[left:right].strip()


def _shared_predicate(tail: str, size: int, names: str) -> bool:
    """A plural subject governs its whole list, unlike “B这个别建仓”."""
    subject = re.search(
        r"(?:[这那]?[ \t]*(?P<count>[两二三四五六七八九几2-9])[ \t]*[只个支家]|"
        r"(?:均|都)[ \t]*(?:别|不|勿|切勿|要|可|继续|看好|买入|建仓|低吸|持有))",
        tail,
    )
    if not subject:
        return False
    prefix = tail[:subject.start()]
    if re.search(r"[这那]一?[个只支]", prefix) or _infer_local_stance(prefix) != "WATCH":
        return False
    count = subject["count"]
    if count:
        # A classifier by itself does not identify the stocks. Require a
        # predicate, optionally after a stock noun, so “两个交易日” cannot
        # bind the list even when followed by “都不要买入”.
        if not re.match(
            r"[ \t]*(?:股票|个股|标的|公司)?[ \t，,]*(?:均|都|别|不|勿|切勿|要|可|继续|看好|买入|建仓|低吸|持有)",
            tail[subject.end():],
        ):
            return False
    elif re.search(
        r"[一两二三四五六七八九十几\d][ \t]*(?:个[ \t]*)?"
        r"(?:交易日|日|天|周|星期|月|季|年|小时|分钟|板|成|次|点|倍|亿|万|元|[%％])",
        prefix,
    ):
        # In “B这两天都不要买入” 都 refers to the days, not the list.
        return False
    if count in (None, "几"):
        # In “看好A，B、C都别建仓” the nearest list is just B and C.
        return not re.search(r"[，,：:][^，,：:]*[、和与及跟]", names)
    # “看好A，B、C两只都不要买入” retains the independent opinion on A.
    number = int(count) if count.isdigit() else "零一二三四五六七八九".index(count.replace("两", "二"))
    return number == size


def _extract_mentions_from_text_offline(db: DuckDBClient, raw_text: str) -> list[dict[str, Any]]:
    """Deterministic A-share dictionary extraction from Chinese text (works 100% offline)."""
    text = str(raw_text or "").strip()
    if not text:
        return []

    dir_rows = db.fetchall_dicts("SELECT symbol, code, name FROM stock_directory")
    code_map: dict[str, tuple[str, str]] = {}
    name_rows: list[tuple[str, str, str]] = []
    for r in dir_rows:
        sym = str(r["symbol"]).upper()
        code = str(r["code"])
        name = str(r["name"]).strip()
        code_map[code] = (sym, name)
        if len(name) >= 2:
            name_rows.append((name, sym, code))

    # Match longer names first to avoid partial shadowing
    name_rows.sort(key=lambda x: -len(x[0]))

    # Group adjacent references before assigning opinions. Keep the original
    # code-first output order and the bounded evidence window for each stock.
    codes = [(m.start(), m.end(), *code_map[m[1]]) for m in _CODE.finditer(text) if m[1] in code_map]
    names = [
        (pos, pos + len(name), sym, name) for name, sym, code in name_rows
        if (pos := _name_position(name, code, text)) >= 0
    ]
    positions = sorted(codes + names)
    if not positions:
        return []
    clause_sep = re.compile(r"[，,、：:]|(?<![0-9A-Za-z])\.(?![0-9A-Za-z])")
    list_filler = re.compile(r"[ \t，,、：:和与及跟()（）\[\]【】$A-Za-z0-9.]*")
    groups: list[list[tuple[int, int, str, str]]] = []
    cuts: list[int] = []
    for hit in positions:
        if groups:
            _, prev_end, prev_sym, _ = groups[-1][-1]
            gap = text[prev_end:hit[0]]
            hard = re.search(r"[。！？；;\r\n]", gap)
            if not hard and (prev_sym == hit[2] or list_filler.fullmatch(gap)):
                groups[-1].append(hit)
                continue
            # “A，这个别建仓，B” attaches the interposed opinion to A.
            seps = list(clause_sep.finditer(gap))
            cut = hard.end() if hard else seps[-1].end() if seps else len(gap)
            cuts.append(prev_end + cut)
        groups.append([hit])

    contexts: dict[int, str] = {}
    for group, lower, upper in zip(groups, [0, *cuts], [*cuts, len(text)], strict=True):
        first, last = group[0][0], group[-1][1]
        left, right = _clause_bounds(text, first, last - first)
        lower, upper = max(lower, left), min(upper, right)
        # With both a leading and trailing predicate, a comma separates
        # opinions (“看好A，B别建仓”). Keep “A、B” together on either side.
        split = None
        tail = text[last:upper]
        if (
            len(group) > 1 and _infer_local_stance(text[lower:first]) != "WATCH"
            and _infer_local_stance(tail) != "WATCH"
            and not _shared_predicate(tail, len({hit[2] for hit in group}), text[first:last])
        ):
            for a, b in zip(group, group[1:], strict=False):
                if a[2] == b[2]:
                    continue
                gap = text[a[1]:b[0]]
                if sep := clause_sep.search(gap):
                    split = a[1] + sep.end()
                    if sep[0] != "、":
                        break
        for pos, end, _, _ in group:
            start, stop = _clause_bounds(text, pos, end - pos)
            start = max(start, split if split and pos >= split else lower)
            stop = min(stop, split if split and pos < split else upper)
            contexts[pos] = text[start:stop].strip(" \t，,、：:.")

    found: dict[str, dict[str, Any]] = {}

    def record(pos: int, sym: str, name: str) -> None:
        snippet = contexts[pos]
        found[sym] = {
            "symbol": sym,
            "name": name,
            "stance": _infer_local_stance(snippet),
            "logic": snippet[:120],
        }

    for pos, _, sym, name in codes:
        record(pos, sym, name)
    for pos, _, sym, name in names:
        if sym not in found:
            record(pos, sym, name)
            if len(found) >= 18:
                break
    return list(found.values())


def _resolve_mention_symbol(db: DuckDBClient, name: str, code: str) -> tuple[str, str] | None:
    clean_code = re.sub(r"\D", "", str(code or ""))[:6]
    if len(clean_code) == 6:
        row = db.fetchone_dict(
            "SELECT symbol, name FROM stock_directory WHERE code = ? LIMIT 1", [clean_code]
        )
        if row:
            return str(row["symbol"]).upper(), str(row["name"])
        return normalize_symbol(clean_code), str(name or clean_code)

    clean_name = str(name or "").strip()
    if clean_name:
        row = db.fetchone_dict(
            "SELECT symbol, name FROM stock_directory WHERE name = ? LIMIT 1", [clean_name]
        )
        if row:
            return str(row["symbol"]).upper(), str(row["name"])
    return None


def _lookup_stock_price_on_or_near(db: DuckDBClient, symbol: str, trade_date_iso: str) -> float:
    sym = normalize_symbol(symbol)
    for tbl in ("screener_daily_snapshot", "daily_quotes"):
        val = db.fetch_scalar(
            f"SELECT close FROM {tbl} WHERE UPPER(symbol) = ? AND trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
            [sym, trade_date_iso],
        )
        if val is not None and safe_float(val, 0.0) > 0:
            return round(safe_float(val), 2)
    val = db.fetch_scalar(
        "SELECT close FROM kline_cache WHERE UPPER(symbol) = ? AND period = 'day' AND trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
        [sym, trade_date_iso],
    )
    return round(safe_float(val, 0.0), 2)
