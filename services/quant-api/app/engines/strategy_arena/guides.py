"""Strategy scenario categories, pure-Chinese trader playbooks & active parameter translators."""

from __future__ import annotations

from typing import Any

from app.engines.strategy_arena.models import EMOTION_LABEL_MAP
from app.utils.math_safe import safe_float

STRATEGY_CATEGORIES: list[dict[str, Any]] = [
    {"key": "auction", "label": "早盘竞价", "order": 1, "default_collapsed": False},
    {"key": "breakout", "label": "盘中突破打板", "order": 2, "default_collapsed": False},
    {"key": "pullback", "label": "分歧反包低吸", "order": 3, "default_collapsed": False},
    {"key": "trend_rotation", "label": "趋势轮动（波段）", "order": 4, "default_collapsed": False},
    {"key": "flow", "label": "资金共振", "order": 5, "default_collapsed": False},
    {"key": "observation", "label": "观察位策略", "order": 6, "default_collapsed": True},
]

CATEGORY_BY_KEY: dict[str, dict[str, Any]] = {c["key"]: c for c in STRATEGY_CATEGORIES}

_STRATEGY_CATEGORY_MAP: dict[str, str] = {
    "r08_weak_to_strong": "auction",
    "auction_hunter": "auction",
    "r03_leader_relay": "auction",
    "r09_anti_nuke": "auction",
    "first_board": "breakout",
    "vol_breakout": "breakout",
    "weak_to_strong": "pullback",
    "broken_board_rebound": "pullback",
    "mainline_leader_dip": "pullback",
    "sector_resonance_trend": "trend_rotation",
    "inst_vcp_breakout": "trend_rotation",
    "trend_core_dip_v2": "trend_rotation",
    "consumer_dividend_rotation": "trend_rotation",
    "hotmoney_resonance": "flow",
    "first_board_pullback": "observation",
}

