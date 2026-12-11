"""12 Configurable L1 Super-Sectors, Sub-Industry Rollups & Curated Sector ETF Anchors (ADR-007).

Solves industry fragmentation (e.g., splitting 大消费 into 19 tiny sub-industries such as
食品 / 百货 / 超市连锁 / 酒店餐饮 / 旅游服务 / 渔业 / 白酒 / 家用电器) and provides
canonical name normalization for bridging KPL, JX, and industry theme namespaces.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SuperSectorSpec:
    sector_id: str
    name: str
    short_name: str
    industries: tuple[str, ...]
    theme_keywords: tuple[str, ...]
    etf_symbols: tuple[str, ...]
    defensive_capable: bool = False


SUPER_SECTORS: tuple[SuperSectorSpec, ...] = (
    SuperSectorSpec(
        sector_id="SUPER_CONSUMER",
        name="大消费",
        short_name="大消费",
        industries=(
            "食品",
            "白酒",
            "啤酒",
            "红黄酒",
            "乳制品",
            "百货",
            "超市连锁",
            "其他商业",
            "商品城",
            "商贸代理",
            "酒店餐饮",
            "旅游服务",
            "旅游景点",
            "家用电器",
            "家居用品",
            "服饰",
            "纺织",
            "日用化工",
            "文教休闲",
            "渔业",
            "影视音像",
            "酿酒",
            "食品饮料",
            "商业百货",
            "零售",
        ),
        theme_keywords=(
            "消费",
            "大消费",
            "百货",
            "零售",
            "商超",
            "超市",
            "免税",
            "白酒",
            "食品",
            "饮料",
            "乳业",
            "乳品",
            "预制菜",
            "餐饮",
            "酒店",
            "旅游",
            "文旅",
            "冰雪",
            "首发经济",
            "银发经济",
            "谷子经济",
            "家电",
            "家居",
            "服装",
            "家纺",
            "纺织服装",
            "跨境电商",
            "水产",
            "渔业",
            "零食",
            "宠物经济",
            "育儿",
            "三胎",
            "婴童",
            "以旧换新",
            "促消费",
        ),
        etf_symbols=("159928.SZ", "515170.SH", "512690.SH", "159766.SZ", "159996.SZ"),
        defensive_capable=True,
    ),
    SuperSectorSpec(
        sector_id="SUPER_AI_COMPUTE",
        name="算力与AI应用",
        short_name="算力AI",
        industries=("软件服务", "IT设备", "互联网", "通信设备", "电信运营", "广告包装", "出版业"),
        theme_keywords=("算力", "智算", "光模块", "CPO", "液冷", "服务器", "数据中心", "AI应用", "大模型", "智能体", "云计算", "鸿蒙", "信创", "数据要素", "铜缆", "光通信"),
        etf_symbols=("159819.SZ", "515880.SH", "515000.SH"),
    ),
    SuperSectorSpec(
        sector_id="SUPER_SEMI_ELEC",
        name="半导体与电子",
        short_name="半导体电子",
        industries=("半导体", "元器件", "电气仪表", "电器仪表", "光学光电子", "消费电子"),
        theme_keywords=("芯片", "半导体", "光刻机", "光刻胶", "存储芯片", "HBM", "PCB", "先进封装", "消费电子", "AI眼镜", "端侧AI", "面板", "国产替代"),
        etf_symbols=("512480.SH", "588200.SH", "515320.SH"),
    ),
    SuperSectorSpec(
        sector_id="SUPER_ROBOT_MFG",
        name="机器人与高端智造",
        short_name="机器人智造",
        industries=("专用机械", "机械基件", "机床制造", "工程机械", "通用机械", "工业机械", "汽车配件", "汽车整车", "摩托车", "轻工机械", "纺织机械", "农用机械", "运输设备"),
        theme_keywords=("机器人", "人形机器人", "减速器", "丝杠", "灵巧手", "PEEK", "工业母机", "智能驾驶", "无人驾驶", "车路云", "汽车零部件", "传感器", "具身智能"),
        etf_symbols=("562500.SH", "516110.SH"),
    ),
    SuperSectorSpec(
        sector_id="SUPER_NEW_ENERGY",
        name="新能源与电力设备",
        short_name="新能源电力",
        industries=("电气设备", "电源设备", "新能源", "光伏", "风电", "电池"),
        theme_keywords=("固态电池", "锂电", "锂矿", "光伏", "风电", "储能", "特高压", "智能电网", "虚拟电厂", "可控核聚变", "核电", "充电桩", "逆变器", "算力电源"),
        etf_symbols=("516160.SH", "515790.SH", "561560.SH"),
    ),
    SuperSectorSpec(
        sector_id="SUPER_PHARMA",
        name="医药生物与医疗",
        short_name="医药医疗",
        industries=("医疗保健", "化学制药", "生物制药", "中成药", "医药商业", "医疗器械"),
        theme_keywords=("医药", "创新药", "CXO", "AI医疗", "脑机接口", "中药", "医疗器械", "合成生物", "减肥药", "多肽", "ADC", "细胞治疗"),
        etf_symbols=("512010.SH", "512170.SH"),
        defensive_capable=True,
    ),
    SuperSectorSpec(
        sector_id="SUPER_DEFENSE_SPACE",
        name="军工与商业航天",
        short_name="军工航天",
        industries=("航空", "船舶", "国防军工", "航天装备", "地面兵装"),
        theme_keywords=("军工", "国防", "商业航天", "卫星", "低空经济", "飞行汽车", "无人机", "eVTOL", "大飞机", "军工电子", "雷达", "北斗", "船舶"),
        etf_symbols=("512660.SH", "512710.SH"),
    ),
    SuperSectorSpec(
        sector_id="SUPER_CYCLICAL_RES",
        name="有色煤炭与顺周期",
        short_name="有色煤炭",
        industries=("小金属", "黄金", "铜", "铝", "铅锌", "稀有金属", "煤炭开采", "焦炭加工", "石油开采", "石油加工", "石油贸易", "普钢", "特种钢", "钢加工", "矿物制品"),
        theme_keywords=("有色", "黄金", "贵金属", "铜", "稀土", "稀土永磁", "小金属", "钨", "锑", "煤炭", "油气", "石油", "钢铁", "资源", "涨价"),
        etf_symbols=("512400.SH", "515220.SH", "518880.SH"),
        defensive_capable=True,
    ),
    SuperSectorSpec(
        sector_id="SUPER_CHEM_MAT",
        name="基础化工与新材料",
        short_name="化工新材",
        industries=("化工原料", "塑料", "橡胶", "化纤", "农药化肥", "染料涂料", "玻璃", "陶瓷", "造纸", "水泥", "其他建材", "建材"),
        theme_keywords=("化工", "磷化工", "氟化工", "钛白粉", "草甘膦", "化纤", "碳纤维", "新材料", "电子特气", "建材", "水泥", "玻璃", "造纸"),
        etf_symbols=("159870.SZ", "516020.SH"),
    ),
    SuperSectorSpec(
        sector_id="SUPER_FIN_PROP",
        name="大金融与地产链",
        short_name="金融地产",
        industries=("银行", "证券", "保险", "多元金融", "全国地产", "区域地产", "房产服务", "园区开发", "建筑工程", "建筑施工", "装修装饰"),
        theme_keywords=("券商", "证券", "金融科技", "互金", "银行", "保险", "跨境支付", "稳定币", "房地产", "地产链", "化债", "并购重组", "基建"),
        etf_symbols=("512880.SH", "512800.SH", "512200.SH"),
    ),
    SuperSectorSpec(
        sector_id="SUPER_DIVIDEND_UTIL",
        name="公用红利与交运",
        short_name="公用红利",
        industries=("火力发电", "水力发电", "新型电力", "供气供热", "水务", "环境保护", "公路", "铁路", "港口", "水运", "空运", "机场", "仓储物流", "公共交通"),
        theme_keywords=("红利", "高股息", "电力", "火电", "水电", "绿电", "燃气", "水务", "环保", "航运", "港口", "物流", "高速", "公用事业", "央企红利"),
        etf_symbols=("510880.SH", "515080.SH", "159611.SZ"),
        defensive_capable=True,
    ),
    SuperSectorSpec(
        sector_id="SUPER_AGRI_GRAIN",
        name="农林牧渔与种业",
        short_name="农业养殖",
        industries=("农业综合", "种植业", "林业", "饲料", "畜禽养殖", "农产品加工"),
        theme_keywords=("农业", "种业", "转基因", "粮食", "猪肉", "养殖", "生猪", "鸡肉", "饲料", "乡村振兴", "农机"),
        etf_symbols=("159825.SZ", "516550.SH"),
        defensive_capable=True,
    ),
)

SUPER_SECTOR_BY_ID: dict[str, SuperSectorSpec] = {s.sector_id: s for s in SUPER_SECTORS}

# Representative A-share sector ETF registry (etf_symbol, etf_name, super_sector_id, sub_sector_name)
CURATED_SECTOR_ETFS: tuple[tuple[str, str, str, str], ...] = (
    ("159928.SZ", "消费ETF", "SUPER_CONSUMER", "大消费"),
    ("515170.SH", "食品饮料ETF", "SUPER_CONSUMER", "食品饮料"),
    ("512690.SH", "酒ETF", "SUPER_CONSUMER", "白酒酿酒"),
    ("159766.SZ", "旅游ETF", "SUPER_CONSUMER", "旅游酒店免税"),
    ("159996.SZ", "家电ETF", "SUPER_CONSUMER", "家用电器"),
    ("159819.SZ", "人工智能ETF", "SUPER_AI_COMPUTE", "AI算力应用"),
    ("515880.SH", "通信ETF", "SUPER_AI_COMPUTE", "光通信算力"),
    ("512480.SH", "半导体ETF", "SUPER_SEMI_ELEC", "半导体芯片"),
    ("588200.SH", "科创芯片ETF", "SUPER_SEMI_ELEC", "科创芯片"),
    ("562500.SH", "机器人ETF", "SUPER_ROBOT_MFG", "人形机器人"),
    ("516160.SH", "新能源ETF", "SUPER_NEW_ENERGY", "新能源电池"),
    ("515790.SH", "光伏ETF", "SUPER_NEW_ENERGY", "光伏设备"),
    ("512010.SH", "医药ETF", "SUPER_PHARMA", "医药生物"),
    ("512170.SH", "医疗ETF", "SUPER_PHARMA", "医疗器械"),
    ("512660.SH", "军工ETF", "SUPER_DEFENSE_SPACE", "国防军工"),
    ("512400.SH", "有色金属ETF", "SUPER_CYCLICAL_RES", "有色金属"),
    ("515220.SH", "煤炭ETF", "SUPER_CYCLICAL_RES", "煤炭开采"),
    ("159870.SZ", "化工ETF", "SUPER_CHEM_MAT", "基础化工"),
    ("512880.SH", "证券ETF", "SUPER_FIN_PROP", "券商"),
    ("512800.SH", "银行ETF", "SUPER_FIN_PROP", "银行"),
    ("512200.SH", "房地产ETF", "SUPER_FIN_PROP", "地产链"),
    ("510880.SH", "红利ETF", "SUPER_DIVIDEND_UTIL", "高股息红利"),
    ("159611.SZ", "电力ETF", "SUPER_DIVIDEND_UTIL", "公用电力"),
    ("159825.SZ", "农业ETF", "SUPER_AGRI_GRAIN", "农林牧渔"),
)

_IND_TO_SUPER: dict[str, tuple[str, str]] = {}
for _spec in SUPER_SECTORS:
    for _ind in _spec.industries:
        _IND_TO_SUPER[_ind.strip()] = (_spec.sector_id, _spec.name)

_THEME_SUFFIX_RE = re.compile(r"(?:概念股|概念|板块|指数|行业|题材)$")
_SPACE_PUNCT_RE = re.compile(r"[\s\-_/·・()（）【】\[\]]+")


def normalize_theme_key(name: str) -> str:
    """Canonicalize a theme/industry name across KPL, JX, and directory namespaces."""
    raw = str(name or "").strip().lower()
    if not raw:
        return ""
    cleaned = _SPACE_PUNCT_RE.sub("", raw)
    stripped = _THEME_SUFFIX_RE.sub("", cleaned)
    return stripped if len(stripped) >= 2 else cleaned


def resolve_super_sector_for_industry(industry: str) -> tuple[str, str] | None:
    """Map a single `stock_directory.industry` string to its L1 Super-Sector `(sector_id, name)`."""
    clean = str(industry or "").strip()
    if not clean or clean in ("A股", "未知", "其他", "综合类"):
        return None
    direct = _IND_TO_SUPER.get(clean)
    if direct is not None:
        return direct
    for spec in SUPER_SECTORS:
        if any(ind in clean or clean in ind for ind in spec.industries if len(ind) >= 2):
            return (spec.sector_id, spec.name)
    return resolve_super_sector_for_theme_name(clean)


def resolve_super_sector_for_theme_name(theme_name: str) -> tuple[str, str] | None:
    """Map a concept/theme name to its primary L1 Super-Sector `(sector_id, name)`."""
    clean = str(theme_name or "").strip()
    if not clean:
        return None
    for spec in SUPER_SECTORS:
        if any(kw in clean for kw in spec.theme_keywords):
            return (spec.sector_id, spec.name)
    return None


def is_defensive_super_sector(sector_id: str) -> bool:
    spec = SUPER_SECTOR_BY_ID.get(str(sector_id or "").strip())
    return bool(spec and spec.defensive_capable)
