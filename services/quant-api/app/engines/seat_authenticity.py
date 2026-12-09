"""Four-Dimension Hot-Money Seat Authenticity Verifier & Multi-Day Mainline Classifier.

Solves two classic A-share post-market review blind spots:
1. Seat Spoofing / Piggybacking / Shared-Quant Branches (游资套用席位/蹭席/混居量化):
   Evaluates every Dragon-Tiger seat across 4 dimensions:
     (1) Capital size vs. the trader's typical ticket threshold
     (2) Same-day two-sided wash/T-trading ratio (buy ≈ sell)
     (3) Known multi-strategy / quantitative shared brokerage branches
     (4) Stock-fit & Lasa-retail piggyback trap (buy-1 solo + Lasa crowd / weak small stock)
   Outputs 4 transparent grades:
     HIGH (高可信真席) | SUSPECT (疑似蹭席) | MIXED_QUANT (混居量化) | SPOOF_RISK (警惕套壳)
     plus LASA (拉萨散户席) & NORMAL (普通席位).

2. Multi-Day Mainline vs. Oversold Rebound Classifier (真主线 vs 超跌反抽):
   Prevents a 1-day rebound inside a multi-week downtrend (e.g. CPO/光通信 after 10 days of decline)
   from ever being mislabeled as a sustained mainline.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.utils.math_safe import safe_div, safe_float


@dataclass(frozen=True)
class TraderFingerprint:
    name: str
    min_wan: float          # Below this ticket size -> likely same-branch small piggyback
    typical_wan: float      # Typical active ticket size
    style_hint: str
    shared_branch_risk: bool = False


# Real A-share top hot-money typical ticket-size fingerprints (in 万元)
TRADER_PROFILES: dict[str, TraderFingerprint] = {
    "章盟主": TraderFingerprint("章盟主", 2500.0, 6000.0, "百亿体量，偏好大成交中军与主线核心", True),
    "呼家楼": TraderFingerprint("呼家楼", 2500.0, 6000.0, "大开大合，偏好大容量主线核心", True),
    "方新侠": TraderFingerprint("方新侠", 2500.0, 5000.0, "擅长大成交趋势中军与强反包", True),
    "炒股养家": TraderFingerprint("炒股养家", 2000.0, 4500.0, "通道优势强，聚焦情绪核心与主线龙一", True),
    "六一中路": TraderFingerprint("六一中路", 2000.0, 4500.0, "高位接力与锁仓格局", True),
    "原六一中路": TraderFingerprint("原六一中路", 2000.0, 4500.0, "高位接力与格局锁仓", True),
    "六一路": TraderFingerprint("六一路", 2000.0, 4500.0, "高位接力锁仓", True),
    "中山东路": TraderFingerprint("中山东路", 2000.0, 4500.0, "主线核心强势进攻", True),
    "陈小群": TraderFingerprint("陈小群", 1800.0, 3800.0, "趋势龙头与分歧核心打板", True),
    "彩田路": TraderFingerprint("彩田路", 2000.0, 5000.0, "新生代深圳一线大资金，擅长主线容量核心强进攻", False),
    "开源西大街": TraderFingerprint("开源西大街", 1200.0, 3000.0, "西北新锐活跃游资聚集营业部，连板主攻凌厉", True),
    "浙江互联网": TraderFingerprint("浙江互联网", 1000.0, 2400.0, "江浙多路短线大资金共用互联网通道", True),
    "国新北京": TraderFingerprint("国新北京", 1200.0, 2800.0, "北方高频题材主攻席位", False),
    "小鳄鱼": TraderFingerprint("小鳄鱼", 1800.0, 3800.0, "情绪转折点与核心龙头博弈", True),
    "赵老哥": TraderFingerprint("赵老哥", 1800.0, 4000.0, "老牌一线，擅长主升龙头接力", True),
    "消闲派": TraderFingerprint("消闲派", 1500.0, 3000.0, "高胜率首板与20cm弹性先锋", False),
    "毛老板": TraderFingerprint("毛老板", 2000.0, 4500.0, "大资金容量趋势主攻", True),
    "上塘路": TraderFingerprint("上塘路", 1200.0, 2500.0, "次日溢价兑现节奏快，谨防高开砸盘", False),
    "作手新一": TraderFingerprint("作手新一", 1000.0, 2200.0, "人气辨识度接力，营业部跟风资金多", True),
    "宁波桑田路": TraderFingerprint("宁波桑田路", 1200.0, 2500.0, "活跃连板接力", False),
    "玉兰路": TraderFingerprint("玉兰路", 1200.0, 2500.0, "短线连板与主线核心", False),
    "温州帮": TraderFingerprint("温州帮", 1200.0, 2500.0, "强控盘短炒，兑现较猛", False),
    "湖州劳动路": TraderFingerprint("湖州劳动路", 1200.0, 2500.0, "活跃游资接力", False),
    "低位挖掘": TraderFingerprint("低位挖掘", 1000.0, 2000.0, "擅长低位首板挖掘", False),
    "苏南帮": TraderFingerprint("苏南帮", 1200.0, 2500.0, "短线接力波段", False),
}

DEFAULT_HOT_PROFILE = TraderFingerprint("活跃游资", 1000.0, 2200.0, "一线/区域活跃游资席位", False)

# Well-known brokerage branches heavily shared by quantitative funds & multi-desk capital
SHARED_QUANT_BRANCH_KEYWORDS = (
    "中国国际金融上海分公司",
    "中金上海分公司",
    "中国国际金融上海黄浦区湖滨路",
    "国泰海通总部",
    "国泰君安总部",
    "华泰营业总部",
    "华泰总部",
    "瑞银上海",
    "摩根大通",
    "高盛",
    "华鑫上海分公司",
    "华鑫上海宛平南路",
    "华鑫上海金山",
    "开源西安太华路",
    "麦高北京第二分公司",
    "中信上海分公司",
)


def is_shared_quant_branch(norm_seat_name: str) -> bool:
    return any(k in norm_seat_name for k in SHARED_QUANT_BRANCH_KEYWORDS)


def verify_seat_authenticity(
    *,
    role_type: str,
    trader_name: str,
    norm_seat_name: str,
    buy_wan: float,
    sell_wan: float,
    net_wan: float,
    is_buy_side: bool,
    is_buy1_solo: bool,
    buy1_ratio: float,
    lasa_buy_seat_count: int,
    stock_amount_yi: float,
    stock_pct_chg: float,
    stock_turnover_rate: float,
) -> dict[str, Any]:
    """Run 4-dimension authenticity verification on a single Dragon-Tiger seat row."""
    active_wan = max(buy_wan, sell_wan)
    min_side = min(buy_wan, sell_wan)
    max_side = max(buy_wan, sell_wan, 1e-6)
    wash_ratio = safe_div(min_side, max_side, 0.0) if (buy_wan >= 400 and sell_wan >= 400) else 0.0

    # 1. Lasa retail seats
    if role_type == "LASA":
        return {
            "auth_grade": "LASA",
            "auth_label": "拉萨散户席",
            "auth_tone": "down",
            "auth_reason": f"东方财富拉萨系散户集散席位（买{buy_wan:.0f}万/卖{sell_wan:.0f}万），高位多为散户接盘。",
        }

    # 2. Northbound channel
    if role_type == "NORTH":
        return {
            "auth_grade": "HIGH",
            "auth_label": "北向通道",
            "auth_tone": "purple",
            "auth_reason": f"沪深股通北向通道资金（净额{net_wan:+.0f}万），偏波段或量化配置。",
        }

    # 3. Institution seats (detect real inst vs fake-inst same-day T-trading!)
    if role_type == "INST":
        if wash_ratio >= 0.55 and min_side >= 800:
            return {
                "auth_grade": "MIXED_QUANT",
                "auth_label": "疑似假机构做T",
                "auth_tone": "gold",
                "auth_reason": f"机构席位同日买{buy_wan:.0f}万/卖{sell_wan:.0f}万双边对倒（对倒比{wash_ratio*100:.0f}%），大概率为量化或借通道做T。",
            }
        if active_wan < 800:
            return {
                "auth_grade": "SUSPECT",
                "auth_label": "小额机构存疑",
                "auth_tone": "gold",
                "auth_reason": f"机构席位动用仅{active_wan:.0f}万，体量偏小，警惕小私募借机构马甲上榜。",
            }
        return {
            "auth_grade": "HIGH",
            "auth_label": "高可信机构",
            "auth_tone": "optic",
            "auth_reason": f"机构专用单向动用{active_wan/10000:.2f}亿（净额{net_wan:+.0f}万），资金成色较纯。",
        }

    # 4. Quantitative / Known shared quant brokerage branch
    if role_type == "QUANT" or is_shared_quant_branch(norm_seat_name):
        tag_nm = trader_name or "知名混居席位"
        return {
            "auth_grade": "MIXED_QUANT",
            "auth_label": "混居量化",
            "auth_tone": "gold",
            "auth_reason": f"「{tag_nm}」属于多路资金/量化高频混居营业部（买{buy_wan:.0f}万/卖{sell_wan:.0f}万），次日早盘易高开砸盘，勿当单一真游资格局看。",
        }

    # 5. Same-day symmetric wash / T-trading on any hot-money seat
    if wash_ratio >= 0.45 and min_side >= 500:
        return {
            "auth_grade": "MIXED_QUANT",
            "auth_label": "双边做T/混居",
            "auth_tone": "gold",
            "auth_reason": f"同日买{buy_wan:.0f}万同时卖{sell_wan:.0f}万（对倒比{wash_ratio*100:.0f}%），属高频做T或多路资金同席位分歧，非单向锁仓主攻。",
        }

    # 6. Normal unnamed seat
    if role_type != "HOT" or not trader_name:
        return {
            "auth_grade": "NORMAL",
            "auth_label": "常规席位",
            "auth_tone": "optic",
            "auth_reason": f"常规营业部席位（买{buy_wan:.0f}万/卖{sell_wan:.0f}万）。",
        }

    # 7. Famous named hot-money seat -> 4-dimension fingerprint check
    prof = TRADER_PROFILES.get(trader_name, DEFAULT_HOT_PROFILE)

    # Dimension 4: Spoof / lure-retail trap detection (买榜借名套壳诱多)
    if is_buy_side and net_wan > 0:
        if lasa_buy_seat_count >= 2 and (active_wan < prof.min_wan or is_buy1_solo or stock_amount_yi < 4.5):
            return {
                "auth_grade": "SPOOF_RISK",
                "auth_label": "警惕套壳",
                "auth_tone": "down",
                "auth_reason": f"「{trader_name}」同营业部买{buy_wan:.0f}万且买榜混入{lasa_buy_seat_count}路拉萨散户，谨防借大佬席位名气套壳诱多、次日竞价收割。",
            }
        if is_buy1_solo and buy1_ratio >= 0.48 and active_wan < prof.min_wan * 0.9 and (stock_pct_chg < 5.0 or stock_turnover_rate >= 35.0):
            return {
                "auth_grade": "SPOOF_RISK",
                "auth_label": "警惕套壳",
                "auth_tone": "down",
                "auth_reason": f"借「{trader_name}」著名营业部买一独大（占买五{buy1_ratio*100:.0f}%）但仅{buy_wan:.0f}万且个股偏弱/高换手，高度疑似套用席位博次日溢价。",
            }

    # Dimension 1: Ticket-size threshold check (小单蹭席)
    if active_wan < prof.min_wan:
        return {
            "auth_grade": "SUSPECT",
            "auth_label": "疑似蹭席",
            "auth_tone": "gold",
            "auth_reason": f"该席位仅动用{active_wan:.0f}万，明显低于「{trader_name}」常规出手门槛（{prof.min_wan:.0f}万+），大概率为同营业部小资金蹭席。",
        }

    # Shared popular branch on tiny/illiquid stock below half typical size
    if prof.shared_branch_risk and active_wan < prof.typical_wan * 0.55 and 0 < stock_amount_yi < 3.5:
        return {
            "auth_grade": "SUSPECT",
            "auth_label": "疑似蹭席",
            "auth_tone": "gold",
            "auth_reason": f"「{trader_name}」所在热门营业部开户众多，在仅成交{stock_amount_yi:.1f}亿的小盘票上动用{active_wan:.0f}万，标的体量与大佬常态不符。",
        }

    # Passed all 4 checks -> High-Confidence Genuine Hot-Money Seat!
    amt_str = f"{active_wan/10000:.2f}亿" if active_wan >= 10000 else f"{active_wan:.0f}万"
    dir_txt = "单向主买" if net_wan >= 0 else "大额兑现"
    return {
        "auth_grade": "HIGH",
        "auth_label": "高可信真席",
        "auth_tone": "up" if net_wan >= 0 else "down",
        "auth_reason": f"单笔动用{amt_str}达「{trader_name}」常态门槛（{prof.min_wan:.0f}万+），无对倒做T痕迹，{dir_txt}可信度高。",
    }


def classify_theme_multiday(
    *,
    theme_name: str,
    pct_today: float,
    main_net_today_yi: float,
    zt_count: int,
    has_multi_board: bool,
    prior_4d_pct: float,
    prior_9d_pct: float,
    cum_5d_pct: float,
    cum_10d_pct: float,
    net_5d_yi: float,
    top_days_5d: int,
    has_history: bool,
) -> dict[str, Any]:
    """Strictly classify a theme into 5 honest A-share tiers using 5D/10D persistence & trend.

    Tiers:
      - 持续主线 (Sustained Mainline: multi-day uptrend + repeated leadership + net inflow)
      - 主线发酵 (Fermenting Mainline: multi-day strengthening + heavy capital building)
      - 新启动试错 (New Trial Ignition: non-downtrend fresh breakout needing next-day confirmation)
      - 超跌反抽 (Oversold Rebound: multi-day downtrend bouncing today — NEVER labeled mainline!)
      - 支线轮动 (Sub-line Rotation: single-day pulse without trend or echelon backing)
    """
    p_today = safe_float(pct_today, 0.0)
    p4 = safe_float(prior_4d_pct, 0.0)
    p9 = safe_float(prior_9d_pct, 0.0)
    c5 = safe_float(cum_5d_pct, p_today)
    c10 = safe_float(cum_10d_pct, p_today)
    n5 = safe_float(net_5d_yi, main_net_today_yi)
    td5 = max(1, int(top_days_5d))

    # Determine transparent trend position first
    if not has_history:
        trend_pos = "待多日验证"
        if p_today >= 3.5 and zt_count >= 4:
            tier_tag = "新启动试错"
        else:
            tier_tag = "支线轮动"
        evidence = f"今日 {p_today:+.1f}%（本地缺少近10日板块序列，暂按新启动/轮动保守定性）"
        return {
            "tier_tag": tier_tag,
            "trend_pos": trend_pos,
            "cum_5d_pct": round(c5, 2),
            "cum_10d_pct": round(c10, 2),
            "prior_9d_pct": round(p9, 2),
            "net_5d_yi": round(n5, 1),
            "top_days_5d": td5,
            "evidence_text": evidence,
        }

    # Real 10-day history available -> strict veteran discipline
    is_deep_downtrend = p9 <= -7.5 and c10 <= 0.5
    is_medium_downtrend = p9 <= -5.0 and c10 <= -2.0

    if c10 >= 2.0 and c5 >= 3.0 and td5 >= 3 and n5 > 0 and (zt_count >= 3 or has_multi_board):
        tier_tag = "持续主线"
        trend_pos = "上升趋势"
        evidence = f"10日累涨 {c10:+.1f}% · 5日 {c5:+.1f}% · 近5日 {td5} 天居前 · 5日净流 {n5:+.0f}亿（右侧趋势+持续领涨，真主线）"
    elif is_deep_downtrend or is_medium_downtrend:
        # Strict anti-CPO-trap rule: a multi-day downtrend NEVER gets "持续主线"!
        if td5 >= 4 and n5 >= 150.0 and c5 >= 5.0 and p_today >= 5.0:
            tier_tag = "主线发酵"
            trend_pos = "超跌修复"
            evidence = f"前9日曾深跌 {p9:+.1f}%（10日仍 {c10:+.1f}%），但近5日连续 {td5} 天居前且大资金净买 {n5:+.0f}亿，正尝试超跌转势发酵，待站稳右侧再认绝对主线"
        else:
            tier_tag = "超跌反抽"
            trend_pos = "下降通道"
            evidence = f"前9日连跌 {p9:+.1f}% · 10日仍 {c10:+.1f}% · 近5日仅 {td5} 天居前（属下降通道超跌反抽，切忌当成大主升浪盲目格局）"
    elif c5 >= 3.5 and td5 >= 3 and n5 >= 20.0:
        tier_tag = "主线发酵"
        trend_pos = "震荡转强" if c10 < 2.0 else "上升趋势"
        evidence = f"5日累涨 {c5:+.1f}% · 10日 {c10:+.1f}% · 近5日 {td5} 天居前 · 5日净流 {n5:+.0f}亿（主线资金持续聚焦发酵）"
    elif p9 > -6.0 and p_today >= 2.8 and (zt_count >= 3 or main_net_today_yi >= 25.0) and td5 <= 2:
        tier_tag = "新启动试错"
        trend_pos = "震荡突破" if c10 >= 0 else "修复企稳"
        evidence = f"前9日震荡 {p9:+.1f}% · 今日放量首启 {p_today:+.1f}%（{zt_count}涨停），处于试错启动首日，看明日能否走出持续性"
    elif p4 <= -3.0 and p_today >= 2.5:
        tier_tag = "超跌反抽"
        trend_pos = "下降通道"
        evidence = f"前4日回调 {p4:+.1f}% · 今日单日反抽 {p_today:+.1f}%，缺乏多日持续性，按短线反抽看待"
    else:
        tier_tag = "支线轮动"
        trend_pos = "上升趋势" if c10 >= 2.0 else ("下降通道" if c10 <= -3.0 else "震荡整理")
        evidence = f"5日 {c5:+.1f}% · 10日 {c10:+.1f}% · 近5日 {td5} 天居前，属场内支线轮动节奏"

    return {
        "tier_tag": tier_tag,
        "trend_pos": trend_pos,
        "cum_5d_pct": round(c5, 2),
        "cum_10d_pct": round(c10, 2),
        "prior_9d_pct": round(p9, 2),
        "net_5d_yi": round(n5, 1),
        "top_days_5d": td5,
        "evidence_text": evidence,
    }
