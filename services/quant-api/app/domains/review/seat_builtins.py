"""Seed aliases and display-only branch names. No inferred trader identities."""

from typing import Any

# Observed repeatedly in the 30-session archive through 2026-12-25. Match full
# normalized branches, never a broker-wide substring or a person's nickname.
ACTIVE_BRANCHES = frozenset("""
中信建投上海营口路 国泰海通北京安贞门 国信深圳互联网分公司 国信深圳互联网 中信深圳深南中路中信大厦
平安深圳香蜜湖 国泰海通连云港巨龙南路 国信深圳红岭中路 广发广州寺右新马路 国金深圳分公司
国泰海通湛江万豪世家 国泰海通上海虹口区大连路 国泰海通成都天府大道 国新北京亦庄
国泰海通北京中关村南大街 华泰长沙湘江中路 平安绍兴解放大道 浙商杭州五星路 华宝上海东大名路
国泰海通成都龙腾东路 中信浙江分公司 国泰海通深圳红荔西路 国泰海通广州珠江新城 中信东阳吴宁西路
东莞常熟东南大道 国泰海通上海自贸试验区第二分公司 国泰海通上海浦东新区锦康路
国泰海通深圳海岸城海德三道 平安济南解放路 东亚前海苏州分公司 华泰上海浦东新区世纪大道 华源江苏分公司
招商深圳益田路免税商务大厦 平安金华李渔路 开源浙江分公司 国泰海通镇江长江路 东吴上海西藏南路
华泰上海静安区武定路 浙商杭州杭大路
""".split())


DEFAULT_NEWGEN_SEAT_ALIASES: tuple[dict[str, Any], ...] = (
    {
        "alias_id": "seat-builtin-caitianlu",
        "seat_pattern": "华泰证券深圳彩田路",
        "trader_name": "彩田路",
        "tier": "S",
        "style_tag": "新生代大资金主攻",
        "min_wan": 2000.0,
        "typical_wan": 5000.0,
        "shared_branch_risk": False,
        "note": "新生代深圳一线大资金活跃席位，擅长主线容量核心强进攻。",
    },
    {
        "alias_id": "seat-builtin-zmm-gtht",
        "seat_pattern": "国泰海通上海长宁区江苏路",
        "trader_name": "章盟主",
        "tier": "S",
        "style_tag": "百亿核心主升",
        "min_wan": 2500.0,
        "typical_wan": 6000.0,
        "shared_branch_risk": True,
        "note": "原国泰君安上海江苏路合并更名席位，顶级大资金主战通道。",
    },
    {
        "alias_id": "seat-builtin-zmm-gtht2",
        "seat_pattern": "国泰海通上海江苏路",
        "trader_name": "章盟主",
        "tier": "S",
        "style_tag": "百亿核心主升",
        "min_wan": 2500.0,
        "typical_wan": 6000.0,
        "shared_branch_risk": True,
        "note": "原国泰君安上海江苏路简写变体。",
    },
    {
        "alias_id": "seat-builtin-zsd-gtht",
        "seat_pattern": "国泰海通上海中山东路",
        "trader_name": "中山东路",
        "tier": "S",
        "style_tag": "核心主线主攻",
        "min_wan": 2000.0,
        "typical_wan": 4500.0,
        "shared_branch_risk": True,
        "note": "原国泰君安上海中山东路合并更名席位。",
    },
    {
        "alias_id": "seat-builtin-zsxy-gtht",
        "seat_pattern": "国泰海通南京太平南路",
        "trader_name": "作手新一",
        "tier": "S",
        "style_tag": "人气辨识度接力",
        "min_wan": 1000.0,
        "typical_wan": 2200.0,
        "shared_branch_risk": True,
        "note": "原国泰君安南京太平南路合并更名席位。",
    },
    {
        "alias_id": "seat-builtin-xxp-gtht",
        "seat_pattern": "国泰海通宜昌沿江大道",
        "trader_name": "消闲派",
        "tier": "S",
        "style_tag": "高频首板与20cm先锋",
        "min_wan": 1500.0,
        "typical_wan": 3000.0,
        "shared_branch_risk": False,
        "note": "原国泰君安宜昌珍珠路/沿江大道主战席位。",
    },
    {
        "alias_id": "seat-builtin-cxq",
        "seat_pattern": "中国银河大连黄河路",
        "trader_name": "陈小群",
        "tier": "S",
        "style_tag": "龙头接力与分歧卡位",
        "min_wan": 1800.0,
        "typical_wan": 3800.0,
        "shared_branch_risk": True,
        "note": "新生代主线核心龙头接力代表。",
    },
    {
        "alias_id": "seat-builtin-hujialou",
        "seat_pattern": "中信建投北京呼家楼",
        "trader_name": "呼家楼",
        "tier": "S",
        "style_tag": "大容量主线中军",
        "min_wan": 2500.0,
        "typical_wan": 6000.0,
        "shared_branch_risk": True,
        "note": "百亿容量主线核心主力。",
    },
    {
        "alias_id": "seat-builtin-liuyizhonglu",
        "seat_pattern": "招商深圳福华一路",
        "trader_name": "六一中路",
        "tier": "S",
        "style_tag": "格局锁仓接力",
        "min_wan": 2000.0,
        "typical_wan": 4500.0,
        "shared_branch_risk": True,
        "note": "深圳福华一路典型格局席位。",
    },
    {
        "alias_id": "seat-builtin-fangxinxia",
        "seat_pattern": "中信西安朱雀大街",
        "trader_name": "方新侠",
        "tier": "S",
        "style_tag": "大成交趋势与强反包",
        "min_wan": 2500.0,
        "typical_wan": 5000.0,
        "shared_branch_risk": True,
        "note": "西北一线大资金主攻通道。",
    },
    {
        "alias_id": "seat-builtin-kaiyuan-xidajie",
        "seat_pattern": "开源西安西大街",
        "trader_name": "开源西大街",
        "tier": "A",
        "style_tag": "新生代活跃连板",
        "min_wan": 1200.0,
        "typical_wan": 3000.0,
        "shared_branch_risk": True,
        "note": "近期高频上榜的西北新锐活跃游资聚集营业部。",
    },
    {
        "alias_id": "seat-builtin-guoxin-zj",
        "seat_pattern": "国信浙江互联网分公司",
        "trader_name": "浙江互联网",
        "tier": "A",
        "style_tag": "多路江浙活跃资金",
        "min_wan": 1000.0,
        "typical_wan": 2400.0,
        "shared_branch_risk": True,
        "note": "江浙多路短线大资金共用互联网通道。",
    },
    {
        "alias_id": "seat-builtin-guoxin-bj",
        "seat_pattern": "国新北京分公司",
        "trader_name": "国新北京",
        "tier": "A",
        "style_tag": "北方高频题材主攻",
        "min_wan": 1200.0,
        "typical_wan": 2800.0,
        "shared_branch_risk": False,
        "note": "近期高频上榜的新锐大资金席位。",
    },
    {
        "alias_id": "seat-builtin-suntianlu",
        "seat_pattern": "国盛宁波桑田路",
        "trader_name": "宁波桑田路",
        "tier": "A",
        "style_tag": "连板接力先锋",
        "min_wan": 1200.0,
        "typical_wan": 2500.0,
        "shared_branch_risk": False,
        "note": "华东活跃连板接力代表。",
    },
)