STRATEGY_GUIDES: dict[str, dict[str, Any]] = {
    "r08_weak_to_strong": {
        "core_logic": (
            "捕捉昨日处于主线风口但尾盘炸板或巨震分歧的强势股，次日早盘竞价不跌反涨、温和放量高开，"
            "说明隔夜筹码完成换手且场外资金抢筹意愿强烈，属于典型的分歧转一致溢价买点。"
        ),
        "best_stage_note": "最适合情绪启动、发酵与良性分歧期；退潮期与冰点期严禁重仓接力。",
        "entry_discipline": "09:25 竞价定格确认高开幅度与竞价占昨量比达标后，开盘承接不破分时均价线低吸或顺势跟进。",
        "risk_warnings": [
            "若竞价高开超过 +6% 易透支当日空间，需防资金兑现砸盘。",
            "脱离当前市场主线题材的孤立个股，弱转强持续性往往较差。",
            "盘中跌破竞价开盘价且反抽无力，说明抢筹资金反水，不可恋战。",
        ],
        "exit_discipline": "以当日分时均价线与前日分歧低点作为防守止损线，次日冲高不封板及时分批止盈。",
    },
    "auction_hunter": {
        "core_logic": (
            "围绕早盘 09:25 集合竞价的资金抢筹信号，结合主线题材强度、竞价量比与开盘溢价甜区，"
            "筛选开盘即获合力资金认同、具备冲板或强势拉升潜力的早盘核心标的。"
        ),
        "best_stage_note": "主升启动与发酵期胜率最高；高潮一致后次日需缩小单笔仓位防高开低走。",
        "entry_discipline": "优先聚焦板块排名前列且处于温和红开甜区的标的，开盘 5 分钟内确认承接放量再介入。",
        "risk_warnings": [
            "09:20 前的虚假高开挂单不可轻信，必须以 09:25 真实成交定格结果为准。",
            "全市场情绪退潮或主线明显熄火时，高开抢筹极易演变为一日游闷杀。",
            "避免追买同题材第 4 名以后的跟风后排，一旦前排炸板后排回撤最快。",
        ],
        "exit_discipline": "开盘 15 分钟若量能萎缩且跌破开盘价 1.5% 以上需果断防守；次日不板兑现利润。",
    },
    "r03_leader_relay": {
        "core_logic": (
            "锁定 2 至 4 板区间的主线连板核心龙头，要求早盘竞价温和红开且量能充分换手，"
            "既避免缩量一字顶死买不到，也回避过度爆量透支接力资金的接飞刀行情。"
        ),
        "best_stage_note": "适合启动、发酵及健康分歧期换手晋级；退潮期连板高度受压时禁止盲目接力。",
        "entry_discipline": "等待 09:25 竞价量比与高开幅度落在温和换手甜区，开盘回踩分时均价线获支撑或上板瞬间确认。",
        "risk_warnings": [
            "连板高度接近监管异动红线或板块内中位股大面积掉队时，谨慎接力。",
            "若早盘竞价直接大幅低开或巨量出货，说明龙头筹码松动。",
            "未看到板块内首板或二板梯队助攻的孤龙，晋级难度显著提升。",
        ],
        "exit_discipline": "连板股断板次日不能快速弱转强反包则果断止盈/止损，严禁把短线接力做成中线被套。",
    },
    "r09_anti_nuke": {
        "core_logic": (
            "专门捕捉非退潮环境下、主线核心股断板次日早盘遭遇恐慌性低开但竞价出现明显资金承接放量的修复机会，"
            "博弈情绪错杀后的日内大长腿或反抽溢价。"
        ),
        "best_stage_note": "仅限非熊市及启动、发酵、高潮期的活跃题材核心；退潮期低开多为真核按钮，严禁抄底。",
        "entry_discipline": "09:25 竞价低开但竞价成交占昨量比达标，开盘 3~5 分钟不再创新低且迅速翻红放量时轻仓介入。",
        "risk_warnings": [
            "若开盘直接跌破竞价低点并向跌停板滑落，说明恐慌盘尚未出清，立即放弃。",
            "非核心跟风杂毛断板低开几乎没有资金救援，只看辨识度核心。",
            "属于左侧博弈反抽战法，单票仓位应低于主升顺势战法。",
        ],
        "exit_discipline": "以开盘竞价低点下方 1.5% 作为硬止损，日内冲高不能封板则在次日早盘冲高兑现。",
    },
    "first_board": {
        "core_logic": (
            "在盘中实时追踪首次涨停的换手健康首板，剔除一字板与高开透支板，"
            "并叠加封单成比、开板次数与所属板块涨停助攻数双重校验，防止在炸板潮中盲目打板吃面。"
        ),
        "best_stage_note": "情绪启动期与发酵期赚钱效应最强；全市场炸板率飙升或退潮期必须自动空仓停手。",
        "entry_discipline": "优先选择早盘及午盘前完成首次封板、板块至少有 2 家以上涨停助攻、封单充足的领涨首板。",
        "risk_warnings": [
            "盘中全市场炸板率超过警戒线时，打板极易当天大幅回撤吃面。",
            "尾盘偷袭封板或反复开板超过 1 次的烂板，次日溢价往往偏低。",
            "前期 10 日涨幅已透支或下方均线未走平的高位首板，易成为出货诱多。",
        ],
        "exit_discipline": "次日集合竞价低于预期且开盘半小时不能转强冲板，按纪律及时兑现或止损。",
    },
    "vol_breakout": {
        "core_logic": (
            "挖掘底部或横盘整理后当日量比健康放大、实体阳线站稳 5 日线的初起动能股，"
            "在主力资金刚刚进场建仓或启动波段的第一时间捕捉放量突破信号。"
        ),
        "best_stage_note": "启动、发酵与良性分歧轮动期均适用；退潮期放量滞涨易成诱多。",
        "entry_discipline": "量比落在 1.5~3.0 倍温和放大区间且当日涨幅在 +2.5%~+9.5% 之间，尾盘站稳分时均价线低吸介入。",
        "risk_warnings": [
            "量比超过 4 倍的异常爆量若伴随长上影线，往往是老主力借机派发筹码。",
            "成交额过小（不足 2 亿）的冷门股流动性差，容易出现假突破后阴跌。",
            "若股价上方紧邻前期密集套牢区且板块无题材联动，持续性有限。",
        ],
        "exit_discipline": "以突破当日阳线实体半分位或 5 日均线作为防守止损线，波段沿 5/10 日线持有。",
    },
    "weak_to_strong": {
        "core_logic": (
            "针对昨日冲高回落、炸板或收出明显分歧阴线的活跃标的，观察今日是否带量反包转强，"
            "确认昨日抛压已充分换手释放，多头资金重新掌控盘面节奏。"
        ),
        "best_stage_note": "适合情绪启动、分歧转一致与发酵期；连续退潮期容易出现反包失败双头杀。",
        "entry_discipline": "盘中涨幅放量突破昨日分歧高点或盘中实体反包确立时跟进，避免在弱势横盘时提前左侧猜测。",
        "risk_warnings": [
            "若今日量能无法匹配昨日分歧成交量（缩量假反包），午后极易再度回落。",
            "昨日跌停或放量破位的个股，单日反包通常以减亏解套盘抛压为主。",
            "需结合所属板块今日强弱，板块熄火下的单兵反包慎追。",
        ],
        "exit_discipline": "反包阳线低点或 5 日均线为硬止损，次日不能延续强势则果断落袋。",
    },
    "broken_board_rebound": {
        "core_logic": (
            "追踪前期曾走出 2 板以上或强主线涨停但昨日炸板分歧的标的，次日早盘选择温和红开（+1.2%~+5.5%），"
            "既能承接昨日炸板获利盘，又避开过高一致高开与监管异动红线，博弈反包二波。"
        ),
        "best_stage_note": "仅建议在启动与发酵期使用；冰点、分歧加剧与退潮期断板反包成功率明显下降。",
        "entry_discipline": "关注早盘温和红开在 +1.5%~+4.5% 甜区且开盘迅速承接昨日炸板区间筹码的标的，回踩均价线低吸。",
        "risk_warnings": [
            "高开超过 +5.5% 容易引来昨日被套资金集中兑现，形成高开低走大面。",
            "近 10 日累计涨幅过大触发监管异动红线的标的，接力性价比急剧降低。",
            "断板日若放巨量长阴跌破核心支撑且板块无新催化，不宜强行博反包。",
        ],
        "exit_discipline": "以当日开盘价下方 2% 或昨日断板低点做防守，反包不涨停次日冲高兑现。",
    },
    "mainline_leader_dip": {
        "core_logic": (
            "聚焦大成交容量的主线趋势中军或板块核心权重，要求近 5 日保持清晰多头趋势，"
            "趁盘中缩量回踩 5 日均线附近分歧低吸，赚取主升趋势中枢上移的稳健波段收益。"
        ),
        "best_stage_note": "贯穿发酵、良性分歧与高潮轮动期，容量大、容错率高于纯情绪小票。",
        "entry_discipline": "等待缩量回踩距 5 日线 ±2.5% 甜区内、分时不再放量下杀时分批低吸，不追盘中脉冲拉升。",
        "risk_warnings": [
            "若回踩时伴随明显放量长阴砸破 5 日线，说明主力资金正在出货而非洗盘。",
            "大成交中军爆发力不如连板妖股，需要耐心按均线节奏持仓，切忌频繁追涨杀跌。",
            "一旦核心题材逻辑证伪或行业景气度反转，中军破位杀跌会呈阴跌趋势。",
        ],
        "exit_discipline": "有效跌破 10 日均线（连续两日收不回）无条件止损，波段加速偏离 5 日线过大可高抛减仓。",
    },
    "hotmoney_resonance": {
        "core_logic": (
            "结合龙虎榜真实游资与机构席位净买入合力（自动剔除散户集中营与量化对倒干扰），"
            "叠加市场人气升温但尚未过度拥挤的阈值区间，筛选有大资金真金白银锁仓做多的共振标的。"
        ),
        "best_stage_note": "适合启动、发酵及良性分歧期；当人气排名过度拥挤或大盘退潮时需防合力瓦解。",
        "entry_discipline": "确认游资/机构净买额达标且市场人气排名温和靠前时，趁次日分歧回踩均价线或 5 日线承接低吸。",
        "risk_warnings": [
            "全网大V和散户一致看多、情绪过热拥挤时，往往意味着接盘资金耗尽。",
            "若榜上买一为短线一日游量化席位且次日直接低开核按钮，不可盲信昨日榜单。",
            "需核对个股是否仍处于主线核心，远离纯冷门题材的偶发上榜股。",
        ],
        "exit_discipline": "跟随主流席位锁仓节奏，放量滞涨或跌破上榜日均价防守位及时离场。",
    },
    "first_board_pullback": {
        "core_logic": (
            "识别低位换手首板后连续 2~3 日极致缩量浅调、且收盘始终守稳起涨位与核心均线的标的，"
            "博弈洗盘结束后的二次拉升买点。当前因近一年量化环境下回测期望转弱，已降级为观察位策略。"
        ),
        "best_stage_note": "仅在启动、发酵与高潮轮动期做盘后复盘观察；退潮及分歧期严禁盲目低吸。",
        "entry_discipline": "目前建议仅作观察研究，若个别主线核心完全符合极致缩量且当日板块重新回流，方可极轻仓试错。",
        "risk_warnings": [
            "在当下短线量化打压节奏下，首板后缩量调整极易演变为阴跌破位。",
            "调整期间若出现长下影或跌破 10 日/20 日均线，说明承接失效。",
            "一字首板后的回调筹码断层严重，不适用本战法。",
        ],
        "exit_discipline": "观察位策略严控试错上限，跌破首板起涨位或 10 日线立即止损。",
    },
    "sector_resonance_trend": {
        "core_logic": (
            "锁定四维共振处于「潜伏起势」或「主线发酵」的活跃板块，筛选前复权股价站稳 20/60 日均线、"
            "近 20 日相对大盘显著走强且温和放量、换手健康的趋势启动核心标的，捕捉波段主升第一程。"
        ),
        "best_stage_note": "短线退潮期若所属超级主线逆势走强（如高低切换切入大消费或红利）依然适用；仅在宽基双破20日线且板块同步熄火时降仓。",
        "entry_discipline": "量比落在 1.3~2.6 倍且板块未达拥挤过热阶段时，于尾盘或次日回踩 10/20 日线承接介入。",
        "risk_warnings": [
            "已自动硬拦截官方ST、停牌、业绩预亏或大减及重大减持公告雷区。",
            "当所属板块四维共振进入「拥挤过热」阶段时，切勿在巨量高潮日追高接棒。",
            "若跌破 20 日均线且收盘 2 日无法收回，说明波段趋势破坏需按纪律止损。",
        ],
        "exit_discipline": "采用波段分批止盈机制：盈利达 +12% 锁定半仓并将防守位上移保本，余仓沿 20 日均线持有，硬止损 -8%。",
    },
    "inst_vcp_breakout": {
        "core_logic": (
            "追踪股价在 60 日箱体上沿下方反复缩量洗盘、近 5 日振幅较前期显著收敛（浮筹出清），"
            "伴随主力/北向吸筹或筹码集中后，以实体饱满的放量阳线有效突破前高的中线波段买点。"
        ),
        "best_stage_note": "主升、发酵与结构性轮动市均表现稳健；需避开大盘系统性放量破位日。",
        "entry_discipline": "要求突破当日实体阳线收盘位 ≥ 65%（过滤长上影诱多）且量比放大 ≥ 1.3 倍，回踩突破颈线不破可加仓。",
        "risk_warnings": [
            "若突破次日缩量阴跌迅速回到箱体内部，说明假突破，须果断退出。",
            "单日暴涨拉出长上影线且换手过高时，往往是借突破出货而非真吸筹。",
            "波段持仓需给予 10~20 交易日兑现窗口，切忌按超短次日溢价频繁止损。",
        ],
        "exit_discipline": "盈利 +12% 先锁半仓，余仓以 20 日线与高点回撤 9% 联合跟踪止盈，硬止损 -8%。",
    },
    "trend_core_dip_v2": {
        "core_logic": (
            "精选流通市值 ≥ 80 亿或日成交高容量的趋势多头中军，要求 10/20/60 日均线呈健康多头排列，"
            "在所属板块未退潮的前提下等待缩量回踩 10/20 日均线支撑带低吸，避开追高滑点。"
        ),
        "best_stage_note": "适合震荡轮动、发酵与短线分歧期机构资金抱团切换；大盘全线破位时减半仓位。",
        "entry_discipline": "回调当日量比 ≤ 1.15 倍且股价贴近 10/20 日均线（偏离 -1.5%~+2.5%）时分批低吸。",
        "risk_warnings": [
            "若中军放巨量跌破 20 日均线，说明机构资金阶段性兑现，不可盲目抄底摊平。",
            "板块整体处于拥挤过热阶段时，即便中军缩量回踩也容易随板块补跌。",
            "已对业绩预亏、ST 与重大减持雷区执行硬拦截，实盘仍须留意财报披露窗口。",
        ],
        "exit_discipline": "以 20 日线下方 3.5% 作为收盘结构止损线，波段 +12% 分批止盈后余仓沿 20 日线跟踪。",
    },
    "consumer_dividend_rotation": {
        "core_logic": (
            "聚焦大消费、红利防御、医药与顺周期主线，结合股息率、低估值或稳健盈利景气锚，"
            "专门捕捉高位科技股退潮分歧时资金高低切换、板块逆势走强放量的防御轮动波段机会。"
        ),
        "best_stage_note": "高位短线退潮与市场分歧日反而最具高低切换超额优势；科技极度狂热单边逼空期弹性相对温和。",
        "entry_discipline": "优先挑选当日逆势超额 ≥ +1.5%、站稳 10 日线且所属大消费/红利板块处于「潜伏起势」的前排或高息中军。",
        "risk_warnings": [
            "高低切换行情若板块快速脉冲后出现单日天量冲高回落（触发拥挤过热），需及时兑现。",
            "高股息与消费波段节奏较慢，需以 10~20 交易日维度评估，勿与短线连板比单日爆发力。",
            "已硬拦截ST、停牌与业绩大幅预减标的，留意基本面分红除权节奏。",
        ],
        "exit_discipline": "沿 20 日线波段持有，+12% 锁定半仓，跌破 20 日结构支撑或板块转弱及时落袋。",
    },
}

