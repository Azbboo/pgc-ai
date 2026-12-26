"""Exclude factor, ownership, geographic and duplicate concepts before ranking."""

import re

from app.domains.review.panoramic.diffusion_taxonomy import NOISE_THEME_TOKENS

from .subtheme_catalog import CATALOG

# Exact Pseudo-Theme Blacklist (broad style / financial / ownership / geo / board tags)
PSEUDO_THEME_EXACT = frozenset({
    # Ownership / Governance / Style / Factor
    "国有企业", "央企", "国企改革", "中特估", "中字头", "中字头概念",
    "高股息", "高股息精选", "破净股", "破净股概念", "低价股", "百元股",
    "大盘股", "微盘股", "次新股", "超跌", "ST板块", "ST摘帽",
    "股权转让", "并购重组", "壳资源", "举牌", "实控人变更", "分拆上市预期", "再融资",
    "高送转", "送转预期", "送转填权", "专精特新", "创投", "可转债", "REITs",
    "一季报增长", "中报增长", "三季报增长", "年报增长", "年报预增", "业绩增长",
    "融资融券", "沪深股通", "深股通", "沪股通", "标普", "MSCI", "富时罗素",
    "科创板", "北交所", "高校", "平台经济", "数字经济", "新型工业化", "新型城镇化",
    "乡村振兴", "就业概念", "外贸", "一带一路", "中欧概念", "海峡两岸", "远东开发",
    "基础建设", "PPP概念", "金融概念", "新材料概念",
    # Conglomerate / Umbrella / Non-thematic
    "中电科重组", "电科系", "中科系", "中船系",
    "人工智能", "华为概念", "腾讯概念", "字节概念", "阿里巴巴概念", "百度概念",
    "机器人概念", "芯片", "算力", "汽车类", "汽车零部件", "化工", "通信", "医药",
    "银行", "证券", "保险", "地产链", "零售", "食品饮料", "酿酒", "军工",
    # Geographic / Provinces / Free Trade Zones
    "广东省", "浙江", "江苏省", "湖北省", "四川省", "云南省", "宁夏回族自治区",
    "广西壮族自治区", "甘肃省", "西藏自治区", "重庆市", "陕西省", "湖南", "福建",
    "深圳", "上海", "武汉", "海南", "新疆", "雄安新区", "粤港澳", "成渝经济圈",
    "西部大开发", "振兴东北", "黑龙江自贸区", "天津自贸区",
})

PSEUDO_THEME_REGEX = re.compile(
    r"(季报|中报|年报|预增|预盈|扭亏|送转|破净|高股息|国企|国有|央企|中特估|中字头|"
    r"低价股|百元股|大盘股|微盘股|次新|超跌|摘帽|ST|股权转让|并购重组|壳资源|举牌|再融资|"
    r"融资融券|股通|标普|MSCI|富时|可转债|REITs|专精特新|科创板|北交所|"
    r"自贸区|经济圈|新区|振兴东北|西部大开发|一带一路|海峡两岸|粤港澳|"
    r"昨日涨停|昨日连板|昨日炸板|昨日首板|财报|业绩|低价|百元|指数|沪深300|中证|上证|派系|系$|自贸|区域)", re.I
)

# Map narrow KPL themes that belong to one of the 18 subthemes so dual-source doesn't duplicate
KPL_TO_SUBTHEME_DEDUP: dict[str, str] = {
    "减速器": "SUB:ROBOTICS",
    "电机电控": "SUB:ROBOTICS",
    "物理AI": "SUB:ROBOTICS",
    "光通信": "SUB:AI_COMPUTE",
    "PCB概念": "SUB:AI_COMPUTE",
    "VPN": "SUB:CYBERSEC",
    "国产软件": "SUB:XINCHUANG",
    "操作系统": "SUB:XINCHUANG",
    "自主可控": "SUB:XINCHUANG",
    "端侧AI": "SUB:AI_EDGE",
    "消费电子": "SUB:AI_EDGE",
    "商业航天": "SUB:AERO_SPACE",
    "卫星导航": "SUB:AERO_SPACE",
    "核电": "SUB:NUCLEAR_PWR",
    "铀矿": "SUB:NUCLEAR_PWR",
    "储能": "SUB:SOLAR_STORAGE",
    "光伏": "SUB:SOLAR_STORAGE",
    "黄金": "SUB:METALS_GOLD",
    "小金属概念": "SUB:METALS_GOLD",
    "智能驾驶": "SUB:AUTO_DRIVE",
    "脑机接口": "SUB:BCI_MEDTECH",
    "石油石化": "SUB:OIL_SHIPPING",
    "航运": "SUB:OIL_SHIPPING",
    "跨境支付": "SUB:FINTECH_PAY",
    "财税数字化": "SUB:FINTECH_PAY",
}


_REGIONS = frozenset((
    "北京 天津 上海 重庆 河北 河南 云南 辽宁 黑龙江 湖南 安徽 山东 新疆 江苏 浙江 江西 湖北 广西 甘肃 山西 "
    "内蒙古 陕西 吉林 福建 贵州 广东 青海 西藏 四川 宁夏 海南 台湾 香港 澳门"
).split())
_WRAPPER = re.compile(r"(?:板块|概念|指数|行业|主题)+$")
_REGION_SUFFIX = re.compile(r"(?:(?:维吾尔|壮族|回族)?自治区|特别行政区|省|市)$")
_DENIED_ROOTS = frozenset(_WRAPPER.sub("", n) for n in PSEUDO_THEME_EXACT)
_NOISE = tuple(t for t in NOISE_THEME_TOKENS if t not in _REGIONS)


def allowed_concept(name, count):
    name = (name or "").strip()
    root = _WRAPPER.sub("", name).strip()
    if not root or root in _DENIED_ROOTS or _REGION_SUFFIX.sub("", root) in _REGIONS:
        return False
    return bool(name and 10 <= (count or 0) <= 350
                and not PSEUDO_THEME_REGEX.search(name) and not PSEUDO_THEME_REGEX.search(root)
                and not any(token in name for token in _NOISE))


def mapped_subtheme(code, name):
    raw = code.removeprefix("KPL:")
    for theme in CATALOG:
        if raw in theme.concept_symbols or name in theme.concept_names:
            return theme.code
    return KPL_TO_SUBTHEME_DEDUP.get(name)
