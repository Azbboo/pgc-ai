"""Curated A-Share Mainline -> 4-Tier Industry-Chain Taxonomy & Strict Noise Blacklist.

Used by the 3-lens Diffusion Engine (`relative_lag`, `leader_spillover`, `industry_chain`) to:
  1. Eliminate broad style, regional, financial-report, and giant ecosystem tags
     (e.g. 中字头 / 国有企业 / 阿里巴巴概念 / 广东省 / 融资融券) from sub-segment discovery.
  2. Provide structured Upstream -> Core Component -> Equipment -> Downstream sub-segment chains
     for major A-share mainlines.
"""

from __future__ import annotations

from dataclasses import dataclass

# Broad style, regional, financial-report, and mega-ecosystem tags that NEVER qualify as a sub-segment
NOISE_THEME_TOKENS: tuple[str, ...] = (
    "中字头",
    "国有企业",
    "央企",
    "国企改革",
    "地方国资",
    "专精特新",
    "融资融券",
    "转融券",
    "深股通",
    "沪股通",
    "陆股通",
    "富时罗素",
    "标普道琼斯",
    "MSCI",
    "证金",
    "汇金",
    "社保",
    "高股息",
    "破净",
    "低价股",
    "超跌",
    "次新",
    "股权转让",
    "并购重组",
    "举牌",
    "摘帽",
    "ST",
    "中报",
    "三季报",
    "一季报",
    "年报",
    "预增",
    "预盈",
    "业绩",
    "一带一路",
    "西部大开发",
    "粤港澳",
    "长三角",
    "京津冀",
    "雄安",
    "自贸区",
    "成渝",
    "东北",
    "海南",
    "新疆",
    "西藏",
    "深圳",
    "上海",
    "北京",
    "广东",
    "浙江",
    "江苏",
    "山东",
    "福建",
    "四川",
    "湖北",
    "湖南",
    "安徽",
    "河南",
    "河北",
    "陕西",
    "重庆",
    "天津",
    "辽宁",
    "武汉",
    "成都",
    "杭州",
    "南京",
    "西安",
    "苏州",
    "广州",
    "青岛",
    "合肥",
    "长沙",
    "郑州",
    "厦门",
    "百元股",
    "高价股",
    "机构重仓",
    "基金重仓",
    "大盘股",
    "小盘股",
    "微盘股",
    "创业板",
    "科创板",
    "主板",
    "阿里巴巴概念",
    "腾讯概念",
    "百度概念",
    "字节跳动",
    "字节概念",
    "华为概念",
    "小米概念",
    "苹果概念",
    "特斯拉",
    "人工智能",
    "数字经济",
    "信创",
    "新能源车",
    "新能源汽车",
    "生物质能",
    "垃圾分类",
    "碳中和",
    "绿色电力",
    "储能概念",
    "人民币贬值",
    "出口",
    "出海",
    "新质生产力",
    "新型工业化",
    "乡村振兴",
    "实控人变更",
    "金融概念",
    "基础建设",
    "烟草",
)


@dataclass(frozen=True)
class ChainTierSpec:
    tier_key: str     # UPSTREAM | COMPONENT | EQUIPMENT | DOWNSTREAM
    tier_label: str   # 上游材料 | 核心部件 | 中游设备 | 下游应用
    keywords: tuple[str, ...]
    fallback_name: str


@dataclass(frozen=True)
class MainlineChainSpec:
    parent_keywords: tuple[str, ...]
    tiers: tuple[ChainTierSpec, ...]