RESONANCE_GUIDE: dict[str, Any] = {
    "category": "resonance",
    "category_label": "跨策略合流",
    "core_logic": (
        "将当日所有正式主战策略（自动剔除降级观察位与当前情绪触发空仓保护的策略）同时扫描到的标的进行交叉印证。"
        "当同一只股票同时满足多套独立战法逻辑（如竞价抢筹+游资共振或分歧转强+放量启动）时，信号可靠度显著提升。"
    ),
    "best_stage_note": "由当下市场情绪自动过滤掉被禁用的策略后动态聚合，全周期均可作为重点精选抓手。",
    "entry_discipline": "优先关注命中 3 个及以上主战策略、且综合共振分进入右侧甜区的领涨前排，回踩均价线承接介入。",
    "risk_warnings": [
        "多策略共振不代表可以无视大盘仓位上限，退潮期空仓保护下主战策略清空时应同步空仓。",
        "同一批竞价策略同时命中仅代表竞价信号极强，仍需观察开盘 5 分钟换手承接。",
        "共振标的若日内已接近涨停封死且无买点，切勿盲目挂高排单。",
    ],
    "exit_discipline": "按照命中最高评分主战策略对应的低吸甜区与止损红线执行交易纪律。",
    "thresholds": [
        {"label": "纳入策略口径", "value": "仅纳入正式主战策略（自动剔除观察位与空仓保护策略）"},
        {"label": "最小共振数", "value": "至少被 2 套主战策略同时命中"},
        {"label": "排序优先级", "value": "命中策略数（多→少）→ 策略平均分（高→低）→ 成交额"},
        {"label": "综合共振分", "value": "策略均分 + 多策略共振加分（每多 1 套 +4 分，封顶 +12 分）"},
    ],
}


