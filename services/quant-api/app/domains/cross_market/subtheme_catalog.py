"""Dated membership is resolved separately. No company is an explicit mention by association."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Narrow membership aliases only. An industry umbrella can exhaust all eight
# extra slots. Scoring and news matching still use the original concepts.
_JX_ALIASES = {
    "SUB:CYBERSEC": ("VPN",),
    "SUB:XINCHUANG": ("操作系统",),
    "SUB:AI_COMPUTE": ("光通信",),
    "SUB:AI_EDGE": ("端侧AI",),
    "SUB:ROBOTICS": ("电机电控",),
    "SUB:METALS_GOLD": ("黄金",),
    "SUB:CONSUMER_IP": ("文创产品",),
}


_LIBRARY_IDS = {
    "CYBERSEC": (("406", "397"), ("880901",)),
    "XINCHUANG": (("254", "39"), ("880762", "880711", "880916")),
    "AI_COMPUTE": (("65", "194", "212", "398"), ("880656", "880670", "880685", "880669")),
    "SEMI_EQUIP": (("83", "9", "74", "195", "129"), ("880672", "880716")),
    "AI_EDGE": (("301", "260", "196", "118"), ("880541", "880566")),
    "ROBOTICS": (("84", "395", "200", "314"), ("880675", "880912")),
    "AERO_SPACE": (("226", "96", "224", "228"), ("880546", "880528", "880616")),
    "INNO_PHARMA": (("338", "186", "149"), ("880652", "880681", "880729")),
    "NUCLEAR_PWR": (("164", "49", "179", "367"), ("880537", "880666", "880520", "880964")),
    "SOLAR_STORAGE": (("169", "142", "22", "158"), ("880742", "880684", "880655", "880638")),
    "METALS_GOLD": (("75", "207", "144", "175"), ("880521", "880505")),
    "AUTO_DRIVE": (("99", "52", "55", "247"), ("880552", "880659", "880580")),
    "QUANTUM": (("219",), ("880943",)),
    "BCI_MEDTECH": (("91", "204"), ("880733", "880747")),
    "CN_TECH_EXPORT": (("241",), ("880941",)),
    "OIL_SHIPPING": (("339", "128"), ("880728", "880750", "880553")),
    "FINTECH_PAY": (("262", "143", "335"), ("880609", "880967", "880592")),
    "CONSUMER_IP": (("266", "98", "332", "331"), ("880617", "880707", "880692")),
}


@dataclass(frozen=True)
class Subtheme:
    code: str
    name: str
    secid: str
    leaders: tuple[str, ...]
    anchors: tuple[str, ...]
    concepts: tuple[str, ...]
    keywords: tuple[str, ...]
    kpl_theme_ids: tuple[str, ...]
    concept_symbols: tuple[str, ...]

    @property
    def concept_names(self) -> tuple[str, ...]:
        return self.concepts + _JX_ALIASES.get(self.code, ())

    @property
    def etf(self) -> str:
        return self.secid.split(".")[1]

    @property
    def yahoo_symbol(self) -> str:
        return self.etf


def _theme(code, name, secid, leaders, anchors, concepts, keywords) -> Subtheme:
    return Subtheme(
        "SUB:" + code,
        name,
        secid,
        tuple(leaders.split()),
        tuple(anchors.split()),
        tuple(concepts.split()),
        tuple(keywords.split("|")),
        *_LIBRARY_IDS[code],
    )


CATALOG = (
    _theme(
        "CYBERSEC",
        "网络安全与AI安全",
        "105.CIBR",
        "CRWD PANW NET",
        "002268 688561 002439 300369 688023 300454 002212 601360 688489 688030 300768 300659 603232 003029 300579 688244 688152 688225 300311 300352 300386",
        "网络安全 数据安全 信息安全 商用密码 AI安全",
        "网络攻击|网络安全|AI安全|数据安全|密码|零信任|勒索|漏洞|Gemini Titanium|cybersecurity|cyber security|cyber model|cyberattack|ransomware|zero trust|CrowdStrike|Palo Alto|Cloudflare",
    ),
    _theme(
        "XINCHUANG",
        "信创与基础软件",
        "107.IGV",
        "PLTR MSFT ORCL",
        "600536 000066 002368 688692 688111 300598 300339 300496 301236 603019 000034 688118 300036 600588 688058 603138 688258",
        "信创 国产操作系统 国产数据库 基础软件",
        "信创|基础软件|自主可控|操作系统|数据库|鸿蒙|Palantir|Microsoft|Oracle|enterprise software|database|operating system",
    ),
    _theme(
        "AI_COMPUTE",
        "AI算力与光模块",
        "105.SMH",
        "NVDA AVGO ANET",
        "300308 300502 300394 002281 300620 000988 688313 688498 301205 603083 300570 000977 601138 000938 603019 688256 002463 000063",
        "光模块 算力租赁 液冷服务器 CPO",
        "算力|光模块|光互连|液冷|AI芯片|英伟达|博通|Nvidia|Broadcom|Arista Networks|AI computing|optical transceiver|GPU",
    ),
    _theme(
        "SEMI_EQUIP",
        "半导体设备与存储",
        "105.SOXX",
        "ASML AMAT MU",
        "002371 688012 688072 688120 300604 300567 688082 688037 688361 603986 688525 301308 688766 688008 300223 000021 002409",
        "半导体设备 存储芯片 光刻机",
        "半导体设备|存储芯片|光刻机|美光|HBM|DRAM|NAND|semiconductor equipment|Micron|Applied Materials",
    ),
    _theme(
        "AI_EDGE",
        "AI端侧与消费电子",
        "107.XLK",
        "AAPL QCOM ARM",
        "002475 002241 300433 002938 002273 300115 002600 688608 603893 688018 300458 688332 688049 688036",
        "消费电子 智能眼镜 AI手机",
        "端侧AI|AI端侧|消费电子|苹果公司|高通|AI手机|智能眼镜|Apple|Qualcomm|edge AI|smartphone",
    ),
    _theme(
        "ROBOTICS",
        "人形机器人与具身智能",
        "105.BOTZ",
        "TSLA ISRG",
        "002050 601689 688017 002472 002896 603728 688160 002747 300124 603662 300024 002527 301368 003021 603667 603119",
        "人形机器人 具身智能 减速器",
        "人形机器人|具身智能|humanoid|robotics|embodied AI|Optimus|Intuitive Surgical|Tesla|特斯拉",
    ),
    _theme(
        "AERO_SPACE",
        "商业航天与国防军工",
        "107.ITA",
        "RKLB LMT",
        "600118 601698 600879 002025 000901 001270 688568 300762 002465 688375 600760 600893 000768 002149 000547",
        "商业航天 卫星互联网 航天装备",
        "商业航天|卫星互联网|国防军工|火箭发射|commercial space|SpaceX|Rocket Lab|Lockheed Martin|aerospace",
    ),
    _theme(
        "INNO_PHARMA",
        "创新药与生物科技",
        "107.XBI",
        "LLY NVO",
        "600276 688235 002422 688180 600196 688062 688192 688266 688331 688578 688506 000963 300199 002294",
        "创新药 减肥药 抗体药物",
        "创新药|生物科技|减肥药|GLP-1|ADC|biotech|Eli Lilly|Novo Nordisk|司美格鲁肽|礼来",
    ),
    _theme(
        "NUCLEAR_PWR",
        "核电与算力电力",
        "107.URA",
        "CEG VST",
        "601985 003816 601611 600875 601727 002438 000777 603169 002318 002366 002266 600406 000400 600312 600089",
        "核电 核能 小型核反应堆",
        "核电|核能|算力电力|nuclear|SMR|uranium|Constellation Energy|Vistra",
    ),
    _theme(
        "SOLAR_STORAGE",
        "光伏储能与固态电池",
        "107.TAN",
        "FSLR ALB",
        "601012 300274 600438 688223 688599 002459 605117 688390 300763 300750 300014 002460 300073 688005 002812 002074",
        "光伏逆变器 储能 固态电池",
        "光伏|储能|固态电池|solid-state battery|energy storage|solar power|First Solar|Albemarle",
    ),
    _theme(
        "METALS_GOLD",
        "铜铝资源与贵金属",
        "107.COPX",
        "GLD FCX",
        "601899 600547 600489 600988 002155 000975 600362 000630 000878 601600 000807 000933 603993 601168 000426",
        "黄金概念 铜矿 电解铝",
        "铜价|铝价|金价|贵金属|电解铝|铜矿|copper|aluminum|gold prices|Freeport-McMoRan",
    ),
    _theme(
        "AUTO_DRIVE",
        "智能驾驶与车联网",
        "105.DRIV",
        "TSLA UBER",
        "002920 688326 603596 600699 002906 002405 002373 002869 300552 603236 300638 300496 603197 601799 601127",
        "智能驾驶 车联网 车路协同",
        "智能驾驶|自动驾驶|车联网|无人驾驶|robotaxi|autonomous driving|self-driving|Tesla|Uber|特斯拉",
    ),
    _theme(
        "QUANTUM",
        "量子计算与前沿科技",
        "105.QTUM",
        "IONQ RGTI",
        "688027 300520 000555 002281 600487 600522 000066 300768 003029 600797 300620 688262 603232 002335",
        "量子通信 量子计算",
        "量子计算|量子通信|量子科技|量子芯片|quantum|IonQ|Rigetti",
    ),
    _theme(
        "BCI_MEDTECH",
        "脑机接口与AI医疗",
        "107.IHI",
        "TEM DXCM",
        "301293 688626 688580 688273 002173 300753 000516 600775 002195 300793 002362 002230 300253 688271 300760",
        "脑机接口 AI医疗",
        "脑机接口|AI医疗|医疗人工智能|brain-computer|Neuralink|medical AI|Tempus AI|Dexcom",
    ),
    _theme(
        "CN_TECH_EXPORT",
        "跨境出海与中概科技",
        "107.KWEB",
        "BABA PDD",
        "300866 300592 002803 002640 301381 301376 002315 600415 603128 300729 301498 301606 688208 002444 688169",
        "跨境电商 出海品牌",
        "跨境电商|品牌出海|中概股|阿里巴巴|拼多多|Alibaba|Pinduoduo|Temu|Chinese ADR|cross-border e-commerce",
    ),
    _theme(
        "OIL_SHIPPING",
        "油气能源与航运周期",
        "107.XLE",
        "XOM ZIM",
        "601857 600028 600938 601808 600968 600583 002353 600256 601919 600026 601872 601975 603565 600798 001205",
        "油气开采 航运 油运",
        "油价|原油|油气开采|航运|油运|crude oil|oil prices|shipping rates|Exxon|Zim Integrated",
    ),
    _theme(
        "FINTECH_PAY",
        "金融科技与跨境支付",
        "105.FINX",
        "COIN PYPL",
        "600570 300674 300348 300377 300033 300059 000997 300773 300130 002537 300468 300872 002987 000555 301208",
        "金融科技 跨境支付 数字人民币",
        "金融科技|跨境支付|数字人民币|稳定币|fintech|cross-border payments|stablecoin|Coinbase|PayPal",
    ),
    _theme(
        "CONSUMER_IP",
        "文娱IP与新消费",
        "107.XLY",
        "NFLX DIS",
        "002292 301011 002862 300459 300364 603533 002555 002517 002624 300413 300251 601595 600576 002878",
        "影视院线 潮玩经济 IP经济",
        "文娱IP|新消费|潮玩|票房|影视院线|Netflix|Disney|streaming video|box office|迪士尼|奈飞",
    ),
)
BY_CODE = {t.code: t for t in CATALOG}
LEADER_NAMES = dict(
    zip(
        "CRWD PANW NET PLTR MSFT ORCL NVDA AVGO ANET ASML AMAT MU AAPL QCOM ARM TSLA ISRG RKLB LMT LLY NVO CEG VST FSLR ALB GLD FCX UBER IONQ RGTI TEM DXCM BABA PDD XOM ZIM COIN PYPL NFLX DIS".split(),
        "众击 帕洛阿尔托 云闪 帕兰提尔 微软 甲骨文 英伟达 博通 阿里斯塔 阿斯麦 应用材料 美光 苹果 高通 安谋 特斯拉 直觉外科 火箭实验室 洛克希德马丁 礼来 诺和诺德 星座能源 维斯特拉 第一太阳能 雅保 黄金基金 自由港 优步 离子量子 里盖蒂 坦帕斯 德康医疗 阿里巴巴 拼多多 埃克森美孚 以星航运 加密交易平台 贝宝 奈飞 迪士尼".split(),
        strict=True,
    )
)


def _pattern(theme: Subtheme) -> re.Pattern:
    # Avoid substring matches such as NET in internet and ARM in pharma.
    words = (*theme.keywords, theme.name, *theme.concepts)
    parts = [
        r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])" if k.isascii() else re.escape(k) for k in words
    ]
    tickers = "|".join((theme.etf, *theme.leaders))
    return re.compile("(?i:" + "|".join(parts) + r")|(?<![A-Za-z0-9])(?:" + tickers + r")(?![A-Za-z0-9])")


_PATTERNS = {t.code: _pattern(t) for t in CATALOG}


def match_codes(text: str) -> list[str]:
    return [code for code, pattern in _PATTERNS.items() if pattern.search(text)]


def display_text(text: str) -> str:
    return re.sub(
        r"(?i)DuckDB|Redis|Massive|Polygon|OPRA|(?<![a-z])(?:API|NaN|DNA)(?![a-z])|JSON|MeoZ|Eastmoney|Yahoo|undefined|Infinity|scumbag",
        "相关资料",
        text,
    )