MAINLINE_CHAIN_SPECS: tuple[MainlineChainSpec, ...] = (
    MainlineChainSpec(
        parent_keywords=("算力", "智算", "AI", "人工智能", "数据中心"),
        tiers=(
            ChainTierSpec("UPSTREAM", "上游材料", ("PCB", "覆铜板", "石英", "光芯片", "存储芯片", "工业气体", "电子特气"), "算力PCB/材料"),
            ChainTierSpec("COMPONENT", "核心部件", ("光通信", "光模块", "CPO", "铜缆", "高速连接", "AI芯片", "GPU", "AMD", "连接器", "元器件"), "光通信/高速连接"),
            ChainTierSpec("EQUIPMENT", "中游设备", ("液冷", "散热", "服务器", "电源", "交换机", "数据中心", "IDC", "柴油发电", "UPS", "智能电网"), "液冷散热/算力电源"),
            ChainTierSpec("DOWNSTREAM", "下游应用", ("AI应用", "端侧AI", "算力租赁", "智能体", "国产软件", "在线办公", "AI医疗", "多模态", "云计算", "VPN"), "AI应用/端侧AI"),
        ),
    ),
    MainlineChainSpec(
        parent_keywords=("华为", "鸿蒙", "昇腾"),
        tiers=(
            ChainTierSpec("UPSTREAM", "上游材料", ("PCB", "光刻胶", "石英", "半导体材料", "存储芯片", "覆铜板", "工业气体"), "上游芯片材料"),
            ChainTierSpec("COMPONENT", "核心部件", ("华为海思", "光通信", "传感器", "射频", "连接器", "元器件", "光学镜头", "芯片"), "昇腾/海思核心件"),
            ChainTierSpec("EQUIPMENT", "中游设备", ("消费电子", "智能驾驶", "服务器", "液冷", "汽车电子", "折叠屏", "智能家居"), "终端硬件/智驾"),
            ChainTierSpec("DOWNSTREAM", "下游应用", ("鸿蒙", "国产软件", "端侧AI", "AI应用", "在线办公", "财税数字化", "虚拟人", "数据要素"), "鸿蒙生态/应用"),
        ),
    ),
    MainlineChainSpec(
        parent_keywords=("芯片", "半导体", "国产替代", "集成电路", "PCB"),
        tiers=(
            ChainTierSpec("UPSTREAM", "上游材料", ("石英", "工业气体", "光刻胶", "电子气体", "硅片", "靶材", "湿电子化学品", "特种气体", "新材料"), "半导体材料/特气"),
            ChainTierSpec("COMPONENT", "核心部件", ("PCB", "存储芯片", "HBM", "AI芯片", "光学镜头", "传感器", "元器件", "模拟芯片", "功率半导体", "面板"), "芯片设计/元器件"),
            ChainTierSpec("EQUIPMENT", "中游设备", ("光刻机", "半导体设备", "先进封装", "封测", "仪器仪表", "激光", "测试设备", "EDA"), "设备与封装检测"),
            ChainTierSpec("DOWNSTREAM", "下游应用", ("光通信", "端侧AI", "消费电子", "AI应用", "智能驾驶", "汽车芯片", "物联网"), "端侧AI/光通信"),
        ),
    ),
    MainlineChainSpec(
        parent_keywords=("机器人", "人形机器人"),
        tiers=(
            ChainTierSpec("UPSTREAM", "上游材料", ("PEEK", "稀土永磁", "碳纤维", "特种钢", "镁合金", "轻量化", "新材料"), "PEEK/碳纤维材料"),
            ChainTierSpec("COMPONENT", "核心部件", ("减速器", "丝杠", "传感器", "电机电控", "电机", "空心杯", "伺服", "轴承", "发电机", "灵巧手"), "减速器/电机/传感器"),
            ChainTierSpec("EQUIPMENT", "中游设备", ("工业母机", "机床", "激光", "仪器仪表", "机器视觉", "自动化", "工业机器人"), "工业母机/激光检测"),
            ChainTierSpec("DOWNSTREAM", "下游应用", ("智能驾驶", "智能家居", "汽车零部件", "智能制造", "端侧AI", "医疗器械", "物流"), "具身智能/场景应用"),
        ),
    ),
    MainlineChainSpec(
        parent_keywords=("商业航天", "航天", "卫星"),
        tiers=(
            ChainTierSpec("UPSTREAM", "上游材料", ("碳纤维", "3D打印", "高温合金", "钛合金", "特种材料", "石英", "新材料"), "箭体复合材料"),
            ChainTierSpec("COMPONENT", "核心部件", ("雷达", "相控阵", "激光", "军工电子", "燃气轮机", "传感器", "航空发动机", "电源", "元器件"), "相控阵/载荷部件"),
            ChainTierSpec("EQUIPMENT", "中游设备", ("大飞机", "通用航空", "卫星制造", "火箭", "军工", "航空装备", "光通信", "仪器仪表"), "火箭/航空整装"),
            ChainTierSpec("DOWNSTREAM", "下游应用", ("卫星导航", "卫星通信", "北斗", "低空经济", "无人机", "时空大数据"), "卫星导航/通信运营"),
        ),
    ),
    MainlineChainSpec(
        parent_keywords=("低空", "飞行汽车", "无人机"),
        tiers=(
            ChainTierSpec("UPSTREAM", "上游材料", ("碳纤维", "复合材料", "轻量化", "固态电池", "锂电池"), "碳纤维/航空电池"),
            ChainTierSpec("COMPONENT", "核心部件", ("电机", "电控", "雷达", "传感器", "航空发动机", "飞控"), "飞控/电机雷达"),
            ChainTierSpec("EQUIPMENT", "中游设备", ("无人机", "eVTOL", "通航", "航空装备", "空管"), "无人机/空管系统"),
            ChainTierSpec("DOWNSTREAM", "下游应用", ("卫星导航", "通用航空", "基建", "物流", "智慧交通"), "通航运营/基建"),
        ),
    ),
    MainlineChainSpec(
        parent_keywords=("光通信", "光模块", "CPO", "通信"),
        tiers=(
            ChainTierSpec("UPSTREAM", "上游材料", ("光芯片", "石英", "光纤", "磷化铟", "PCB"), "光芯片/光纤材料"),
            ChainTierSpec("COMPONENT", "核心部件", ("光模块", "CPO", "铜缆", "高速连接", "连接器", "激光"), "光模块/高速铜缆"),
            ChainTierSpec("EQUIPMENT", "中游设备", ("交换机", "液冷", "服务器", "路由器", "测试设备"), "交换机/液冷配套"),
            ChainTierSpec("DOWNSTREAM", "下游应用", ("数据中心", "IDC", "算力租赁", "云计算", "卫星通信"), "智算中心/卫星通信"),
        ),
    ),
    MainlineChainSpec(
        parent_keywords=("固态电池", "锂电", "新能源", "电池"),
        tiers=(
            ChainTierSpec("UPSTREAM", "上游材料", ("硫化物", "锂矿", "电解液", "正极", "负极", "隔膜", "锆", "钴"), "硫化物/上游材料"),
            ChainTierSpec("COMPONENT", "核心部件", ("固态电解质", "电芯", "电池结构件", "热管理", "BMS"), "固态电芯/热管理"),
            ChainTierSpec("EQUIPMENT", "中游设备", ("锂电设备", "干法电极", "激光", "检测设备", "逆变器"), "干法电极/设备"),
            ChainTierSpec("DOWNSTREAM", "下游应用", ("低空经济", "储能", "充电桩", "特高压", "智能电网"), "低空/储能应用"),
        ),
    ),
    MainlineChainSpec(
        parent_keywords=("军工", "国防"),
        tiers=(
            ChainTierSpec("UPSTREAM", "上游材料", ("碳纤维", "高温合金", "钛合金", "稀土永磁", "隐身材料"), "航空航天材料"),
            ChainTierSpec("COMPONENT", "核心部件", ("军工电子", "雷达", "航空发动机", "红外", "芯片", "传感器"), "军工电子/航发"),
            ChainTierSpec("EQUIPMENT", "中游设备", ("无人机", "船舶", "导弹", "航空装备", "商业航天"), "无人机/船舶总装"),
            ChainTierSpec("DOWNSTREAM", "下游应用", ("卫星导航", "低空经济", "军贸", "海洋经济"), "卫星/军贸交付"),
        ),
    ),
    MainlineChainSpec(
        parent_keywords=("医药", "创新药", "医疗"),
        tiers=(
            ChainTierSpec("UPSTREAM", "上游材料", ("原料药", "医药中间体", "生命科学", "基因测序"), "上游原料/耗材"),
            ChainTierSpec("COMPONENT", "核心部件", ("CXO", "合成生物", "多肽", "ADC", "细胞治疗"), "CXO/创新管线"),
            ChainTierSpec("EQUIPMENT", "中游设备", ("医疗器械", "体外诊断", "内窥镜", "脑机接口"), "高端医疗器械"),
            ChainTierSpec("DOWNSTREAM", "下游应用", ("AI医疗", "医疗服务", "医药商业", "中药"), "AI医疗/商业终端"),
        ),
    ),
    MainlineChainSpec(
        parent_keywords=("电力", "核电", "电网"),
        tiers=(
            ChainTierSpec("UPSTREAM", "上游材料", ("铀矿", "超导", "铜", "硅钢", "特种钢"), "超导/核燃料材料"),
            ChainTierSpec("COMPONENT", "核心部件", ("变压器", "开关", "继电保护", "阀门", "燃气轮机"), "变压器/核电阀门"),
            ChainTierSpec("EQUIPMENT", "中游设备", ("特高压", "智能电网", "核电", "可控核聚变", "电网设备"), "特高压/可控核聚变"),
            ChainTierSpec("DOWNSTREAM", "下游应用", ("虚拟电厂", "绿电", "储能", "抽水蓄能", "算力电源"), "虚拟电厂/算力电力"),
        ),
    ),
    MainlineChainSpec(
        parent_keywords=("消费", "大消费", "百货", "零售", "食品", "白酒", "旅游", "免税", "餐饮", "商超"),
        tiers=(
            ChainTierSpec("UPSTREAM", "上游食材", ("渔业", "水产", "养殖", "乳制品", "农林牧渔", "食品加工"), "水产/乳品/食材原料"),
            ChainTierSpec("COMPONENT", "品牌食饮", ("食品", "食品饮料", "白酒", "啤酒", "零食", "预制菜", "饮料"), "品牌食品/白酒零食"),
            ChainTierSpec("EQUIPMENT", "商超百货", ("百货", "商业百货", "零售", "超市", "商超", "跨境电商", "家电", "家居"), "百货商超/以旧换新"),
            ChainTierSpec("DOWNSTREAM", "文旅免税", ("酒店餐饮", "餐饮", "旅游", "免税", "文旅", "首发经济", "冰雪", "谷子经济"), "餐饮文旅/免税首发"),
        ),
    ),
    MainlineChainSpec(
        parent_keywords=("红利", "高股息", "煤炭", "有色", "资源", "顺周期"),
        tiers=(
            ChainTierSpec("UPSTREAM", "资源上游", ("煤炭", "石油", "油气", "黄金", "铜", "小金属", "稀土"), "煤炭油气/有色金属"),
            ChainTierSpec("COMPONENT", "公用能源", ("火电", "水电", "电力", "燃气", "水务", "核电"), "公用电力/现金流资产"),
            ChainTierSpec("EQUIPMENT", "交运港口", ("港口", "航运", "公路", "铁路", "物流"), "交运港口/高息资产"),
            ChainTierSpec("DOWNSTREAM", "金融高息", ("银行", "保险", "央企", "红利", "高股息"), "大金融/高股息防御"),
        ),
    ),
)


def is_noise_sub_theme(name: str, *, parent_name: str = "") -> bool:
    """Return True if a candidate theme is a noisy broad/regional/style/ecosystem bucket."""
    clean = str(name or "").strip()
    if len(clean) < 2 or clean == parent_name:
        return True
    if clean.endswith(("省", "市", "板块", "概念股")) and len(clean) <= 5:
        return True
    return any(tok in clean for tok in NOISE_THEME_TOKENS)


def find_chain_spec(parent_name: str) -> MainlineChainSpec | None:
    """Return the closest curated 4-tier industry-chain spec for a mainline name."""
    for spec in MAINLINE_CHAIN_SPECS:
        if any(pk in parent_name for pk in spec.parent_keywords):
            return spec
    return None


def match_chain_tier(parent_name: str, sub_name: str) -> tuple[str, str] | None:
    """If `sub_name` belongs to an industry-chain tier of `parent_name`, return (tier_key, tier_label)."""
    spec = find_chain_spec(parent_name)
    if spec is None:
        return None
    for tier in spec.tiers:
        if any(kw in sub_name for kw in tier.keywords):
            return tier.tier_key, tier.tier_label
    return None