def get_strategy_category(spec: dict[str, Any]) -> dict[str, Any]:
    """Return scenario category metadata for a strategy spec."""
    sid = str(spec.get("strategy_id") or "")
    if spec.get("is_observation_demoted"):
        cat_key = "observation"
    else:
        cat_key = _STRATEGY_CATEGORY_MAP.get(sid, "pullback")
    cat = CATEGORY_BY_KEY.get(cat_key, CATEGORY_BY_KEY["pullback"])
    return {
        "category": cat["key"],
        "category_label": cat["label"],
        "category_order": int(cat["order"]),
    }


def _fmt_num(val: Any, digits: int = 1) -> str:
    num = safe_float(val, 0.0)
    if digits == 0:
        return f"{int(round(num))}"
    return f"{num:.{digits}f}"


def format_active_params_thresholds(strategy_id: str, params: dict[str, Any]) -> list[dict[str, str]]:
    """Translate active_params dict into pure-Chinese trader-readable threshold rows."""
    p = params or {}
    rows: list[dict[str, str]] = []

    if "min_vol_mult" in p or "max_vol_mult" in p:
        if "min_vol_mult" in p and "max_vol_mult" in p:
            rows.append(
                {
                    "label": "5日量比区间",
                    "value": f"{_fmt_num(p['min_vol_mult'])} ~ {_fmt_num(p['max_vol_mult'])} 倍",
                }
            )
        elif "max_vol_mult" in p:
            rows.append({"label": "5日量比上限", "value": f"≤ {_fmt_num(p['max_vol_mult'], 2)} 倍（缩量踩线）"})

    if "min_pct" in p or "max_pct" in p:
        lo = _fmt_num(p.get("min_pct", 0.0))
        hi = _fmt_num(p.get("max_pct", 20.0))
        rows.append({"label": "当日涨幅区间", "value": f"+{lo}% ~ +{hi}%"})

    if "min_today_pct" in p:
        rows.append({"label": "反包涨幅下限", "value": f"≥ +{_fmt_num(p['min_today_pct'])}%"})
    if "max_prev_pct" in p:
        rows.append({"label": "昨日分歧上限", "value": f"昨日涨幅 ≤ +{_fmt_num(p['max_prev_pct'])}%"})

    if "before_time" in p:
        rows.append({"label": "首封最晚时间", "value": f"{p['before_time']} 前完成首次封板"})
    if "max_open_times" in p:
        rows.append({"label": "开板次数上限", "value": f"≤ {int(p['max_open_times'])} 次"})
    if p.get("exclude_yizi"):
        rows.append({"label": "一字板过滤", "value": "自动剔除全天一字板（确保盘中有换手买点）"})
    if "max_open_pct" in p and strategy_id == "first_board":
        rows.append({"label": "早盘高开上限", "value": f"开盘涨幅 ≤ +{_fmt_num(p['max_open_pct'])}%"})
    if "min_fd_ratio" in p and safe_float(p["min_fd_ratio"]) > 0:
        rows.append({"label": "最低封成比", "value": f"≥ {_fmt_num(safe_float(p['min_fd_ratio']) * 100)}%"})
    if "min_fd_yi" in p and safe_float(p["min_fd_yi"]) > 0:
        rows.append({"label": "最低封单金额", "value": f"≥ {_fmt_num(p['min_fd_yi'], 2)} 亿"})
    if "max_pre_10d_pct" in p and safe_float(p["max_pre_10d_pct"]) < 200:
        rows.append({"label": "前10日涨幅上限", "value": f"≤ +{_fmt_num(p['max_pre_10d_pct'], 0)}%（防高位诱多）"})

    if "min_open_pct" in p or "max_open_pct" in p:
        if strategy_id == "broken_board_rebound":
            rows.append(
                {
                    "label": "次日竞价高开",
                    "value": f"+{_fmt_num(p.get('min_open_pct', 1.2))}% ~ +{_fmt_num(p.get('max_open_pct', 5.5))}%",
                }
            )
    if "min_break_day_pct" in p:
        rows.append({"label": "断板日收盘底线", "value": f"≥ {_fmt_num(p['min_break_day_pct'])}%"})
    if "min_pre_boards" in p:
        rows.append({"label": "前期连板门槛", "value": f"≥ {int(p['min_pre_boards'])} 板或强主线"})
    if "max_gain_10d_pct" in p and safe_float(p["max_gain_10d_pct"]) < 200:
        rows.append({"label": "10日涨幅红线", "value": f"≤ +{_fmt_num(p['max_gain_10d_pct'], 0)}%（避监管异动）"})

    if "min_trend_5d_pct" in p and "max_trend_5d_pct" in p:
        rows.append(
            {
                "label": "近5日趋势强度",
                "value": f"+{_fmt_num(p['min_trend_5d_pct'])}% ~ +{_fmt_num(p['max_trend_5d_pct'])}%",
            }
        )
    if "min_ma5_dev_pct" in p and "max_ma5_dev_pct" in p:
        rows.append(
            {
                "label": "距5日线偏离度",
                "value": f"{_fmt_num(p['min_ma5_dev_pct'])}% ~ +{_fmt_num(p['max_ma5_dev_pct'])}%",
            }
        )
    if "max_ma20_dev_pct" in p:
        rows.append({"label": "距20日线偏离上限", "value": f"≤ +{_fmt_num(p['max_ma20_dev_pct'])}%"})
    if "min_rs_20d" in p:
        rows.append({"label": "20日相对超额下限", "value": f"≥ +{_fmt_num(p['min_rs_20d'])}%"})
    if "min_rs_1d" in p:
        rows.append({"label": "当日逆势超额下限", "value": f"≥ +{_fmt_num(p['min_rs_1d'])}%"})
    if "min_dv_ratio" in p:
        rows.append({"label": "参考股息率门槛", "value": f"≥ {_fmt_num(p['min_dv_ratio'])}%（或低估值/主线共振）"})
    if "min_circ_mv_yi" in p:
        rows.append({"label": "中军流通市值锚", "value": f"≥ {_fmt_num(p['min_circ_mv_yi'], 0)} 亿"})
    if "min_close_pos" in p:
        rows.append({"label": "突破实体收盘位", "value": f"≥ {_fmt_num(safe_float(p['min_close_pos']) * 100, 0)}%"})

    if "min_shrink_ratio" in p or "max_shrink_ratio" in p:
        lo = _fmt_num(safe_float(p.get("min_shrink_ratio", 0.3)) * 100, 0)
        hi = _fmt_num(safe_float(p.get("max_shrink_ratio", 0.6)) * 100, 0)
        rows.append({"label": "较首板缩量比", "value": f"{lo}% ~ {hi}%"})
    if "lookback_days" in p:
        rows.append({"label": "调整观察窗口", "value": f"首板后 {int(p['lookback_days'])} 个交易日内"})
    if p.get("above_ma10_only"):
        rows.append({"label": "短期均线支撑", "value": "收盘站稳 10 日均线之上"})
    if p.get("require_above_ma20"):
        rows.append({"label": "中期趋势支撑", "value": "股价处于 20 日均线之上"})

    if "min_sector_score" in p:
        rows.append({"label": "主线题材热度分", "value": f"≥ {int(p['min_sector_score'])} 分"})
    if "min_hunter_score" in p:
        rows.append({"label": "竞价综合打分", "value": f"≥ {int(p['min_hunter_score'])} 分"})
    if "min_auc_amt_yi" in p:
        rows.append({"label": "早盘竞价成交额", "value": f"≥ {_fmt_num(p['min_auc_amt_yi'], 2)} 亿"})
    if "min_pv_pct" in p:
        rows.append({"label": "竞价占昨量比", "value": f"≥ {_fmt_num(p['min_pv_pct'])}%"})
    if "min_boards" in p and "max_boards" in p:
        rows.append({"label": "连板高度区间", "value": f"{int(p['min_boards'])} ~ {int(p['max_boards'])} 板"})

    if "min_net_yi" in p:
        rows.append({"label": "游资机构净买入", "value": f"≥ {_fmt_num(p['min_net_yi'], 2)} 亿"})
    if "max_hot_rank" in p:
        rows.append({"label": "人气榜排名区间", "value": f"前 {int(p['max_hot_rank'])} 名（避过度拥挤）"})
    if p.get("exclude_lasa"):
        rows.append({"label": "散户席位过滤", "value": "自动剔除拉萨等纯散户接盘席位主导股"})

    if "min_amount_yi" in p and safe_float(p["min_amount_yi"]) > 0:
        rows.append({"label": "日成交额底线", "value": f"≥ {_fmt_num(p['min_amount_yi'])} 亿（保障流动性）"})
    if "min_sector_zt" in p and int(p["min_sector_zt"]) > 0:
        rows.append({"label": "板块涨停助攻", "value": f"同板块 ≥ {int(p['min_sector_zt'])} 家涨停"})

    blocked = [EMOTION_LABEL_MAP.get(str(s), str(s)) for s in (p.get("blocked_stages") or [])]
    if blocked:
        rows.append({"label": "自动空仓禁区", "value": f"{'、'.join(blocked)}期自动防守避险"})
    if "max_daily_picks" in p:
        rows.append({"label": "每日回测精选数", "value": f"前 {int(p['max_daily_picks'])} 只"})

    return rows


def get_strategy_guide(strategy_id: str, active_params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build complete trader-facing strategy explanation payload for `selected_strategy.guide`."""
    if strategy_id == "resonance":
        return dict(RESONANCE_GUIDE)
    cat_key = _STRATEGY_CATEGORY_MAP.get(strategy_id, "pullback")
    cat = CATEGORY_BY_KEY.get(cat_key, CATEGORY_BY_KEY["pullback"])
    raw = STRATEGY_GUIDES.get(strategy_id) or {
        "core_logic": "结合量价结构、板块强度与市场情绪周期，筛选具备高赔率启动特征的强势候选标的。",
        "best_stage_note": "优先在情绪启动与发酵期使用，退潮期注意严控总仓位。",
        "entry_discipline": "关注分时承接与均价线支撑，不追脱离支撑位的日内情绪脉冲。",
        "risk_warnings": ["大盘情绪进入退潮期时应优先防守。"],
        "exit_discipline": "跌破关键均线或支撑位及时止损，严守交易纪律。",
    }
    return {
        "category": cat["key"],
        "category_label": cat["label"],
        "core_logic": raw["core_logic"],
        "best_stage_note": raw["best_stage_note"],
        "entry_discipline": raw["entry_discipline"],
        "risk_warnings": list(raw["risk_warnings"]),
        "exit_discipline": raw["exit_discipline"],
        "thresholds": format_active_params_thresholds(strategy_id, active_params or {}),
    }
